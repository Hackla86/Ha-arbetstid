# Officiell Python-image (multi-arch) – fungerar på både Raspberry Pi (aarch64) och x86 (amd64)
FROM python:3.12-alpine

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/data

# DejaVu-typsnittet ger svenska tecken och symboler i PDF-rapporten
RUN apk add --no-cache font-dejavu

WORKDIR /opt/arbetstid
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

CMD ["python3", "-m", "app.main"]
