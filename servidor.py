"""Arranca el programa en un servidor de internet (Railway u otro).

El servidor pone el https y la dirección. Variables que usa:
  PORT                 puerto donde escuchar (lo pone el servidor)
  STOCK_DATOS          carpeta del disco permanente donde van la base, las fotos y las copias
                       (en Railway alcanza con agregar un "Volume": se usa solo)
  STOCK_ADMIN_USUARIO  usuario del primer administrador (solo se usa si todavía no hay usuarios)
  STOCK_ADMIN_CLAVE    su contraseña
  STOCK_ADMIN_FORZAR   con 1, vuelve a ponerle esa contraseña aunque el usuario ya exista (sacarla después)
"""
import os
import sys

CARPETA = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(CARPETA, "vendor"))
sys.path.insert(0, CARPETA)
os.environ.setdefault("STOCK_EN_INTERNET", "1")

from waitress import serve  # noqa: E402

from stock import create_app  # noqa: E402
from stock.db import respaldo_diario, respaldos_automaticos  # noqa: E402

if __name__ == "__main__":
    app = create_app()
    ruta_db = app.config["DATABASE"]
    carpeta = os.path.dirname(ruta_db)
    if os.environ.get("RAILWAY_ENVIRONMENT") and not os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") \
            and not os.environ.get("STOCK_DATOS"):
        print("!" * 70)
        print(" ATENCIÓN: no hay disco permanente (Volume). Lo que se cargue se BORRA al reiniciar el servidor.")
        print("!" * 70, flush=True)
    try:
        respaldo_diario(ruta_db)
    except OSError as error:
        print(f" ATENCIÓN: no se pudo guardar la copia del día ({error}).")
    respaldos_automaticos(ruta_db)
    puerto = int(os.environ.get("PORT", "8080"))
    print(f" Control de stock en internet. Datos en {carpeta}. Puerto {puerto}.", flush=True)
    # Detrás del servidor de internet: él pasa la dirección real y el https (ver ProxyFix en create_app).
    serve(app, host="0.0.0.0", port=puerto, threads=8)
