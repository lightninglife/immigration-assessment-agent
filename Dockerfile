# Local-only container. This image is NOT approved for real applicant data.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 IMMIGRATION_ENV=development IMMIGRATION_DB_PATH=/app/data/workspace.sqlite3
WORKDIR /app
RUN groupadd --system appuser && useradd --system --gid appuser --home-dir /app appuser && mkdir -p /app/data && chown appuser:appuser /app/data
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY --chown=appuser:appuser app/ /app/app/
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=2)" || exit 1
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
