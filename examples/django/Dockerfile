# La misma base que la imagen de KronIAM. Solo para el ejemplo: runserver no es para producción.
FROM python:3.14.11-slim-trixie@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --no-deps -r requirements.txt
COPY app.py .
USER 65532:65532
ENV LISTEN=0.0.0.0 PYTHONUNBUFFERED=1
CMD ["python", "app.py"]
