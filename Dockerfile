FROM python:3.11-slim

WORKDIR /app

ENV PIP_INDEX_URL=https://pypi-mirror.gitverse.ru/simple/

RUN pip install --no-cache-dir fastapi uvicorn kubernetes pyyaml

COPY app.py .
COPY index.html .
COPY fonts/ ./static/

EXPOSE 8080

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
