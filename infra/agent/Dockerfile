# Agent service image: the FastAPI Agent brain, nothing else.
#
# Unlike the eval worker (infra/eval/Dockerfile), this one COPYs the code instead of bind-mounting:
# the Agent is the thing you actually deploy, so "the image *is* what runs" matters more than
# rebuild speed. Rebuild takes ~30 s with a warm pip cache.
#
# Deliberately not one image for the whole system: the Java business backend keeps its own build
# (Maven), and the eval worker has no business shipping FastAPI. Three processes, three images.
FROM python:3.13-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Versions mirror agent-service/pyproject.toml. Lower bounds, not pins: this is a demo stack, and
# pinning every transitive dependency here would drift from uv.lock within a week.
RUN pip install \
    "fastapi>=0.141.1" \
    "httpx>=0.28.1" \
    "langgraph>=1.2.11" \
    "langgraph-checkpoint-postgres>=3.1.2" \
    "psycopg[binary,pool]>=3.3.5" \
    "pydantic-settings>=2.15.0" \
    "pyjwt>=2.10.1" \
    "uvicorn>=0.53.0"

COPY agent-service/app ./app

EXPOSE 8700

# /health deliberately reports configuration presence, not "I am alive" — so a container that
# cannot see its JWT secret fails the check instead of looking healthy.
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=5 \
    CMD python -c "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8700/health', timeout=2).status == 200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8700"]
