FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /service
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && mkdir -p /service/data
COPY app ./app
COPY mqtt_publisher.py ./mqtt_publisher.py
EXPOSE 8000
# One worker only: each additional worker would create another sensor simulator.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
