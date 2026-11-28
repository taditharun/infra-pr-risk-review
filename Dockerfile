FROM node:24-slim AS frontend-build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts
COPY frontend/index.html frontend/vite.config.js ./
COPY frontend/src/ ./src/
RUN npm run build

FROM scratch AS frontend-dist
COPY --from=frontend-build /app/dist/ /

FROM python:3.12-slim AS base

COPY src/read_plan.py /opt/planguard/read_plan.py
COPY src/risk_engine.py /opt/planguard/risk_engine.py
COPY src/reporting.py /opt/planguard/reporting.py
COPY fixtures/plan.json /opt/planguard/plan.json

ENTRYPOINT ["python", "/opt/planguard/read_plan.py"]
CMD ["/opt/planguard/plan.json"]

USER 10001:10001

FROM base AS ai
USER root
COPY requirements-ai.txt /opt/planguard/requirements-ai.txt
RUN pip install --no-cache-dir -r /opt/planguard/requirements-ai.txt
COPY src/read_plan.py src/risk_engine.py src/reporting.py src/ai_cli.py /opt/planguard/src/
COPY src/ai/ /opt/planguard/src/ai/
COPY knowledge/curated.json /opt/planguard/knowledge/curated.json
WORKDIR /opt/planguard
ENV INFRAGUARD_AI_STATE_PATH=/tmp/infraguard/state.sqlite3
ENV INFRAGUARD_AI_INDEX_PATH=/tmp/infraguard/index
USER 10001:10001
ENTRYPOINT ["python", "-m", "src.ai_cli"]
CMD ["review", "/opt/planguard/plan.json"]

FROM base AS api
USER root
COPY requirements-api.txt /opt/planguard/requirements-api.txt
RUN pip install --no-cache-dir -r /opt/planguard/requirements-api.txt
COPY src/read_plan.py src/risk_engine.py src/reporting.py /opt/planguard/src/
COPY src/ai/ /opt/planguard/src/ai/
COPY src/api/ /opt/planguard/src/api/
COPY knowledge/curated.json /opt/planguard/knowledge/curated.json
WORKDIR /opt/planguard
ENV INFRAGUARD_AI_ENABLED=false
ENV INFRAGUARD_ENV=hosted
ENV INFRAGUARD_AI_STATE_PATH=/tmp/infraguard/state.sqlite3
ENV INFRAGUARD_AI_INDEX_PATH=/tmp/infraguard/index
EXPOSE 8000
USER 10001:10001
ENTRYPOINT ["python", "-m", "uvicorn", "src.api.app:app"]
CMD ["--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

FROM api AS api-ai
USER root
COPY requirements-ai.txt /opt/planguard/requirements-ai.txt
RUN pip install --no-cache-dir -r /opt/planguard/requirements-ai.txt
USER 10001:10001

FROM base AS core
