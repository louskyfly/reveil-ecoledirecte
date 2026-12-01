FROM python:3.12-slim

WORKDIR /app

COPY app ./app
COPY run.py diagnostic.py README.md LICENSE ./

ENV PYTHONUNBUFFERED=1 \
    REVEIL_DATA=/data

VOLUME ["/data"]
EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=4s --start-period=10s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/health')"

CMD ["python", "run.py", "--host", "0.0.0.0", "--port", "8765", "--no-browser", "--allow-sleep"]
