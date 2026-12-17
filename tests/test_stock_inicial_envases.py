"""Stock inicial de envases vacíos y sucios (pedido del 17/12): los que cada cliente ya tenía en el depósito se
usan en trasvasos y egresos sin hacer un ingreso."""
from io import BytesIO

from openpyxl import Workbook, load_workbook

from stock.db import get_db
from test_stock import importar, movimiento
from test_trasvasos import TAMBORES, envase, preparar, saldo, texto, trasvaso

DESTINO = [(TAMBORES, 20, "L1", "")]
VACIOS = {("Tambores de chapa", "VACIO"): 20, ("Cisternas", "VACIO"): 3}


def motivos(app, empresa_id=1):
    with app.app_context():
        return [tuple(r) for r in get_db().execute(
            """SELECT v.nombre, m.estado, m.cantidad, m.motivo FROM envase_movs m JOIN envases v ON v.id = m.envase_id
               WHERE m.empresa_id = ? AND m.anulado = 0 ORDER BY m.id""", (empresa_id,))]


def test_el_trasvaso_ofrece_cargar_los_vacios_que_ya_estaban(app, client):
    preparar(client)
    r = trasvaso(client, app, DESTINO, envases=VACIOS)
    assert r.status_code == 200
    html = texto(r)
    assert "esta empresa tiene 0 en el depósito y querés usar 20" in html
    assert 'name="ya_estaban"' in html
    assert "faltan 3 cisternas vacías y 20 tambores de chapa vacíos" in html

    r = trasvaso(client, app, DESTINO, envases=VACIOS, ya_estaban="1")
    assert r.status_code == 302, texto(r)
    assert saldo(app, "Tambores de chapa", "VACIO") == 0
    assert saldo(app, "Cisternas", "VACIO") == 0
    assert ("Tambores de chapa", "VACIO", 20, "STOCK_INICIAL") in motivos(app)
    assert ("Tambores de chapa", "VACIO", -20, "TRASVASO") in motivos(app)
    html = client.get("/trasvasos/envases?empresa_id=1").get_data(True)
    assert "Stock inicial (ya estaban en el depósito)" in html
    assert "+23" not in html and "+20" in html and "+3" in html  # un renglón por tipo de envase


def test_solo_se_carga_lo_que_falta(app, client):
    preparar(client)
    client.post("/trasvasos/envases/inicial", data={"empresa_id": 1, "fecha": "2026-11-01",
                                                     f"env_{envase(app, 'Tambores de chapa')}_VACIO": "15"})
    r = trasvaso(client, app, DESTINO, envases={("Tambores de chapa", "VACIO"): 20}, ya_estaban="1")
    assert r.status_code == 302
    iniciales = [m for m in motivos(app) if m[3] == "STOCK_INICIAL"]
    assert iniciales == [("Tambores de chapa", "VACIO", 15, "STOCK_INICIAL"),
                         ("Tambores de chapa", "VACIO", 5, "STOCK_INICIAL")]
    assert saldo(app, "Tambores de chapa", "VACIO") == 0


def test_borrar_el_trasvaso_deja_el_stock_inicial(app, client):
    preparar(client)
    r = trasvaso(client, app, DESTINO, envases={("Tambores de chapa", "VACIO"): 20}, ya_estaban="1")
    trasvaso_id = int(r.headers["Location"].rstrip("/").split("/")[-1])
    client.post(f"/trasvasos/{trasvaso_id}/borrar")
    assert saldo(app, "Tambores de chapa", "VACIO") == 20


def test_corregir_un_trasvaso_con_mas_vacios(app, client):
    preparar(client)
    r = trasvaso(client, app, DESTINO, envases={("Tambores de chapa", "VACIO"): 20}, ya_estaban="1")
    trasvaso_id = int(r.headers["Location"].rstrip("/").split("/")[-1])
    data = {"fecha": "2026-11-20", "orden": "4521", "origen": "AFUERA", "producto_id": [str(TAMBORES)],
            "cantidad": ["24"], "lote": ["L1"], "vencimiento": [""],
            f"env_{envase(app, 'Tambores de chapa')}_VACIO": "24"}
    r = client.post(f"/trasvasos/{trasvaso_id}/editar", data=data, content_type="multipart/form-data")
    assert r.status_code == 200 and 'name="ya_estaban"' in texto(r)
    r = client.post(f"/trasvasos/{trasvaso_id}/editar", data={**data, "ya_estaban": "1"},
                    content_type="multipart/form-data")
    assert r.status_code == 302, texto(r)
    assert saldo(app, "Tambores de chapa", "VACIO") == 0
    assert sum(m[2] for m in motivos(app) if m[3] == "STOCK_INICIAL") == 24


def test_egreso_de_sucios_que_ya_estaban(app, client):
    preparar(client)
    campo = f"env_{envase(app, 'Tambores de chapa')}_SUCIO"
    r = movimiento(client, "egreso", [], remito="D-1", **{campo: "5"})
    assert r.status_code == 200 and 'name="ya_estaban"' in texto(r)
    r = movimiento(client, "egreso", [], remito="D-1", ya_estaban="1", **{campo: "5"})
    assert r.status_code == 302
    assert saldo(app, "Tambores de chapa", "SUCIO") == 0
    assert ("Tambores de chapa", "SUCIO", 5, "STOCK_INICIAL") in motivos(app)


def test_pagina_de_stock_inicial(app, client):
    preparar(client)
    assert "Guardar el stock inicial" in client.get("/trasvasos/envases/inicial?empresa_id=1").get_data(True)
    tambores, cisternas = envase(app, "Tambores de chapa"), envase(app, "Cisternas")
    r = client.post("/trasvasos/envases/inicial", data={
        "empresa_id": 1, "fecha": "2026-11-01", f"env_{tambores}_VACIO": "40", f"env_{tambores}_SUCIO": "6",
        f"env_{cisternas}_VACIO": "12"}, follow_redirects=True)
    assert "se cargó el stock inicial de envases" in texto(r)
    assert saldo(app, "Tambores de chapa", "VACIO") == 40
    assert saldo(app, "Tambores de chapa", "SUCIO") == 6
    assert saldo(app, "Cisternas", "VACIO") == 12
    # Cargarlo de nuevo lo corrige al número nuevo; lo que queda en blanco no cambia.
    client.post("/trasvasos/envases/inicial", data={"empresa_id": 1, "fecha": "2026-11-01",
                                                     f"env_{tambores}_VACIO": "35"})
    assert saldo(app, "Tambores de chapa", "VACIO") == 35
    assert saldo(app, "Cisternas", "VACIO") == 12
    # Ya se pueden usar en un trasvaso sin marcar nada.
    r = trasvaso(client, app, DESTINO, envases={("Tambores de chapa", "VACIO"): 20})
    assert r.status_code == 302
    assert saldo(app, "Tambores de chapa", "VACIO") == 15
    r = client.post("/trasvasos/envases/inicial", data={"empresa_id": 1, f"env_{tambores}_VACIO": "-3"},
                    follow_redirects=True)
    assert "no es un número válido" in texto(r)


def _libro(hojas):
    wb = Workbook()
    wb.remove(wb.active)
    for titulo, filas in hojas:
        ws = wb.create_sheet(titulo)
        for f in filas:
            ws.append(list(f))
    salida = BytesIO()
    wb.save(salida)
    salida.seek(0)
    return salida


def test_importar_excel_solo_envases(app, client):
    preparar(client)
    archivo = _libro([("Envases vacíos", [("Empresa", "Tipo de envase", "Vacíos", "Sucios"),
                                          ("ACME SA", "tambores de chapa", 30, 4),
                                          ("Copsa", "Bidones", "10", None)])])
    r = importar(client, archivo)
    assert "Importación terminada" in texto(r), texto(r)
    assert saldo(app, "Tambores de chapa", "VACIO") == 30
    assert saldo(app, "Tambores de chapa", "SUCIO") == 4
    with app.app_context():
        db = get_db()
        copsa = db.execute("SELECT id FROM empresas WHERE nombre = 'Copsa'").fetchone()[0]
        assert db.execute("SELECT lleva_vacios FROM envases WHERE nombre = 'Bidones'").fetchone()[0] == 1
    assert saldo(app, "Bidones", "VACIO", empresa_id=copsa) == 10


def test_importar_excel_productos_y_envases(app, client):
    preparar(client)
    archivo = _libro([
        ("Conteo", [("Empresa", "Código", "Descripción", "Cantidad"), ("Acme SA", "N-1", "Nuevo", 5)]),
        ("Envases vacíos", [("Empresa", "Tipo de envase", "Vacíos", "Sucios"), ("Acme SA", "Cisternas", 7, ""),
                            ("Acme SA", "Tambores de chapa", "x", "")]),
    ])
    r = importar(client, archivo)
    assert "No se importó nada" in texto(r) and "fila 3" in texto(r)
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM productos WHERE codigo = 'N-1'").fetchone()[0] == 0
    archivo = _libro([
        ("Conteo", [("Empresa", "Código", "Descripción", "Cantidad"), ("Acme SA", "N-1", "Nuevo", 5)]),
        ("Envases vacíos", [("Empresa", "Tipo de envase", "Vacíos", "Sucios"), ("Acme SA", "Cisternas", 7, "")]),
    ])
    assert "Importación terminada" in texto(importar(client, archivo))
    assert saldo(app, "Cisternas", "VACIO") == 7
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM productos WHERE codigo = 'N-1'").fetchone()[0] == 1


def test_la_plantilla_trae_la_hoja_de_envases(client):
    wb = load_workbook(BytesIO(client.get("/importar/plantilla").data))
    assert wb.sheetnames == ["Conteo", "Envases vacíos"]
    assert [c.value for c in wb["Envases vacíos"][1]] == ["Empresa", "Tipo de envase", "Vacíos", "Sucios"]
