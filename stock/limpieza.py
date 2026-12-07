"""Limpiar datos de prueba: borrar de una vez un apartado entero (remitos, trasvasos, pallets, productos...).

Es para la etapa de prueba y error: en vez de borrar remito por remito, se elige qué apartado vaciar y de qué
empresa (o de todas). Antes de borrar se guarda una copia de la base en datos/respaldos
(antes-de-limpiar_<fecha>.db) y desde la misma pantalla se puede volver a como estaba.

Las listas de configuración (tipos de envase, insumos) no se tocan. Las fotos quedan en la carpeta datos/fotos
para que, si se deshace la limpieza, los remitos las vuelvan a encontrar.
"""
import os
import sqlite3
from datetime import datetime

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for

from . import correcciones as cr
from .db import get_db, respaldar
from .formato import formato_numero
from .historial import lotes_con_saldo_negativo

bp = Blueprint("limpieza", __name__)


@bp.before_request
def _solo_admin():
    if not g.get("usuario") or not g.usuario["admin"]:
        flash("Limpiar datos lo puede hacer solo un administrador.", "error")
        return redirect(url_for("stock.inicio"))

PALABRA = "BORRAR"
PREFIJO = "antes-de-limpiar_"

# (clave, título, qué incluye). El orden es el de la pantalla.
SECCIONES = [
    ("movimientos", "Remitos y todo el stock",
     "Todos los remitos de ingreso y egreso (también el stock inicial y lo importado del Excel), los trasvasos, "
     "los pallets, los envases vacíos y sucios y los lotes. El stock queda en cero. Los productos y las "
     "empresas quedan."),
    ("trasvasos", "Solo los trasvasos",
     "Los trasvasos con sus dos remitos (lo que salió y lo que quedó envasado) y los envases que usaron. "
     "El resto de los remitos queda."),
    ("pallets", "Solo los pallets",
     "Los pallets con sus etiquetas y dónde estaban ubicados. El stock no cambia: la mercadería sigue en los "
     "remitos, solo que sin pallet (después se pueden volver a armar)."),
    ("productos", "Productos",
     "Los productos y, como los remitos los usan, también todo lo de «Remitos y todo el stock»."),
    ("empresas", "Empresas",
     "Las empresas y todo lo que tienen: productos, remitos, trasvasos, pallets y envases."),
    ("ubicaciones", "Ubicaciones del depósito",
     "Las calles y estibas cargadas en Depósito. Los pallets quedan, pero sin ubicación. Es para todas las "
     "empresas a la vez (las ubicaciones no son de una empresa)."),
    ("cambios", "Registro de cambios y borrados",
     "La lista de Movimientos → Cambios y borrados."),
]
NOMBRES = {k: t for k, t, _ in SECCIONES}

# Lo que se cuenta para mostrar cuánto se va a borrar: (tabla, cómo se llama en pantalla: uno, varios).
TABLAS = [
    ("empresas", "empresa", "empresas"),
    ("productos", "producto", "productos"),
    ("movimientos", "remito", "remitos"),
    ("movimiento_items", "renglón de remito", "renglones de remitos"),
    ("trasvasos", "trasvaso", "trasvasos"),
    ("lotes", "lote", "lotes"),
    ("pallets", "pallet", "pallets"),
    ("ubicaciones", "ubicación", "ubicaciones"),
    ("envase_movs", "anotación de envases vacíos y sucios", "anotaciones de envases vacíos y sucios"),
    ("movimiento_fotos", "foto de remito", "fotos de remitos"),
    ("cambios", "anotación en Cambios y borrados", "anotaciones en Cambios y borrados"),
]


def _carpeta_respaldos():
    return os.path.join(os.path.dirname(current_app.config["DATABASE"]), "respaldos")


def _ids(sql, params=()):
    return [r[0] for r in get_db().execute(sql, params).fetchall()]


def _marcas(ids):
    return ",".join("?" * len(ids))


def _filtro(empresa_id, columna="empresa_id"):
    return (f" WHERE {columna} = ?", [empresa_id]) if empresa_id else ("", [])


def _borrar_pallets(ids):
    db = get_db()
    for i in range(0, len(ids), 500):
        parte = ids[i:i + 500]
        db.execute(f"DELETE FROM pallet_movs WHERE pallet_id IN ({_marcas(parte)})", parte)
        db.execute(f"DELETE FROM pallet_ubicaciones WHERE pallet_id IN ({_marcas(parte)})", parte)
        db.execute(f"DELETE FROM pallets WHERE id IN ({_marcas(parte)})", parte)


def _borrar_movimientos(ids):
    db = get_db()
    for mid in ids:
        m = db.execute("SELECT * FROM movimientos WHERE id = ?", (mid,)).fetchone()
        if m:
            cr.borrar_movimiento(m)  # también saca lo que hizo en los pallets y los lotes que quedan vacíos


def _limpiar_movimientos(empresa_id):
    """Remitos, trasvasos, pallets, envases vacíos y lotes de la empresa (o de todas)."""
    db = get_db()
    where, p = _filtro(empresa_id)
    # Primero los egresos, así los pallets se van vaciando en orden.
    _borrar_movimientos(_ids(f"SELECT id FROM movimientos{where} ORDER BY tipo = 'INGRESO', id", p))
    _borrar_pallets(_ids(f"SELECT id FROM pallets{where}", p))
    db.execute(f"DELETE FROM envase_movs{where}", p)
    db.execute("DELETE FROM envase_movs WHERE trasvaso_id IN (SELECT id FROM trasvasos"
               + (" WHERE empresa_id = ?)" if empresa_id else ")"), p)
    db.execute(f"DELETE FROM trasvasos{where}", p)
    sql_lotes = "SELECT l.id FROM lotes l JOIN productos pr ON pr.id = l.producto_id"
    cr.limpiar_lotes(_ids(sql_lotes + (" WHERE pr.empresa_id = ?" if empresa_id else ""), p))


def _limpiar_trasvasos(empresa_id):
    db = get_db()
    where, p = _filtro(empresa_id)
    trasvasos = _ids(f"SELECT id FROM trasvasos{where}", p)
    for i in range(0, len(trasvasos), 500):
        parte = trasvasos[i:i + 500]
        _borrar_movimientos(_ids(f"""SELECT id FROM movimientos WHERE trasvaso_id IN ({_marcas(parte)})
                                    ORDER BY tipo = 'INGRESO', id""", parte))
        db.execute(f"DELETE FROM envase_movs WHERE trasvaso_id IN ({_marcas(parte)})", parte)
        db.execute(f"DELETE FROM trasvasos WHERE id IN ({_marcas(parte)})", parte)


def _limpiar_pallets(empresa_id):
    where, p = _filtro(empresa_id)
    _borrar_pallets(_ids(f"SELECT id FROM pallets{where}", p))


def _limpiar_productos(empresa_id):
    db = get_db()
    _limpiar_movimientos(empresa_id)
    where, p = _filtro(empresa_id)
    productos = _ids(f"SELECT id FROM productos{where}", p)
    for i in range(0, len(productos), 500):
        parte = productos[i:i + 500]
        # Lo que pudo quedar de pallets armados a mano con estos productos.
        db.execute(f"DELETE FROM pallet_movs WHERE producto_id IN ({_marcas(parte)})", parte)
        db.execute(f"DELETE FROM lotes WHERE producto_id IN ({_marcas(parte)})", parte)
        db.execute(f"DELETE FROM productos WHERE id IN ({_marcas(parte)})", parte)


def _limpiar_empresas(empresa_id):
    db = get_db()
    _limpiar_productos(empresa_id)
    where, p = _filtro(empresa_id)
    db.execute(f"DELETE FROM cambios{where}", p)
    db.execute(f"DELETE FROM empresas{where.replace('empresa_id', 'id')}", p)


def _limpiar_ubicaciones(_empresa_id):
    db = get_db()
    db.execute("UPDATE pallets SET ubicacion_id = NULL")
    db.execute("DELETE FROM pallet_ubicaciones")
    db.execute("DELETE FROM ubicaciones")


def _limpiar_cambios(empresa_id):
    where, p = _filtro(empresa_id)
    get_db().execute(f"DELETE FROM cambios{where}", p)


LIMPIAR = {
    "movimientos": _limpiar_movimientos, "trasvasos": _limpiar_trasvasos, "pallets": _limpiar_pallets,
    "productos": _limpiar_productos, "empresas": _limpiar_empresas, "ubicaciones": _limpiar_ubicaciones,
    "cambios": _limpiar_cambios,
}


def leer_secciones(valores, empresa_id):
    """Las secciones elegidas, en orden. Las ubicaciones solo se limpian con «todas las empresas»."""
    elegidas = [k for k, _, _ in SECCIONES if k in valores]
    if empresa_id and "ubicaciones" in elegidas:
        elegidas.remove("ubicaciones")
    return elegidas


def contar():
    db = get_db()
    return {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t, _, _ in TABLAS}


def limpiar(secciones, empresa_id):
    """Borra las secciones elegidas. No hace commit. Devuelve [(qué, cuántos)] de lo que se borró."""
    antes = contar()
    for clave in secciones:
        LIMPIAR[clave](empresa_id)
    despues = contar()
    return [(uno if antes[t] - despues[t] == 1 else varios, antes[t] - despues[t])
            for t, uno, varios in TABLAS if antes[t] != despues[t]]


def vista_previa(secciones, empresa_id):
    """Lo que se borraría y los lotes que quedarían en negativo, sin borrar nada."""
    db = get_db()
    negativos_antes = {n["lote_id"] for n in lotes_con_saldo_negativo()}
    try:
        borrado = limpiar(secciones, empresa_id)
        negativos = [n for n in lotes_con_saldo_negativo() if n["lote_id"] not in negativos_antes]
    finally:
        db.rollback()
    return borrado, negativos


def respaldos():
    """Las copias guardadas antes de cada limpieza, la más nueva primero: [(archivo, fecha legible)]."""
    carpeta = _carpeta_respaldos()
    if not os.path.isdir(carpeta):
        return []
    res = []
    for archivo in sorted((f for f in os.listdir(carpeta) if f.startswith(PREFIJO) and f.endswith(".db")),
                          reverse=True):
        try:
            cuando = datetime.strptime(archivo[len(PREFIJO):-3], "%Y-%m-%d_%H%M%S")
            res.append((archivo, cuando.strftime("%d/%m/%Y a las %H:%M")))
        except ValueError:
            continue
    return res


def _texto(borrado):
    return ", ".join(f"{formato_numero(n)} {nombre}" for nombre, n in borrado)


@bp.route("/limpiar", methods=["GET", "POST"])
def limpiar_datos():
    db = get_db()
    empresas = db.execute("SELECT id, nombre FROM empresas ORDER BY nombre").fetchall()
    form = request.form if request.method == "POST" else request.args
    try:
        empresa_id = int(form.get("empresa_id") or 0) or None
    except ValueError:
        empresa_id = None
    if empresa_id and not any(e["id"] == empresa_id for e in empresas):
        empresa_id = None
    secciones = leer_secciones(form.getlist("seccion"), empresa_id)
    nombre_empresa = next((e["nombre"] for e in empresas if e["id"] == empresa_id), None)
    datos = dict(secciones_disponibles=SECCIONES, empresas=empresas, empresa_id=empresa_id, elegidas=secciones,
                 nombre_empresa=nombre_empresa, palabra=PALABRA, respaldos=respaldos()[:10], nombres=NOMBRES)

    if request.method == "GET" or form.get("paso") == "volver":
        return render_template("limpiar.html", **datos)
    if not secciones:
        flash("Marcá al menos un apartado para limpiar.", "error")
        return render_template("limpiar.html", **datos)

    if form.get("paso") != "confirmar" or form.get("palabra", "").strip().upper() != PALABRA:
        if form.get("paso") == "confirmar":
            flash(f"Para borrar tenés que escribir la palabra {PALABRA}. No se borró nada.", "error")
        borrado, negativos = vista_previa(secciones, empresa_id)
        return render_template("limpiar_confirmar.html", borrado=borrado, negativos=negativos, **datos)

    sello = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    copia = f"{PREFIJO}{sello}.db"
    respaldar(current_app.config["DATABASE"], _carpeta_respaldos(), copia)
    try:
        borrado = limpiar(secciones, empresa_id)
        detalle = "\n".join(
            [f"Limpieza de datos: {', '.join(NOMBRES[s] for s in secciones)}",
             f"Empresa: {nombre_empresa or 'todas'}",
             f"Se borró: {_texto(borrado) or 'nada (ya estaba vacío)'}",
             f"Copia de antes: datos/respaldos/{copia}"])
        # Si se borró la empresa, la anotación queda sin empresa (el nombre va en el detalle).
        cr.anotar("BORRADO", detalle, empresa_id=None if "empresas" in secciones else empresa_id, tipo="LIMPIEZA")
        db.commit()
    except Exception:
        db.rollback()
        raise
    if borrado:
        flash(f"Listo, se borró: {_texto(borrado)}. Antes se guardó una copia ({copia}): si te equivocaste, "
              "abajo podés volver a como estaba.", "ok")
    else:
        flash("No había nada para borrar en lo que elegiste.", "aviso")
    return redirect(url_for("limpieza.limpiar_datos"))


@bp.route("/limpiar/deshacer", methods=["POST"])
def deshacer():
    archivo = request.form.get("archivo", "")
    disponibles = dict(respaldos())
    if archivo not in disponibles:
        flash("No encontré esa copia.", "error")
        return redirect(url_for("limpieza.limpiar_datos"))
    if not request.form.get("entiendo"):
        flash("Marcá la casilla que dice que entendés lo que pasa al volver atrás. No se cambió nada.", "error")
        return redirect(url_for("limpieza.limpiar_datos"))
    ruta = current_app.config["DATABASE"]
    sello = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    # Por las dudas, también se guarda cómo estaba justo antes de volver atrás.
    respaldar(ruta, _carpeta_respaldos(), f"antes-de-deshacer_{sello}.db")
    origen = sqlite3.connect(os.path.join(_carpeta_respaldos(), archivo))
    try:
        db = get_db()
        db.commit()
        origen.backup(db)
    finally:
        origen.close()
    flash(f"Listo: los datos volvieron a como estaban el {disponibles[archivo]}, antes de esa limpieza. "
          f"Lo de ahora quedó guardado en datos/respaldos/antes-de-deshacer_{sello}.db.", "ok")
    return redirect(url_for("limpieza.limpiar_datos"))
