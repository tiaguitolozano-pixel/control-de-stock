"""Pruebas del ingreso con usuario y contraseña, los usuarios y la copia de seguridad (para usarlo por internet)."""
import io
import zipfile

from conftest import entrar
from stock import create_app
from stock.db import get_db


def test_sin_usuarios_pide_crear_el_administrador(app):
    c = app.test_client()
    r = c.get("/")
    assert r.status_code == 302 and "/primer-usuario" in r.headers["Location"]
    r = c.post("/primer-usuario", data={"nombre": "Tiago", "usuario": "tiago", "clave": "corta", "clave2": "corta"})
    assert "al menos 8".encode() in r.data
    r = c.post("/primer-usuario", data={"nombre": "Tiago", "usuario": "tiago", "clave": "una-clave-larga",
                                        "clave2": "una-clave-larga"})
    assert r.status_code == 302
    assert c.get("/").status_code == 200
    # ya hay usuario: la pantalla del primero no se ofrece más
    assert "/ingresar" in app.test_client().get("/primer-usuario").headers["Location"]


def test_en_internet_no_se_crea_el_primero_desde_la_pagina(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCK_EN_INTERNET", "1")
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "t.db")})
    c = app.test_client()
    assert c.post("/primer-usuario", data={"nombre": "X", "usuario": "x", "clave": "12345678",
                                           "clave2": "12345678"}).status_code == 503
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM usuarios").fetchone()[0] == 0


def test_admin_inicial_desde_variables(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCK_EN_INTERNET", "1")
    monkeypatch.setenv("STOCK_ADMIN_USUARIO", "tiago")
    monkeypatch.setenv("STOCK_ADMIN_CLAVE", "clave-del-servidor")
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "t.db")})
    c = app.test_client()
    r = c.post("/ingresar", data={"usuario": "TIAGO", "clave": "clave-del-servidor"},
               base_url="https://stock.ejemplo.com")
    assert r.status_code == 302
    assert "Secure" in r.headers["Set-Cookie"]


def test_hay_que_entrar_para_ver_todo(app, client):
    otro = app.test_client()
    for ruta in ("/", "/movimientos", "/terminal", "/usuarios", "/limpiar"):
        r = otro.get(ruta)
        assert r.status_code == 302 and "/ingresar" in r.headers["Location"], ruta
    assert otro.post("/empresas/nueva", data={"nombre": "X"}).status_code == 302
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM empresas").fetchone()[0] == 0
    # la hoja de estilos se ve igual (la usa la pantalla de ingreso)
    assert otro.get("/static/estilo.css").status_code == 200


def test_contrasena_incorrecta_y_traba(app, client):
    otro = app.test_client()
    for _ in range(5):
        assert otro.post("/ingresar", data={"usuario": "prueba", "clave": "mal"}).status_code == 401
    r = otro.post("/ingresar", data={"usuario": "prueba", "clave": "clave-de-prueba"})
    assert r.status_code == 401 and "Demasiados intentos".encode() in r.data


def test_vuelve_a_donde_queria_ir_pero_no_afuera(app, client):
    otro = app.test_client()
    r = otro.get("/movimientos")
    assert "siguiente=/movimientos" in r.headers["Location"]
    r = otro.post("/ingresar", data={"usuario": "prueba", "clave": "clave-de-prueba", "siguiente": "/movimientos"})
    assert r.headers["Location"].endswith("/movimientos")
    otro = app.test_client()
    r = otro.post("/ingresar", data={"usuario": "prueba", "clave": "clave-de-prueba",
                                     "siguiente": "//sitio-malo.com"})
    assert "sitio-malo" not in r.headers["Location"]


def test_admin_crea_usuario_comun_que_no_limpia_ni_crea(app, client):
    r = client.post("/usuarios/nuevo", data={"nombre": "Juan", "usuario": "juan", "clave": "clave-juan-1",
                                             "clave2": "clave-juan-1"})
    assert r.status_code == 302
    juan = app.test_client()
    assert juan.post("/ingresar", data={"usuario": "juan", "clave": "clave-juan-1"}).status_code == 302
    assert juan.get("/").status_code == 200
    assert b"Limpiar datos" not in juan.get("/").data
    assert juan.get("/limpiar").status_code == 302
    assert juan.get("/usuarios").status_code == 302
    assert juan.post("/copia-de-seguridad/descargar").status_code == 302
    # anota quién carga cada remito y quién lo corrige
    juan.post("/empresas/nueva", data={"nombre": "Copsa"})
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM empresas").fetchone()[0] == 1


def test_dar_de_baja_y_cambiar_contrasena_cierra_la_sesion(app, client):
    client.post("/usuarios/nuevo", data={"nombre": "Juan", "usuario": "juan", "clave": "clave-juan-1",
                                         "clave2": "clave-juan-1"})
    juan = entrar(app, "juan", "clave-juan-1")
    with app.app_context():
        uid = get_db().execute("SELECT id FROM usuarios WHERE usuario = 'juan'").fetchone()[0]
    client.post(f"/usuarios/{uid}", data={"nombre": "Juan", "activo": "1", "clave": "otra-clave-9",
                                          "clave2": "otra-clave-9"})
    assert juan.get("/").status_code == 302  # la contraseña vieja ya no vale
    juan = entrar(app, "juan", "otra-clave-9")
    client.post(f"/usuarios/{uid}", data={"nombre": "Juan"})  # sin "activo": dado de baja
    assert juan.get("/").status_code == 302
    assert app.test_client().post("/ingresar", data={"usuario": "juan", "clave": "otra-clave-9"}).status_code == 401


def test_queda_al_menos_un_admin(app, client):
    with app.app_context():
        uid = get_db().execute("SELECT id FROM usuarios WHERE usuario = 'prueba'").fetchone()[0]
    r = client.post(f"/usuarios/{uid}", data={"nombre": "Prueba", "activo": "1"})
    assert "al menos un administrador".encode() in r.data


def test_mi_clave(app, client):
    r = client.post("/mi-clave", data={"actual": "mal", "clave": "nueva-clave-1", "clave2": "nueva-clave-1"})
    assert "actual no es esa".encode() in r.data
    r = client.post("/mi-clave", data={"actual": "clave-de-prueba", "clave": "nueva-clave-1",
                                       "clave2": "nueva-clave-1"})
    assert r.status_code == 302
    assert client.get("/").status_code == 200  # la propia sesión sigue
    entrar(app, "prueba", "nueva-clave-1")


def test_quien_cargo_el_remito_y_quien_lo_cambio(app, client):
    from test_stock import crear_empresa, crear_producto, movimiento

    crear_empresa(client, "Copsa")
    crear_producto(client)
    movimiento(client, "ingreso", [(1, "10", "L1", "2027-01-01")], remito="R-1")
    with app.app_context():
        m = get_db().execute("SELECT id, creado_por FROM movimientos WHERE remito = 'R-1'").fetchone()
    assert m["creado_por"] == "Prueba"
    client.post(f"/movimientos/{m['id']}/borrar", data={"confirmar": "1"})
    with app.app_context():
        filas = get_db().execute("SELECT usuario FROM cambios").fetchall()
    assert filas and all(f["usuario"] == "Prueba" for f in filas)


def test_copia_de_seguridad_completa(app, client, tmp_path):
    import os
    os.makedirs(app.config["FOTOS"], exist_ok=True)
    with open(os.path.join(app.config["FOTOS"], "f1.jpg"), "wb") as f:
        f.write(b"foto")
    r = client.post("/copia-de-seguridad/descargar")
    assert r.status_code == 200 and r.mimetype == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert set(z.namelist()) == {"datos/stock.db", "datos/fotos/f1.jpg"}
    r.close()


def test_se_ve_quien_cargo_y_quien_cambio(app, client):
    from test_stock import crear_empresa, crear_producto, movimiento

    crear_empresa(client, "Copsa")
    crear_producto(client)
    movimiento(client, "ingreso", [(1, "10", "L1", "2027-01-01")], remito="R-9")
    with app.app_context():
        mid = get_db().execute("SELECT id FROM movimientos WHERE remito = 'R-9'").fetchone()[0]
    assert "por Prueba".encode() in client.get(f"/movimientos/{mid}").data
    client.post(f"/movimientos/{mid}/borrar", data={"confirmar": "1"})
    assert "por Prueba".encode() in client.get("/movimientos/cambios").data


def test_subir_copia_reemplaza_los_datos(app, client, tmp_path):
    import os
    from test_stock import crear_empresa
    crear_empresa(client, "Copsa")
    os.makedirs(app.config["FOTOS"], exist_ok=True)
    with open(os.path.join(app.config["FOTOS"], "f1.jpg"), "wb") as f:
        f.write(b"foto")
    copia = client.post("/copia-de-seguridad/descargar").data
    crear_empresa(client, "Varkem")
    os.remove(os.path.join(app.config["FOTOS"], "f1.jpg"))
    # sin confirmar no hace nada
    client.post("/copia-de-seguridad/subir", data={"copia": (io.BytesIO(copia), "c.zip")},
                content_type="multipart/form-data")
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM empresas").fetchone()[0] == 2
    # un archivo que no es una copia no rompe nada
    r = client.post("/copia-de-seguridad/subir", data={"copia": (io.BytesIO(b"nada"), "c.zip"), "entiendo": "1"},
                    content_type="multipart/form-data", follow_redirects=True)
    assert "No se pudo usar esa copia".encode() in r.data
    r = client.post("/copia-de-seguridad/subir", data={"copia": (io.BytesIO(copia), "c.zip"), "entiendo": "1"},
                    content_type="multipart/form-data")
    assert "/ingresar" in r.headers["Location"]
    with app.app_context():
        nombres = [f[0] for f in get_db().execute("SELECT nombre FROM empresas")]
    assert nombres == ["Copsa"]
    assert os.path.exists(os.path.join(app.config["FOTOS"], "f1.jpg"))
    assert any(n.startswith("antes-de-subir-copia_")
               for n in os.listdir(os.path.join(os.path.dirname(app.config["DATABASE"]), "respaldos")))
    entrar(app)  # el usuario de la copia sigue sirviendo


def test_forzar_la_clave_del_admin_desde_variables(tmp_path, monkeypatch):
    """Si el administrador no puede entrar en internet: STOCK_ADMIN_FORZAR=1 le vuelve a poner la contraseña."""
    ruta = str(tmp_path / "t.db")
    monkeypatch.setenv("STOCK_EN_INTERNET", "1")
    monkeypatch.setenv("STOCK_ADMIN_USUARIO", "tiago")
    monkeypatch.setenv("STOCK_ADMIN_CLAVE", "clave-vieja-123")
    create_app({"TESTING": True, "DATABASE": ruta})
    # sin forzar, cambiar la variable no toca al usuario que ya existe
    monkeypatch.setenv("STOCK_ADMIN_CLAVE", "clave-nueva-456")
    app = create_app({"TESTING": True, "DATABASE": ruta})
    datos = {"usuario": "Tiago", "clave": "clave-nueva-456"}
    assert app.test_client().post("/ingresar", data=datos, base_url="https://s.ejemplo.com").status_code == 401
    monkeypatch.setenv("STOCK_ADMIN_FORZAR", "1")
    app = create_app({"TESTING": True, "DATABASE": ruta})
    assert app.test_client().post("/ingresar", data=datos, base_url="https://s.ejemplo.com").status_code == 302
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM usuarios").fetchone()[0] == 1


def test_espacios_de_mas_en_la_clave_no_cuentan(app):
    entrar(app, usuario="juan", clave="clave-de-juan", admin=False)
    c = app.test_client()
    assert c.post("/ingresar", data={"usuario": " Juan ", "clave": "clave-de-juan "}).status_code == 302
    r = app.test_client().post("/ingresar", data={"usuario": "juan", "clave": "otra-clave"})
    assert r.status_code == 401 and "mayúsculas".encode() in r.data


def test_cambiar_clave_desde_la_pc(app, monkeypatch, capsys):
    import cambiar_clave
    entrar(app, usuario="tiago", clave="me-la-olvide", admin=True)
    with app.app_context():
        get_db().execute("UPDATE usuarios SET activo = 0").connection.commit()
    claves = iter(["clave-nueva-1", "clave-nueva-1"])
    monkeypatch.setattr(cambiar_clave, "create_app", lambda: app)
    monkeypatch.setattr("builtins.input", lambda _: "TIAGO")
    monkeypatch.setattr(cambiar_clave.getpass, "getpass", lambda _: next(claves))
    assert cambiar_clave.main() == 0
    assert "ya entra" in capsys.readouterr().out
    assert app.test_client().post("/ingresar", data={"usuario": "tiago", "clave": "clave-nueva-1"}).status_code == 302
