FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 DATA_DIR=/app/data

RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-uzb tesseract-ocr-uzb-cyrl \
        libreoffice-writer-nogui fonts-liberation fonts-liberation2 fonts-dejavu-core \
        poppler-utils fontconfig tzdata \
    && rm -rf /var/lib/apt/lists/*

# Times New Roman so‘ralganda metrik jihatdan bir xil Liberation Serif ishlatilsin
RUN mkdir -p /etc/fonts/conf.d && printf '%s\n' \
  '<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig>' \
  '<alias><family>Times New Roman</family><prefer><family>Liberation Serif</family></prefer></alias>' \
  '</fontconfig>' > /etc/fonts/conf.d/30-tnr.conf && fc-cache -f

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
RUN mkdir -p /app/data && useradd -m -u 1000 bot && chown -R bot /app
USER bot
VOLUME ["/app/data"]
CMD ["python", "-m", "bot.main"]
