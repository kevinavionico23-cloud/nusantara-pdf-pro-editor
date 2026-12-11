FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=10000 \
    PDFPRO_DATA_DIR=/data

RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr tesseract-ocr-eng tesseract-ocr-ind \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 appuser

WORKDIR /app
COPY requirements-cloud.txt ./requirements.txt
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY run_web.py ./run_web.py
RUN mkdir -p /data && chown -R appuser:appuser /data

USER appuser
EXPOSE 10000
CMD ["sh", "-c", "exec python run_web.py --host 0.0.0.0 --port ${PORT:-10000}"]
