FROM python:3.14-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py .

USER nobody
EXPOSE 8000
# Python running as PID 1 ignores SIGTERM, so "docker stop" would wait for the timeout.
STOPSIGNAL SIGINT
CMD ["python", "-u", "server.py"]
