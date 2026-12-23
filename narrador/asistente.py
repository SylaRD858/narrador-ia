"""Asistente de primera instalación (consola). Se puede repetir cuando quiera."""
from __future__ import annotations

import asyncio
import json
import secrets
import socket
import sys

from . import config

ENV = config.RAIZ / ".env"


def guardar_env(nuevos: dict[str, str]) -> None:
    lineas = ENV.read_text(encoding="utf-8-sig").splitlines() if ENV.exists() else \
        (config.RAIZ / ".env.example").read_text(encoding="utf-8").splitlines()
    faltan = dict(nuevos)
    for i, l in enumerate(lineas):
        clave = l.split("=", 1)[0].strip()
        if clave in faltan and "=" in l and not l.lstrip().startswith("#"):
            lineas[i] = f"{clave}={faltan.pop(clave)}"
    lineas += [f"{k}={v}" for k, v in faltan.items()]
    ENV.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    try:
        ENV.chmod(0o600)
    except OSError:
        pass
    for k, v in nuevos.items():
        if hasattr(config, {"PIN_CONTROL": "PIN", "LLM_BASE_URL": "LLM_URL", "LLM_API_KEY": "LLM_CLAVE"}.get(k, k)):
            setattr(config, {"PIN_CONTROL": "PIN", "LLM_BASE_URL": "LLM_URL", "LLM_API_KEY": "LLM_CLAVE"}.get(k, k), v)


def _elegir(titulo: str, opciones: list[tuple[str, str]], defecto: int = 0) -> str:
    print(f"\n{titulo}")
    for i, (_, t) in enumerate(opciones, 1):
        print(f"  {i}. {t}" + ("   (recomendado)" if i - 1 == defecto else ""))
    while True:
        r = input(f"Opción [{defecto + 1}]: ").strip()
        if not r:
            return opciones[defecto][0]
        if r.isdigit() and 1 <= int(r) <= len(opciones):
            return opciones[int(r) - 1][0]


def _si(pregunta: str, defecto=True) -> bool:
    r = input(f"{pregunta} [{'S/n' if defecto else 's/N'}]: ").strip().lower()
    return defecto if not r else r.startswith("s")


async def _probar_ia() -> str:
    from .cerebro.llm import LLM
    m = LLM()
    try:
        r = await m.pedir("Responda en español.", "Diga: listo", max_tokens=200, espera=20)
        return "OK" if r else f"no respondió ({m.ultimo_error})"
    finally:
        await m.cliente.aclose()


def asistente() -> None:
    print("\n=== Asistente de Narrador IA ===")
    if not config.PIN:
        guardar_env({"PIN_CONTROL": f"{secrets.randbelow(10**6):06d}"})
    if _si("¿Quiere abrir el panel también desde el teléfono u otra PC de la misma red?", False):
        guardar_env({"HOST": "0.0.0.0"})
    else:
        guardar_env({"HOST": "127.0.0.1"})

    # 1. Cerebro
    cual = _elegir("1) ¿Qué IA redacta los comentarios?", [
        ("gemini", "Google Gemini, nivel gratis (necesita internet y una clave de aistudio.google.com)"),
        ("ollama", "Ollama en esta PC, sin internet (use un modelo que quepa en su tarjeta)"),
        ("nada", "Ninguna por ahora: narra con frases incluidas")])
    if cual == "gemini":
        previa = config.LLM_CLAVE if "googleapis" in config.LLM_URL else ""
        clave = input("Pegue la clave de Gemini (Enter para " + ("conservar la que ya puso" if previa else "dejarla luego") + "): ").strip() or previa
        guardar_env({"LLM_BASE_URL": "" if not clave else "https://generativelanguage.googleapis.com/v1beta/openai", "LLM_API_KEY": clave,
                     "LLM_MODELO": "gemini-3.5-flash-lite", "VISION_MODELO": "gemini-3.5-flash-lite"})
    elif cual == "ollama":
        modelo = input("Nombre del modelo instalado en Ollama [gemma3:4b]: ").strip() or "gemma3:4b"
        guardar_env({"LLM_BASE_URL": "http://127.0.0.1:11434/v1", "LLM_API_KEY": "ollama", "LLM_MODELO": modelo, "VISION_MODELO": modelo})
    else:
        guardar_env({"LLM_BASE_URL": ""})
    if cual != "nada" and config.LLM_URL:
        print("   Probando la IA...", asyncio.run(_probar_ia()))

    # 2. Voz
    voz = _elegir("2) ¿Qué voz usa?", [("es-DO-EmilioNeural", "Emilio, dominicano"), ("es-DO-RamonaNeural", "Ramona, dominicana")])
    guardar_env({"TTS_PROVEEDOR": "edge", "TTS_VOZ": voz})

    # 3. OBS
    print("\n3) OBS: abra Herramientas > Ajustes del servidor WebSocket, actívelo y copie la contraseña.")
    guardar_env({"OBS_CLAVE": input("Contraseña de OBS WebSocket (Enter para dejarla luego): ").strip() or config.OBS_CLAVE})

    # 4. Audio
    _audio()
    print("\nListo. Al abrir el programa, entre con el usuario y la contraseña de su página de ligas.")
    if _si("¿Cargar una liga de ejemplo para ensayar?", False):
        from .demo import cargar
        cargar()


def _audio() -> None:
    from .audio import dispositivos as D
    from .audio.motor import AIRE, INTERCOM, MotorAudio, tono
    from .db import Base
    import time
    print("\n4) Audio")
    ds = D.listar()
    if not ds:
        print("   No encontré dispositivos de audio. Configúrelo luego en el panel, pestaña Audio.")
        return
    if not any(d["cable"] for d in ds if d["salidas"]):
        print("   AVISO: no veo un cable virtual. Instale", "VB-CABLE (vb-audio.com/Cable)" if sys.platform == "win32" else "BlackHole 2ch",
              "y reinicie; luego termine esto en el panel, pestaña Audio.")
    sug = D.sugerir()
    perfil = {}
    for clave, texto, campo in (("aire_salida", "BUS 1 · AIRE hacia OBS (elija el cable virtual)", "salidas"),
                                ("intercom_salida", "BUS 2 · INTERCOM privado (sus audífonos)", "salidas"),
                                ("director_entrada", "BUS 3 · Micrófono del DIRECTOR", "entradas"),
                                ("humano_entrada", "BUS 4 · Micrófono del CO-NARRADOR o ambiente", "entradas")):
        ops = [(d["clave"], d["nombre"]) for d in ds if d[campo]] + [("", "Ninguno")]
        defecto = next((i for i, o in enumerate(ops) if o[0] == (sug[clave] or "")), len(ops) - 1)
        perfil[clave] = _elegir(texto, ops, defecto) or None
    m = MotorAudio()
    for e in m.arrancar(perfil):
        print("   -", e)
    if m.activo:
        for bus, donde in ((AIRE, "el medidor del cable en OBS (NO en sus audífonos a todo volumen)"), (INTERCOM, "sus audífonos y en ningún otro lado")):
            input(f"   Enter para mandar un tono a {bus.upper()}. Debe notarse en {donde}. ")
            m.reproducir(bus, tono(1.2, 440 if bus == AIRE else 880))
            time.sleep(1.5)
    m.parar()
    if not any(e.startswith("GRAVE") for e in m.errores):
        db = Base(config.DATOS / "narrador.db")
        with db.transaccion():
            db.ejecutar("DELETE FROM perfiles_audio WHERE nombre='Principal'")
            db.ejecutar("UPDATE perfiles_audio SET activo=0")
            db.insertar("perfiles_audio", nombre="Principal", activo=1, ajustes_json=json.dumps({}), **perfil)
        print("   Perfil de audio guardado.")


def revisar() -> None:
    """Diagnóstico sin cambiar nada."""
    import importlib.util as iu
    from .audio import dispositivos as D
    ok = lambda b: "OK " if b else "-- "
    print(f"\n{ok(sys.version_info >= (3, 11))}Python {sys.version.split()[0]}")
    ds = D.listar()
    print(f"{ok(ds)}Audio: {len(ds)} dispositivos")
    print(f"{ok(any(d['cable'] and d['salidas'] for d in ds))}Cable virtual hacia OBS")
    print(f"{ok(iu.find_spec('faster_whisper'))}Transcripción (intercom por voz y co-narrador)")
    print(f"{ok(iu.find_spec('rapidocr'))}Lector de marcador (OCR)")
    print(f"{ok(config.LLM_URL)}IA de texto: {config.LLM_MODELO if config.LLM_URL else 'sin configurar, usa frases incluidas'}")
    if config.LLM_URL:
        print("   respuesta:", asyncio.run(_probar_ia()))
    with socket.socket() as s:
        s.settimeout(1)
        print(f"{ok(s.connect_ex(('127.0.0.1', 4455)) == 0)}OBS WebSocket en el puerto 4455")
