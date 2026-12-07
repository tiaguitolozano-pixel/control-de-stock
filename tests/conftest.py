import pytest

from stock import create_app


def entrar(app, usuario="prueba", clave="clave-de-prueba", admin=True):
    """Un cliente que ya entró con usuario y contraseña (se crea el usuario si no existe)."""
    from stock.db import get_db
    from stock.usuarios import crear_usuario

    with app.app_context():
        if not get_db().execute("SELECT 1 FROM usuarios WHERE usuario = ?", (usuario,)).fetchone():
            crear_usuario(usuario, usuario.capitalize(), clave, admin=admin)
    cliente = app.test_client()
    r = cliente.post("/ingresar", data={"usuario": usuario, "clave": clave})
    assert r.status_code == 302, r.data
    return cliente


@pytest.fixture
def app(tmp_path):
    return create_app({"TESTING": True, "DATABASE": str(tmp_path / "test.db")})


@pytest.fixture
def client(app):
    return entrar(app)
