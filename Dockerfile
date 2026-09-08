FROM apache/airflow:2.9.3-python3.11

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        libxml2-dev \
        libxslt1-dev \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

USER airflow
COPY requirements.txt /requirements.txt
RUN pip install --no-cache-dir -r /requirements.txt \
    && playwright install chromium

# Browser system libs (must run as root after playwright is installed)
USER root
RUN playwright install-deps chromium \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
USER airflow
