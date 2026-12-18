# Spike (throwaway): same image recipe as the design (section 10), for an amd64 run in CI.
FROM python:3.12-slim
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir "scrapling[fetchers]==0.5.4" && scrapling install && chmod -R a+rX /ms-playwright
RUN useradd -m app
USER app
WORKDIR /home/app
COPY platform_check.py ./
