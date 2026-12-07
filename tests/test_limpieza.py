"""Pedido del 07/12: una opción para limpiar los apartados (datos de prueba), con copia para volver atrás."""
import os
from html import unescape

from stock.db import get_db
from test_deposito import estibas, ingreso_con_pallets
from test_stock import crear_empresa, crear_producto, movimiento
from test_trasvasos import TAMBORES, anotar, preparar, trasvaso


def texto(r):
    return unescape(r.get_data(as_text=True))


def cuenta(app, tabla, where="", *params):
    with app.app_context():
        return get_db().execute(f"SELECT COUNT(*) FROM {tabla} {where}", params).fetchone()[0]


def dos_empresas(client):
    crear_empresa(client, "Acme SA")
    crear_empresa(client, "Copsa")
    crear_producto(client, 1, "A1")
    crear_producto(client, 2, "C1")
    assert movimiento(client, "ingreso", [(1, "10", "L1")], remito="R-1", empresa_id=1).status_code == 302
    assert movimiento(client, "egreso", [(1, "4", 1)], remito="E-1", empresa_id=1,
                      fecha="2026-11-11").status_code == 302
    assert movimiento(client, "ingreso", [(2, "5", "X")], remito="R-2", empresa_id=2).status_code == 302


def limpiar(client, secciones, empresa_id="", palabra="BORRAR"):
    return client.post("/limpiar", data={"empresa_id": empresa_id, "seccion": secciones, "paso": "confirmar",
                                         "palabra": palabra})


def test_pantalla_y_vista_previa_no_borra(app, client):
    dos_empresas(client)
    pagina = texto(client.get("/limpiar"))
    assert "Limpiar datos" in pagina and "Remitos y todo el stock" in pagina and "no hay nada para volver" in pagina
    r = client.post("/limpiar", data={"empresa_id": "1", "seccion": ["movimientos"]})
    vista = texto(r)
    assert r.status_code == 200 and "Acme SA" in vista and "<strong>2</strong> remitos" in vista
    assert "escribí <strong>BORRAR</strong>" in vista
    assert cuenta(app, "movimientos") == 3  # la vista previa no borra nada
    # Sin la palabra no borra.
    r = limpiar(client, ["movimientos"], "1", palabra="dale")
    assert "tenés que escribir la palabra BORRAR" in texto(r) and cuenta(app, "movimientos") == 3
    # Sin apartados, avisa.
    assert "Marcá al menos un apartado" in texto(client.post("/limpiar", data={"empresa_id": ""}))


def test_limpiar_remitos_de_una_empresa_y_volver_atras(app, client):
    dos_empresas(client)
    r = limpiar(client, ["movimientos"], "1")
    assert r.status_code == 302
    pagina = texto(client.get(r.headers["Location"]))
    assert "Listo, se borró: 2 remitos" in pagina and "Antes de la limpieza del" in pagina
    assert cuenta(app, "movimientos", "WHERE empresa_id = 1") == 0
    assert cuenta(app, "movimientos", "WHERE empresa_id = 2") == 1  # la otra empresa queda
    assert cuenta(app, "lotes", "WHERE producto_id = 1") == 0
    assert cuenta(app, "productos") == 2 and cuenta(app, "empresas") == 2
    assert "Limpieza de datos" in texto(client.get("/movimientos/cambios"))
    respaldos = os.listdir(os.path.join(os.path.dirname(app.config["DATABASE"]), "respaldos"))
    copia = next(f for f in respaldos if f.startswith("antes-de-limpiar_"))
    # Volver atrás pide marcar la casilla.
    r = client.post("/limpiar/deshacer", data={"archivo": copia}, follow_redirects=True)
    assert "Marcá la casilla" in texto(r) and cuenta(app, "movimientos") == 1
    r = client.post("/limpiar/deshacer", data={"archivo": copia, "entiendo": "1"}, follow_redirects=True)
    assert "volvieron a como estaban" in texto(r)
    assert cuenta(app, "movimientos") == 3 and cuenta(app, "cambios") == 0
    assert client.post("/limpiar/deshacer", data={"archivo": "../stock.db", "entiendo": "1"},
                       follow_redirects=True).status_code == 200
    assert cuenta(app, "movimientos") == 3


def test_limpiar_empresas_borra_todo_lo_suyo(app, client):
    dos_empresas(client)
    estibas(client, hasta=3)
    ingreso_con_pallets(client, [(1, "5", "L2")], remito="R-9")
    vista = texto(client.post("/limpiar", data={"empresa_id": "1", "seccion": ["empresas"]}))
    assert "<strong>1</strong> empresa<" in vista and "<strong>1</strong> producto<" in vista
    assert limpiar(client, ["empresas"], "1").status_code == 302
    assert cuenta(app, "empresas") == 1 and cuenta(app, "productos") == 1 and cuenta(app, "pallets") == 0
    assert cuenta(app, "movimientos") == 1 and cuenta(app, "ubicaciones") == 3
    assert client.get("/").status_code == 200


def test_limpiar_todo(app, client):
    dos_empresas(client)
    estibas(client, hasta=3)
    todo = ["movimientos", "trasvasos", "pallets", "productos", "empresas", "ubicaciones", "cambios"]
    assert limpiar(client, todo).status_code == 302
    for tabla in ("empresas", "productos", "movimientos", "lotes", "pallets", "ubicaciones"):
        assert cuenta(app, tabla) == 0, tabla
    assert cuenta(app, "envases") > 0 and cuenta(app, "insumos") > 0  # las listas quedan
    for url in ("/", "/movimientos", "/productos", "/empresas", "/pallets", "/deposito", "/trasvasos", "/limpiar"):
        assert client.get(url).status_code == 200, url


def test_ubicaciones_solo_con_todas_las_empresas(app, client):
    dos_empresas(client)
    estibas(client, hasta=3)
    r = client.post("/limpiar", data={"empresa_id": "1", "seccion": ["ubicaciones"]})
    assert "Marcá al menos un apartado" in texto(r)
    assert limpiar(client, ["ubicaciones"]).status_code == 302 and cuenta(app, "ubicaciones") == 0


def test_limpiar_pallets_no_cambia_el_stock(app, client):
    crear_empresa(client)
    from test_stock import crear_producto_pallet
    crear_producto_pallet(client)
    ingreso_con_pallets(client, [(1, "100", "L1", "31/12/2027")])
    assert cuenta(app, "pallets") == 3
    assert limpiar(client, ["pallets"], "1").status_code == 302
    assert cuenta(app, "pallets") == 0 and cuenta(app, "pallet_movs") == 0 and cuenta(app, "movimientos") == 1


def test_limpiar_solo_trasvasos(app, client):
    preparar(client)
    anotar(client, app, "Tambores de chapa", "ENTRAN_VACIOS", 100)
    assert trasvaso(client, app, [(TAMBORES, "80", "L-BG1", "2028-01-31")],
                    envases={("Tambores de chapa", "VACIO"): 80}, crear_pallets="1").status_code == 302
    assert movimiento(client, "ingreso", [(TAMBORES, "4", "OTRO")], remito="R-5").status_code == 302
    assert limpiar(client, ["trasvasos"], "1").status_code == 302
    assert cuenta(app, "trasvasos") == 0 and cuenta(app, "pallets") == 0
    assert cuenta(app, "movimientos") == 1  # el remito suelto queda
    assert cuenta(app, "envase_movs", "WHERE trasvaso_id IS NOT NULL") == 0
    assert cuenta(app, "envase_movs", "WHERE trasvaso_id IS NULL") == 1  # los vacíos que entraron a mano
