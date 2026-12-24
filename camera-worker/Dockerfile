FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app
RUN pip install --no-cache-dir "opencv-python-headless>=4.9" "numpy>=1.26" "requests>=2.31" "certifi>=2024.2"
COPY worker ./worker
COPY scripts ./scripts
# Bake the models into the image so the worker starts offline.
RUN python -m worker download-models && mkdir -p /data && chown -R app /data /app
USER app
ENV WORKER_MODE=api PYTHONUNBUFFERED=1 DATA_DIR=/data
ENTRYPOINT ["python", "-m", "worker"]
CMD ["run"]
