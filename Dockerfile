# Imagen para subir el programa a un servidor (Railway, Render, etc.).
# No hace falta instalar nada con pip: todo lo necesario viene en la carpeta vendor.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=America/Argentina/Buenos_Aires
WORKDIR /app
COPY iniciar.py servidor.py ./
COPY stock ./stock
COPY vendor ./vendor
CMD ["python", "servidor.py"]
