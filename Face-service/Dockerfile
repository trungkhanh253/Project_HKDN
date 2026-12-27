FROM python:3.11-slim
WORKDIR /srv
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 libglib2.0-0 libgl1 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
ARG WITH_LANDMARKER=0
RUN pip install --no-cache-dir -r requirements.txt && \
    if [ "$WITH_LANDMARKER" = "1" ]; then \
      pip install --no-cache-dir absl-py certifi flatbuffers matplotlib sounddevice && \
      pip install --no-cache-dir --no-deps mediapipe==1.4.0; \
    fi
RUN if [ "$WITH_LANDMARKER" = "1" ]; then \
      apt-get update && apt-get install -y --no-install-recommends libegl1 libgles2 libportaudio2 && \
      rm -rf /var/lib/apt/lists/*; \
    fi
COPY app ./app
COPY scripts ./scripts
# models/ được mount từ ngoài (volume) để image nhẹ
ENV MODELS_DIR=/srv/models DB_PATH=/srv/data/faces.db ALLOW_VALIDATION_DEBUG=0
RUN mkdir -p /srv/data
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
