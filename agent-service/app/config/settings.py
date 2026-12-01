"""Agent Service 配置。

对标 Java 侧：这里相当于 Spring Boot 的 `@ConfigurationProperties` + `application.yml`，
由 pydantic-settings 负责读取环境变量并做类型校验；缺字段或类型不对会在启动时报错，
而不是在运行到一半时才拿到 None。

配置来源优先级：进程环境变量 > `agent-service/.env`（该文件被 gitignore）。
这里把 `.env` 路径固定为 `agent-service/.env`，避免从仓库根目录、IDE 或其他工作目录
启动进程时因为当前工作目录变化而读错配置文件。仓库根目录的 `.env` 主要给 Docker Compose
使用，不会被 Java/Spring Boot 或本模块自动共享读取。
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

_AGENT_SERVICE_ROOT = Path(__file__).resolve().parents[2]
_AGENT_ENV_FILE = _AGENT_SERVICE_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_AGENT_ENV_FILE,
        env_file_encoding="utf-8",
        # 该 .env 若包含额外变量，必须忽略而不是报错。
        extra="ignore",
        # pydantic v2 默认保护 "model_" 前缀，而 MODEL_NAME / MODEL_PROVIDER
        # 正是本项目的配置项，必须显式放开。
        protected_namespaces=(),
    )

    # ---- 应用 ----
    app_name: str = "agent-service"
    environment: Literal["dev", "test", "eval", "prod"] = "dev"
    log_level: str = "INFO"

    # ---- 数据库：agent / policy schema（对 commerce.* 无任何权限）----
    # 默认是 127.0.0.1 而不是 localhost：Windows 上 localhost 先解析到 ::1，而 compose 只把库
    # 发布在 127.0.0.1，每次建连都要等满超时才回落到 IPv4（实测 10.03s 对 0.01s）。
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_db: str = "commerceagent"
    agent_app_user: str = "agent_app"
    agent_app_password: str = "agent_app_dev_only"

    # ---- Java 业务后端：Agent 访问权威业务状态的唯一通道 ----
    commerce_api_base_url: str = "http://127.0.0.1:8080"
    commerce_api_timeout_seconds: float = 5.0

    # ---- 入站 JWT（T018）：本地验签 + 权威身份 ----
    # 复用根 `.env.example` 已有的键名。当前 local fixture 明确是 HS256 对称密钥，
    # 不是生产 OAuth/OIDC（见 research.md 决策 8）。
    #
    # 重要：这两个值只用于**本地验签做快速失败**。principal 的 userId/role 永远来自
    # Java `GET /api/v1/me`，绝不从本服务解出的 claims 里取（T011 已定：role/status 每请求
    # 从 commerce.users 权威读取）。
    commerce_jwt_issuer: str = "commerceagent-local"
    commerce_jwt_secret: str = "commerceagent-local-dev-secret-change-me-2026"
    #: 允许的时钟偏移。Java 侧签发后由本服务校验 exp/iss，两端机器时钟不严格同步时
    #: 需要一点余量；给太大会延长已过期 token 的可用窗口，所以是"几秒"而不是"几分钟"。
    commerce_jwt_leeway_seconds: int = 10

    # ---- Agent 运行安全预算（run 创建时注入 AgentState，见 T017/T018）----
    # 放在这里而不是写死在 state.py：Eval 需要按 case 收紧预算来验证"步数耗尽则 SAFE_STOP"，
    # 而测试要验证的是机制而不是某个魔数。
    agent_max_steps: int = 12
    agent_max_retries: int = 2
    # 同一用户 60 秒内最多发起多少个 run。每个 run 至少真实调用一次模型，没有上限就等于
    # 任何登录用户都能无限消耗模型费用。30 高于串行评测的节奏（约 12 个/分钟）。
    agent_runs_per_minute: int = Field(default=30, ge=1)

    # ---- 模型供应商（research.md 决策 15：不写死供应商，但先支持一个 OpenAI-compatible）----
    model_provider: str = "openai"
    model_base_url: str = "https://api.openai.com/v1"
    model_api_key: SecretStr | None = None
    model_name: str = "gpt-4o-mini"
    model_temperature: float = 0.0
    #: Per-attempt timeout. Deliberately short: a slow provider attempt should fail fast and be
    #: retried, not hold a user for half a minute.
    model_timeout_seconds: float = 10.0
    #: Attempts per call, retries included.
    model_max_attempts: int = 2
    #: Wall-clock ceiling for one call, retries and backoff included.
    model_total_deadline_seconds: float = 20.0
    #: Whether the model may emit a reasoning pass before its answer. Unset sends nothing, which is
    #: the only safe default: the parameter is a provider extension (Qwen on DashScope-compatible
    #: endpoints), and other providers may refuse a request that carries it. Both model stages fill
    #: in a small JSON object whose decision lives in code, so ``false`` is the useful setting where
    #: the provider supports it -- measured on qwen3.8-max, roughly 7 s per call became under 2 s.
    model_enable_thinking: bool | None = None

    @property
    def is_model_api_key_configured(self) -> bool:
        """Report model credential presence without ever exposing the credential value."""
        return self.model_api_key is not None and bool(self.model_api_key.get_secret_value())

    @property
    def agent_database_url(self) -> str:
        """构造 psycopg 使用的连接串（agent / policy schema 的属主身份）。"""
        return (
            f"postgresql://{self.agent_app_user}:{self.agent_app_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def is_jwt_secret_configured(self) -> bool:
        """Whether a non-placeholder signing secret is configured.

        ``/health`` reports this instead of the value, so an operator can see "the Agent cannot
        verify tokens yet" without the secret ever leaving the process. A defaulting secret is a
        real hazard: it makes a misconfigured deployment look healthy until someone forges a token.
        """
        placeholder = "commerceagent-local-dev-secret-change-me-2026"
        return bool(self.commerce_jwt_secret) and self.commerce_jwt_secret != placeholder


@lru_cache
def get_settings() -> Settings:
    """进程内单例，避免每次调用都重新读取环境变量。"""
    return Settings()
