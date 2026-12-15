"""Ponerle una contraseña nueva a un usuario desde la PC (por ejemplo, si el administrador no puede entrar).

Uso: doble clic en cambiar_clave.bat (o: python cambiar_clave.py). Pregunta el usuario y la contraseña nueva.
Cambia los datos de ESTA carpeta (datos/stock.db), no los del programa en internet: para ese, ver el README.
"""
import getpass
import os
import sys

CARPETA = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(CARPETA, "vendor"))
sys.path.insert(0, CARPETA)

from stock import create_app  # noqa: E402
from stock.db import get_db  # noqa: E402
from stock.usuarios import LARGO_MINIMO, poner_clave  # noqa: E402


def main():
    app = create_app()
    with app.app_context():
        print(f"\n Datos de: {app.config['DATABASE']}\n")
        filas = get_db().execute("SELECT usuario, nombre, admin, activo FROM usuarios ORDER BY usuario").fetchall()
        if filas:
            print(" Usuarios que hay:")
            for f in filas:
                extra = (" (administrador)" if f["admin"] else "") + ("" if f["activo"] else " (dado de baja)")
                print(f"   - {f['usuario']}  [{f['nombre']}]{extra}")
        else:
            print(" Todavía no hay usuarios: el que escribas se crea como administrador.")
        print()
        usuario = input(" Usuario al que le cambiás la contraseña: ").strip()
        if not usuario or " " in usuario:
            print(" El usuario va sin espacios. No se cambió nada.")
            return 1
        clave = getpass.getpass(f" Contraseña nueva (al menos {LARGO_MINIMO} letras o números; no se ve al escribir): ")
        if len(clave) < LARGO_MINIMO:
            print(f" Tiene que tener al menos {LARGO_MINIMO}. No se cambió nada.")
            return 1
        if getpass.getpass(" Repetila: ") != clave:
            print(" No coinciden. No se cambió nada.")
            return 1
        resultado = poner_clave(usuario, clave)
        if resultado == "creado":
            print(f"\n Listo: se creó el administrador «{usuario}» con esa contraseña.")
        else:
            print(f"\n Listo: «{usuario}» ya entra con la contraseña nueva (y quedó activo y destrabado).")
        print(" Si el programa estaba abierto, cerralo y abrilo de nuevo antes de entrar.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
