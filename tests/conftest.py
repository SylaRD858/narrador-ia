import os
import sys
import tempfile
from pathlib import Path

os.environ.update(DATOS_DIR=tempfile.mkdtemp(), PIN_CONTROL="123456", OBS_URL="ws://127.0.0.1:44559", OBS_CLAVE="clave",
                  LLM_BASE_URL="", ESPEJO_URL="", TTS_PROVEEDOR="tono", NARRADOR_ROL="local")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from narrador.db import Base
from narrador.demo import cargar
from narrador.orquestador import Orquestador


@pytest.fixture
def app():
    db = Base(":memory:")
    o = Orquestador(db)
    o.cargar_juego(cargar(db))
    o.lanzador = o.sesion.buscar_jugador("Arias")
    o.sesion.fijar({"lanzador": o.lanzador["jugador_id"]})
    return o
