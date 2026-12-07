"""Control de stock para depósito logístico con varias empresas clientes."""
import os
import secrets
from datetime import date, timedelta

from flask import Flask, flash, redirect, request

from werkzeug.middleware.proxy_fix import ProxyFix

from . import db, usuarios
from .formato import formato_fecha, formato_numero, texto_kilos, texto_pallets
from .qr import qr_svg

__all__ = ["create_app", "formato_fecha", "formato_numero"]


def _carpeta_datos(raiz):
    """Dónde se guardan la base, las fotos y las copias. En un servidor, en su disco permanente."""
    return (os.environ.get("STOCK_DATOS") or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
            or os.path.join(raiz, "datos"))


def _clave_secreta(carpeta):
    """La clave que firma las sesiones: de la variable STOCK_SECRET_KEY o, si no está, una al azar guardada en datos."""
    if os.environ.get("STOCK_SECRET_KEY"):
        return os.environ["STOCK_SECRET_KEY"]
    ruta = os.path.join(carpeta, "clave_secreta.txt")
    try:
        with open(ruta, encoding="utf-8") as f:
            clave = f.read().strip()
        if len(clave) >= 32:
            return clave
    except OSError:
        pass
    os.makedirs(carpeta, exist_ok=True)
    clave = secrets.token_hex(32)
    with open(ruta, "w", encoding="utf-8") as f:
        f.write(clave)
    return clave


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    en_internet = os.environ.get("STOCK_EN_INTERNET") == "1"
    app.config.update(
        DATABASE=os.environ.get("STOCK_DB") or os.path.join(_carpeta_datos(os.path.dirname(app.root_path)), "stock.db"),
        EN_INTERNET=en_internet,
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=en_internet,  # en internet la sesión viaja solo por https
    )
    if config:
        app.config.update(config)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = _clave_secreta(os.path.dirname(app.config["DATABASE"]))
    if app.config["EN_INTERNET"]:
        # Detrás del servidor de internet (que pone el https): creerle la dirección y el protocolo que avisa.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    # Las fotos de los remitos van al lado de la base de datos (datos/fotos).
    app.config.setdefault("FOTOS", os.path.join(os.path.dirname(app.config["DATABASE"]), "fotos"))
    # Tope para lo que se sube de una vez (las fotos se achican en el navegador antes de mandarse).
    if not app.config.get("MAX_CONTENT_LENGTH"):
        app.config["MAX_CONTENT_LENGTH"] = 80 * 1024 * 1024

    app.teardown_appcontext(db.close_db)
    app.after_request(_cabeceras_seguras)
    app.register_error_handler(413, _demasiado_grande)
    app.jinja_env.filters["num"] = formato_numero
    app.jinja_env.filters["fecha"] = formato_fecha
    app.jinja_env.filters["pallets"] = texto_pallets
    app.jinja_env.filters["kilos"] = texto_kilos
    app.jinja_env.globals["hoy"] = lambda: date.today().isoformat()
    app.jinja_env.globals["qr_svg"] = qr_svg

    with app.app_context():
        db.init_db()
        usuarios.admin_inicial_desde_variables()
    app.before_request(usuarios.cargar_usuario)

    from .deposito import bp as bp_deposito
    from .limpieza import bp as bp_limpieza
    from .rutas import bp
    from .trasvasos import bp as bp_trasvasos

    app.register_blueprint(bp)
    app.register_blueprint(bp_deposito)
    app.register_blueprint(bp_trasvasos)
    app.register_blueprint(bp_limpieza)
    app.register_blueprint(usuarios.bp)
    return app


def _cabeceras_seguras(respuesta):
    respuesta.headers.setdefault("X-Content-Type-Options", "nosniff")
    respuesta.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    respuesta.headers.setdefault("Referrer-Policy", "same-origin")
    if request.is_secure:
        respuesta.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return respuesta


def _demasiado_grande(error):
    limite = round(request.max_content_length / (1024 * 1024)) if request.max_content_length else 0
    flash(f"Lo que se mandó pesa demasiado (más de {limite} MB): probá con menos fotos por vez. "
          "No se guardó nada.", "error")
    volver = request.referrer or ""
    return redirect(volver if volver.startswith(request.host_url) else "/")
