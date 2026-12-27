FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng libglib2.0-0 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-linux.txt ./
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt -c requirements-linux.txt

COPY shared.py studio_writer.py studio_photos.py studio_generation.py app.py chatgpt_plan.py db.py etsy_drafts.py listings.py research.py AGENTS.md ./
COPY market ./market
COPY pod ./pod
COPY static ./static

RUN mkdir -p /app/outputs

EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000} --timeout-keep-alive 300 --no-access-log"]
