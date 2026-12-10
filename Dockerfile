FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY nightwatch ./nightwatch
COPY docs/Night_Watch_Rule_Language.txt ./docs/Night_Watch_Rule_Language.txt
ENV PORT=8000
CMD ["sh", "-c", "exec python -m uvicorn nightwatch.app:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
