FROM python:3.12-slim
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright PYTHONUNBUFFERED=1
WORKDIR /build
COPY pyproject.toml ./
COPY src ./src
# Sıra önemli: tarayıcı root olarak /ms-playwright'a kurulur, sonra root olmayan kullanıcıya geçilir.
RUN pip install --no-cache-dir . && scrapling install && chmod -R a+rX /ms-playwright
RUN useradd -m -u 1000 app
USER app
WORKDIR /app
COPY --chown=app:app jobs ./jobs
ENTRYPOINT ["scraper"]
CMD ["run", "jobs/example_job.yaml"]
