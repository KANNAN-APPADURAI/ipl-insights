# ---- Stage 1: download Cricsheet's ball-by-ball IPL data and build the dataset
FROM python:3.12-slim AS data
WORKDIR /build
COPY requirements-etl.txt .
RUN pip install --no-cache-dir -r requirements-etl.txt
COPY app ./app
COPY etl ./etl
ARG CRICSHEET_URL=https://cricsheet.org/downloads/ipl_json.zip
ARG FROM_SEASON=2008
# The refresh workflow updates data-source.json when Cricsheet publishes new matches; copying it
# first means a changed release is never served from a build cache. ADD fetches the release.
COPY data-source.json /tmp/data-source.json
ADD ${CRICSHEET_URL} /tmp/ipl_json.zip
RUN python -m etl.build_dataset --zip /tmp/ipl_json.zip --out /build/data --from-season ${FROM_SEASON}

# ---- Stage 2: the API
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=10000
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY --from=data /build/data ./data
RUN useradd --create-home appuser
USER appuser
EXPOSE 10000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
