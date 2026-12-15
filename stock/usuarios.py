"""Usuarios y contraseñas: para entrar hay que identificarse (necesario cuando el programa está en internet).

- Si todavía no hay ningún usuario, el primero que abre el programa en la PC crea el administrador. En internet
  esa pantalla no se ofrece: el primer administrador sale de las variables STOCK_ADMIN_USUARIO y STOCK_ADMIN_CLAVE.
- Los administradores crean los usuarios, les cambian la contraseña, los dan de baja, limpian datos y bajan la copia
  de seguridad completa. Los demás usan todo lo de todos los días.
- Varios intentos fallidos seguidos traban ese usuario unos minutos (para que no se pueda adivinar la contraseña).
"""
import os
import sqlite3
import tempfile
import threading
import time
import zipfile
from datetime import datetime
from functools import wraps

from flask import (
    Blueprint, abort, after_this_request, current_app, flash, g, redirect, render_template, request, send_file,
    session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db, respaldar

bp = Blueprint("usuarios", __name__)

LARGO_MINIMO = 8
INTENTOS_MAXIMOS = 5
MINUTOS_TRABADO = 10
# Pantallas que se ven sin haber entrado.
LIBRES = {"usuarios.ingresar", "usuarios.primer_usuario", "static"}

_candado = threading.Lock()


def _fallidos():
    # usuario (minúsculas) -> (cantidad, momento del último intento); uno por programa abierto
    return current_app.extensions.setdefault("ingresos_fallidos", {})


def nombre_usuario():
    """Nombre de quien está usando el programa (para anotar quién cargó o cambió algo)."""
    u = g.get("usuario")
    return u["nombre"] if u else None


def hay_usuarios():
    return get_db().execute("SELECT 1 FROM usuarios LIMIT 1").fetchone() is not None


def crear_usuario(usuario, nombre, clave, admin=False):
    db = get_db()
    cur = db.execute(
        "INSERT INTO usuarios (usuario, nombre, clave_hash, admin) VALUES (?,?,?,?)",
        (usuario.strip(), nombre.strip(), generate_password_hash(clave), 1 if admin else 0),
    )
    db.commit()
    return cur.lastrowid


def poner_clave(usuario, clave, admin=None):
    """Le pone esa contraseña al usuario (sin importar mayúsculas), lo reactiva y lo destraba.

    Si no existe, lo crea (como administrador si admin no es False). Devuelve "cambiada" o "creado".
    """
    db = get_db()
    fila = db.execute("SELECT * FROM usuarios WHERE usuario = ?", (usuario.strip(),)).fetchone()
    if fila is None:
        crear_usuario(usuario, usuario, clave, admin=admin is not False)
        return "creado"
    db.execute("UPDATE usuarios SET clave_hash = ?, activo = 1 WHERE id = ?", (generate_password_hash(clave), fila["id"]))
    if admin is not None:
        db.execute("UPDATE usuarios SET admin = ? WHERE id = ?", (1 if admin else 0, fila["id"]))
    db.commit()
    with _candado:
        _fallidos().pop(fila["usuario"].lower(), None)
    return "cambiada"


def admin_inicial_desde_variables():
    """En internet: si no hay usuarios, crea el administrador con STOCK_ADMIN_USUARIO / STOCK_ADMIN_CLAVE.

    Con STOCK_ADMIN_FORZAR=1 además le vuelve a poner esa contraseña aunque ya exista (para cuando el
    administrador no puede entrar). Después de entrar hay que sacar esa variable.
    """
    clave = os.environ.get("STOCK_ADMIN_CLAVE", "")
    if not clave:
        return
    usuario = os.environ.get("STOCK_ADMIN_USUARIO", "").strip() or "admin"
    if os.environ.get("STOCK_ADMIN_FORZAR") == "1":
        resultado = poner_clave(usuario, clave, admin=True)
        print(f" Usuario «{usuario}»: contraseña {'puesta' if resultado == 'cambiada' else 'creada'} desde las "
              "variables (STOCK_ADMIN_FORZAR=1). Cuando puedas entrar, sacá esa variable.", flush=True)
        return
    if hay_usuarios():
        return
    crear_usuario(usuario, usuario, clave, admin=True)


def _sello(fila):
    # Cambia cuando cambia la contraseña: así las sesiones abiertas con la contraseña vieja se cierran.
    return fila["clave_hash"][-12:]


def cargar_usuario():
    """Antes de cada pantalla: quién es, y si no entró todavía, a la pantalla de ingreso."""
    g.usuario = None
    uid = session.get("uid")
    if uid:
        fila = get_db().execute("SELECT * FROM usuarios WHERE id = ? AND activo = 1", (uid,)).fetchone()
        if fila and session.get("sello") == _sello(fila):
            g.usuario = fila
        else:
            session.clear()
    if g.usuario or request.endpoint in LIBRES:
        return None
    if not hay_usuarios():
        return redirect(url_for("usuarios.primer_usuario"))
    if request.method == "GET" and request.endpoint:
        return redirect(url_for("usuarios.ingresar", siguiente=request.full_path.rstrip("?")))
    return redirect(url_for("usuarios.ingresar"))


def solo_admin(vista):
    @wraps(vista)
    def envoltura(*args, **kwargs):
        if not g.get("usuario") or not g.usuario["admin"]:
            flash("Eso lo puede hacer solo un administrador.", "error")
            return redirect(url_for("stock.inicio"))
        return vista(*args, **kwargs)
    return envoltura


def _entrar(fila):
    session.clear()
    session.permanent = True  # queda abierta (30 días) para no escribir la contraseña cada vez en el celular
    session["uid"] = fila["id"]
    session["sello"] = _sello(fila)
    db = get_db()
    try:
        db.execute("UPDATE usuarios SET ultimo_ingreso = datetime('now', 'localtime') WHERE id = ?", (fila["id"],))
        db.commit()
    except sqlite3.OperationalError:
        # Si la base está ocupada un momento (por ejemplo OneDrive sincronizando), igual se entra.
        db.rollback()


def _trabado(clave_usuario):
    with _candado:
        cant, momento = _fallidos().get(clave_usuario, (0, 0))
        if cant >= INTENTOS_MAXIMOS and time.time() - momento < MINUTOS_TRABADO * 60:
            return True
        if cant >= INTENTOS_MAXIMOS:
            _fallidos().pop(clave_usuario, None)
        return False


def _anotar_fallido(clave_usuario):
    with _candado:
        cant, _ = _fallidos().get(clave_usuario, (0, 0))
        _fallidos()[clave_usuario] = (cant + 1, time.time())


def _siguiente_seguro(destino):
    # Solo direcciones de este mismo programa (nada de mandar a otra página después de entrar).
    if destino and destino.startswith("/") and not destino.startswith("//") and "\\" not in destino:
        return destino
    return url_for("stock.inicio")


def _clave_correcta(fila, clave):
    # Un espacio de más al principio o al final (pasa al copiar y pegar, o con el teclado del celular) no cuenta.
    for intento in dict.fromkeys((clave, clave.strip())):
        if intento and check_password_hash(fila["clave_hash"], intento):
            return True
    return False


@bp.route("/ingresar", methods=["GET", "POST"])
def ingresar():
    if not hay_usuarios():
        return redirect(url_for("usuarios.primer_usuario"))
    siguiente = request.values.get("siguiente", "")
    if request.method == "POST":
        usuario = request.form.get("usuario", "").strip()
        clave = request.form.get("clave", "")
        llave = usuario.lower()
        if _trabado(llave):
            flash(f"Demasiados intentos fallidos. Esperá {MINUTOS_TRABADO} minutos y probá de nuevo.", "error")
        else:
            fila = get_db().execute("SELECT * FROM usuarios WHERE usuario = ?", (usuario,)).fetchone()
            if fila and fila["activo"] and _clave_correcta(fila, clave):
                with _candado:
                    _fallidos().pop(llave, None)
                _entrar(fila)
                return redirect(_siguiente_seguro(siguiente))
            _anotar_fallido(llave)
            flash("Usuario o contraseña incorrectos. Fijate que no esté activada la tecla de mayúsculas y que "
                  "estés en el programa correcto: el de la PC y el de internet tienen cada uno sus propios usuarios.",
                  "error")
        return render_template("ingresar.html", usuario=usuario, siguiente=siguiente), 401
    return render_template("ingresar.html", usuario="", siguiente=siguiente)


@bp.route("/primer-usuario", methods=["GET", "POST"])
def primer_usuario():
    if hay_usuarios():
        return redirect(url_for("usuarios.ingresar"))
    if current_app.config.get("EN_INTERNET"):
        # En internet no se deja crear el administrador desde la página: lo tiene que haber puesto quien lo instaló.
        return render_template("primer_usuario.html", en_internet=True, d={}, errores=[]), 503
    d = {k: request.form.get(k, "").strip() for k in ("nombre", "usuario")}
    errores = []
    if request.method == "POST":
        errores = _validar(d["usuario"], d["nombre"], request.form.get("clave", ""),
                           request.form.get("clave2", ""), nuevo=True)
        if not errores:
            uid = crear_usuario(d["usuario"], d["nombre"], request.form["clave"], admin=True)
            _entrar(get_db().execute("SELECT * FROM usuarios WHERE id = ?", (uid,)).fetchone())
            flash(f"Listo, {d['nombre']}: sos el administrador. Desde Usuarios podés crear los de los demás.", "ok")
            return redirect(url_for("stock.inicio"))
    return render_template("primer_usuario.html", en_internet=False, d=d, errores=errores)


@bp.route("/salir", methods=["POST"])
def salir():
    session.clear()
    flash("Saliste del programa.", "ok")
    return redirect(url_for("usuarios.ingresar"))


def _validar(usuario, nombre, clave, clave2, nuevo, uid=None):
    errores = []
    if nuevo:
        if not usuario:
            errores.append("Falta el usuario (el nombre corto para entrar, por ejemplo: juan).")
        elif " " in usuario:
            errores.append("El usuario va sin espacios.")
        elif get_db().execute("SELECT 1 FROM usuarios WHERE usuario = ? AND id IS NOT ?", (usuario, uid)).fetchone():
            errores.append(f"Ya hay un usuario «{usuario}».")
    if not nombre:
        errores.append("Falta el nombre.")
    if nuevo or clave or clave2:
        if len(clave) < LARGO_MINIMO:
            errores.append(f"La contraseña tiene que tener al menos {LARGO_MINIMO} letras o números.")
        elif clave != clave2:
            errores.append("Las dos contraseñas no coinciden.")
    return errores


def _admins_activos(excepto=None):
    return get_db().execute("SELECT COUNT(*) FROM usuarios WHERE admin = 1 AND activo = 1 AND id IS NOT ?",
                            (excepto,)).fetchone()[0]


@bp.route("/usuarios")
@solo_admin
def lista():
    filas = get_db().execute("SELECT * FROM usuarios ORDER BY activo DESC, nombre COLLATE NOCASE").fetchall()
    return render_template("usuarios.html", usuarios=filas)


@bp.route("/usuarios/nuevo", methods=["GET", "POST"])
@bp.route("/usuarios/<int:uid>", methods=["GET", "POST"])
@solo_admin
def editar(uid=None):
    db = get_db()
    fila = None
    if uid is not None:
        fila = db.execute("SELECT * FROM usuarios WHERE id = ?", (uid,)).fetchone()
        if not fila:
            abort(404)
    if request.method == "GET":
        d = dict(fila) if fila else {"usuario": "", "nombre": "", "admin": 0, "activo": 1}
        return render_template("usuario_form.html", u=fila, d=d, errores=[])

    d = {"usuario": request.form.get("usuario", "").strip() if not fila else fila["usuario"],
         "nombre": request.form.get("nombre", "").strip(),
         "admin": 1 if request.form.get("admin") else 0,
         "activo": 1 if request.form.get("activo") or not fila else 0}
    clave, clave2 = request.form.get("clave", ""), request.form.get("clave2", "")
    errores = _validar(d["usuario"], d["nombre"], clave, clave2, nuevo=fila is None, uid=uid)
    if fila and fila["admin"] and fila["activo"] and not (d["admin"] and d["activo"]) and not _admins_activos(uid):
        errores.append("Tiene que quedar al menos un administrador activo.")
    if errores:
        return render_template("usuario_form.html", u=fila, d=d, errores=errores)
    if fila is None:
        crear_usuario(d["usuario"], d["nombre"], clave, admin=d["admin"])
        flash(f"Usuario «{d['usuario']}» creado. Pasale la contraseña a {d['nombre']}.", "ok")
    else:
        db.execute("UPDATE usuarios SET nombre = ?, admin = ?, activo = ? WHERE id = ?",
                   (d["nombre"], d["admin"], d["activo"], uid))
        if clave:
            db.execute("UPDATE usuarios SET clave_hash = ? WHERE id = ?", (generate_password_hash(clave), uid))
        db.commit()
        if uid == g.usuario["id"]:
            _entrar(db.execute("SELECT * FROM usuarios WHERE id = ?", (uid,)).fetchone())
        flash(f"Usuario «{d['usuario']}» guardado." + (" La contraseña nueva ya vale." if clave else ""), "ok")
    return redirect(url_for("usuarios.lista"))


@bp.route("/mi-clave", methods=["GET", "POST"])
def mi_clave():
    errores = []
    if request.method == "POST":
        if not check_password_hash(g.usuario["clave_hash"], request.form.get("actual", "")):
            errores.append("La contraseña actual no es esa.")
        clave, clave2 = request.form.get("clave", ""), request.form.get("clave2", "")
        if len(clave) < LARGO_MINIMO:
            errores.append(f"La contraseña nueva tiene que tener al menos {LARGO_MINIMO} letras o números.")
        elif clave != clave2:
            errores.append("Las dos contraseñas nuevas no coinciden.")
        if not errores:
            db = get_db()
            db.execute("UPDATE usuarios SET clave_hash = ? WHERE id = ?",
                       (generate_password_hash(clave), g.usuario["id"]))
            db.commit()
            _entrar(db.execute("SELECT * FROM usuarios WHERE id = ?", (g.usuario["id"],)).fetchone())
            flash("Contraseña cambiada.", "ok")
            return redirect(url_for("stock.inicio"))
    return render_template("mi_clave.html", errores=errores)


@bp.route("/copia-de-seguridad")
@solo_admin
def copia():
    return render_template("copia.html", hora=datetime.now())


@bp.route("/copia-de-seguridad/descargar", methods=["POST"])
@solo_admin
def copia_descargar():
    """Un .zip con toda la base y todas las fotos, para guardar fuera del servidor."""
    ruta_db = current_app.config["DATABASE"]
    fotos = current_app.config["FOTOS"]
    carpeta_tmp = tempfile.mkdtemp(prefix="copia-")
    respaldar(ruta_db, carpeta_tmp, "stock.db")
    nombre = f"control-de-stock_{datetime.now():%Y-%m-%d_%H%M}.zip"
    ruta_zip = os.path.join(carpeta_tmp, nombre)
    with zipfile.ZipFile(ruta_zip, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(os.path.join(carpeta_tmp, "stock.db"), "datos/stock.db")
        if os.path.isdir(fotos):
            for archivo in sorted(os.listdir(fotos)):
                completo = os.path.join(fotos, archivo)
                if os.path.isfile(completo):
                    z.write(completo, f"datos/fotos/{archivo}", compress_type=zipfile.ZIP_STORED)

    @after_this_request
    def _borrar(respuesta):
        @respuesta.call_on_close
        def _limpiar():
            for archivo in os.listdir(carpeta_tmp):
                try:
                    os.remove(os.path.join(carpeta_tmp, archivo))
                except OSError:
                    pass
            try:
                os.rmdir(carpeta_tmp)
            except OSError:
                pass
        return respuesta

    return send_file(ruta_zip, as_attachment=True, download_name=nombre, mimetype="application/zip")


@bp.route("/copia-de-seguridad/subir", methods=["POST"])
@solo_admin
def copia_subir():
    """Volver a una copia bajada antes (o pasar los datos de la PC al servidor): reemplaza TODOS los datos."""
    archivo = request.files.get("copia")
    if not request.form.get("entiendo"):
        flash("Marcá la casilla que confirma que se reemplazan todos los datos.", "error")
        return redirect(url_for("usuarios.copia"))
    if not archivo or not archivo.filename:
        flash("Elegí el archivo .zip de la copia.", "error")
        return redirect(url_for("usuarios.copia"))
    carpeta_tmp = tempfile.mkdtemp(prefix="subida-")
    ruta_zip = os.path.join(carpeta_tmp, "copia.zip")
    archivo.save(ruta_zip)
    try:
        with zipfile.ZipFile(ruta_zip) as z:
            nombres = z.namelist()
            base = next((n for n in nombres if n == "stock.db" or n.endswith("datos/stock.db")), None)
            if not base:
                raise ValueError("el .zip no tiene la base (datos/stock.db)")
            prefijo = base[: -len("stock.db")]
            ruta_nueva = os.path.join(carpeta_tmp, "nueva.db")
            with z.open(base) as origen, open(ruta_nueva, "wb") as destino:
                destino.write(origen.read())
            nueva = sqlite3.connect(ruta_nueva)
            try:
                if nueva.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or not nueva.execute(
                        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'empresas'").fetchone():
                    raise ValueError("la base de la copia no es del programa o está dañada")
            finally:
                nueva.close()
            fotos = [n for n in nombres if n.startswith(prefijo + "fotos/") and not n.endswith("/")]
            # Antes de reemplazar, guardar lo que hay ahora (por si se subió la copia equivocada).
            ruta_db = current_app.config["DATABASE"]
            sello = datetime.now().strftime("%Y-%m-%d_%H%M%S")
            respaldar(ruta_db, os.path.join(os.path.dirname(ruta_db), "respaldos"), f"antes-de-subir-copia_{sello}.db")
            carpeta_fotos = current_app.config["FOTOS"]
            for n in fotos:
                relativo = n[len(prefijo + "fotos/"):]
                partes = [p for p in relativo.split("/") if p]
                if not partes or any(p in (".", "..") or "\\" in p or ":" in p for p in partes):
                    continue
                destino = os.path.join(carpeta_fotos, *partes)
                os.makedirs(os.path.dirname(destino), exist_ok=True)
                with z.open(n) as origen, open(destino, "wb") as salida:
                    salida.write(origen.read())
    except (zipfile.BadZipFile, ValueError, sqlite3.DatabaseError) as error:
        flash(f"No se pudo usar esa copia: {error}. No se cambió nada.", "error")
        return redirect(url_for("usuarios.copia"))
    finally:
        try:
            os.remove(ruta_zip)
        except OSError:
            pass

    # Copiar la base subida encima de la actual (de forma segura, aunque esté abierta) y ponerla al día.
    from .db import close_db, init_db
    close_db()
    nueva = sqlite3.connect(ruta_nueva)
    actual = sqlite3.connect(current_app.config["DATABASE"])
    try:
        nueva.backup(actual)
    finally:
        actual.close()
        nueva.close()
        try:
            os.remove(ruta_nueva)
            os.rmdir(carpeta_tmp)
        except OSError:
            pass
    init_db()
    admin_inicial_desde_variables()
    session.clear()
    if hay_usuarios():
        flash("Listo: se cargó la copia. Entrá con un usuario de esa copia.", "ok")
        return redirect(url_for("usuarios.ingresar"))
    flash("Listo: se cargó la copia (no tenía usuarios). Creá el administrador.", "ok")
    return redirect(url_for("usuarios.primer_usuario"))
