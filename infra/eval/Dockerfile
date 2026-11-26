# Eval worker image: just enough Python to claim tasks from Redis and call the model.
#
# The code is bind-mounted at run time (see docker-compose.yml), so this image is only the
# dependency layer. That keeps rebuilds cheap while the harness is still moving: a code change
# is a container restart, not a rebuild.
#
# Deliberately not the application image: the worker needs no FastAPI, no Java, no browser.
# If it ever needs them, it is doing more than an eval worker should.
FROM python:3.12-slim

WORKDIR /app

# Versions are lower bounds: the harness is not shipped, so pinning buys nothing here and
# blocks security updates.
RUN pip install --no-cache-dir \
    "httpx>=0.27" \
    "pydantic>=2.7" \
    "pydantic-settings>=2.3" \
    "PyYAML>=6.0" \
    "redis>=5.0" \
    "psycopg[binary]>=3.1"

ENV PYTHONUNBUFFERED=1

# Overridden by the compose command; here so `docker run <image>` does something sensible.
CMD ["python", "eval/stability/distributed.py", "worker"]
