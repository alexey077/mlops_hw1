FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

LABEL org.opencontainers.image.source="https://github.com/alexey077/mlops_hw1" \
      org.opencontainers.image.description="MNIST-12 served over Open Inference Protocol V2 REST"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    OPENBLAS_NUM_THREADS=1 \
    OMP_NUM_THREADS=1

WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt \
    && python -m pip check

COPY service.py .
COPY models/ models/

USER 10001:10001
EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=2s --start-period=15s \
  CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/v2/health/ready', timeout=1).close()"]

CMD ["python", "-m", "uvicorn", "service:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4", "--no-access-log"]
