"""Configuración: variables de .env (instalación) + tabla `ajustes` (lo que se cambia en vivo)."""
from __future__ import annotations

import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _cargar_env(ruta: Path) -> None:
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8-sig").splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#") and "=" in linea:
            clave, valor = linea.split("=", 1)
            os.environ.setdefault(clave.strip(), valor.strip().strip('"'))


_cargar_env(RAIZ / ".env")


def env(clave: str, defecto: str = "") -> str:
    return os.environ.get(clave) or defecto


ROL = env("NARRADOR_ROL", "local")  # local = todo; web = solo página pública (servidor)
HOST = env("HOST", "127.0.0.1")
PUERTO = int(env("PUERTO", "8787"))
PIN = env("PIN_CONTROL")
DATOS = Path(env("DATOS_DIR", str(RAIZ / "datos")))

LLM_URL = env("LLM_BASE_URL").rstrip("/")
LLM_CLAVE = env("LLM_API_KEY")
LLM_MODELO = env("LLM_MODELO", "gemini-3.5-flash-lite")
VISION_MODELO = env("VISION_MODELO", LLM_MODELO)
LLM_MAX_DIA = int(env("LLM_MAX_DIA", "900"))        # tope propio, para no pasarse del nivel gratis
VISION_MAX_DIA = int(env("VISION_MAX_DIA", "300"))

TTS_PROVEEDOR = env("TTS_PROVEEDOR", "edge")         # edge | piper | tono
TTS_VOZ = env("TTS_VOZ", "es-DO-EmilioNeural")
VOZ_ANUNCIOS = env("VOZ_ANUNCIOS", "es-DO-RamonaNeural")     # «igual» = la misma del narrador
VOZ_RITMO = int(env("VOZ_RITMO", "4"))               # % más rápido (+) o más lento (-)
VOZ_TONO = int(env("VOZ_TONO", "0"))                 # Hz más agudo (+) o más grave (-)
PIPER_MODELO = env("PIPER_MODELO")
STT_MODELO = env("STT_MODELO", "small")
STT_EQUIPO = env("STT_EQUIPO", "cpu")                # cpu | cuda

OBS_URL = env("OBS_URL", "ws://127.0.0.1:4455")
OBS_CLAVE = env("OBS_CLAVE")

# Servidor donde viven las ligas. El programa ya lo trae; al entrar con su cuenta, la PC queda conectada.
SERVIDOR = env("SERVIDOR", "https://ligas.150-136-48-77.sslip.io").rstrip("/")
ESPEJO_URL = env("ESPEJO_URL").rstrip("/")           # página pública en internet (opcional)
ESPEJO_CLAVE = env("ESPEJO_CLAVE")

# Ajustes que se cambian desde el panel, con su valor inicial.
AJUSTES = {
    "nombre_ia": "Compadre",
    "nombre_humano": "",
    "silencio_max": 12,          # segundos callado antes de que la IA rellene
    "pausa_humano": 0.9,         # silencio del humano para que la IA pueda tomar turno
    "enfriamiento_remate": 90,   # segundos entre chistes del mismo tipo
    "chistes": True,
    "fps_base": 2,
    "fps_rafaga": 8,
    "sensibilidad": 3.0,         # menor = más sensible al movimiento
    "vision_auto": False,        # True: aplica jugadas detectadas sin confirmar (no recomendado)
    "vision_confianza": 0.85,
    "ocr_activo": False,
    "responder_humano": True,
}
