"""python -m narrador            arranca el sistema
python -m narrador asistente  configura IA, voz, audio y OBS
python -m narrador demo       carga una liga de ejemplo para ensayar
python -m narrador revisar    diagnóstico rápido
python -m narrador conectar   enlaza esta PC con su página en internet
python -m narrador usuario X  (en el servidor) crea el dueño X o le pone una contraseña nueva"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import config


def _asegurar_pin() -> None:
    if config.PIN:
        return
    import secrets
    config.PIN = f"{secrets.randbelow(10**6):06d}"
    from .asistente import guardar_env
    guardar_env({"PIN_CONTROL": config.PIN})


def abrir_panel(url: str) -> None:
    """En Windows abre el panel como ventana de aplicación; si no, en el navegador."""
    import urllib.request
    for _ in range(60):
        try:
            urllib.request.urlopen(url.replace("/control", "/salud"), timeout=1)
            break
        except OSError:
            time.sleep(0.5)
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
            edge = Path(base or "") / "Microsoft/Edge/Application/msedge.exe"
            if edge.exists():
                subprocess.Popen([str(edge), f"--app={url}"])
                return
    webbrowser.open(url)


def crear_dueno(args: list[str]) -> None:
    import secrets
    from . import cuentas
    from .db import Base
    if not args:
        sys.exit("Diga el usuario: python -m narrador usuario eucar")
    clave = secrets.token_urlsafe(9)
    db = Base(config.DATOS / "narrador.db")
    u = db.uno("SELECT id FROM usuarios WHERE usuario=?", args[0])
    cuentas.guardar(db, {"usuario": args[0], "nombre": args[0].capitalize(), "clave": clave, "rol": "dueno", "activo": True}, u and u["id"])
    print(f"Usuario: {args[0].lower()}\nContraseña: {clave}")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    orden = sys.argv[1] if len(sys.argv) > 1 else "iniciar"
    if orden in ("asistente", "revisar"):
        from . import asistente
        return getattr(asistente, orden)()
    if orden == "demo":
        from .demo import cargar
        return cargar()
    if orden == "conectar":
        from .enlace import conectar
        return conectar()
    if orden == "usuario":
        return crear_dueno(sys.argv[2:])
    if orden != "iniciar":
        sys.exit(__doc__)
    if config.ROL == "local":
        _asegurar_pin()
        url = f"http://127.0.0.1:{config.PUERTO}/control"
        print(f"\n  Panel de control : {url}\n  PIN              : {config.PIN}\n  Página pública   : http://127.0.0.1:{config.PUERTO}/\n")
        if "--sin-ventana" not in sys.argv:
            threading.Thread(target=abrir_panel, args=(url,), daemon=True).start()
    import uvicorn
    uvicorn.run("narrador.servidor:api", host=config.HOST, port=config.PUERTO, log_level="warning")


main()
