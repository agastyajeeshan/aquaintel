FROM python:3.15-slim

WORKDIR /app/backend
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 libglib2.0-0 libgomp1 curl \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt .
COPY ai/vision/requirements-cv.txt /tmp/requirements-cv.txt
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu \
    torch==2.15.0+cpu torchvision==0.29.2+cpu \
    && pip install --no-cache-dir -r requirements.txt -r /tmp/requirements-cv.txt

COPY backend/app ./app
COPY backend/alembic ./alembic
COPY backend/alembic.ini .
COPY ai /app/ai
ENV PYTHONPATH=/app OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MPLCONFIGDIR=/tmp/matplotlib
EXPOSE 8000

CMD ["sh", "-c", "if [ \"${AQUAINTEL_HOSTED_DEMO:-0}\" = 1 ]; then alembic upgrade head || exit; fi; exec uvicorn app.main:app --host 0.0.0.0 --port \"${PORT:-8000}\" --workers 1 --log-config app/cloud_logging.json"]
