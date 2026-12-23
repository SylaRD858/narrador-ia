"""Voz a texto local con faster-whisper. Opcional: sin él, el PTT y el co-narrador funcionan pero sin transcripción."""
from __future__ import annotations

import asyncio
import importlib.util
import logging
import threading

import numpy as np

from .. import config
from .dsp import FS

log = logging.getLogger("stt")


class Oido:
    def __init__(self):
        self.instalado = importlib.util.find_spec("faster_whisper") is not None
        self._modelo = None
        self._candado = threading.Lock()
        self.error = ""

    def _cargar(self):
        with self._candado:
            if self._modelo is None:
                from faster_whisper import WhisperModel
                try:
                    self._modelo = WhisperModel(config.STT_MODELO, device=config.STT_EQUIPO,
                                                compute_type="int8_float16" if config.STT_EQUIPO == "cuda" else "int8")
                except Exception as e:
                    if config.STT_EQUIPO != "cuda":
                        raise
                    log.warning("Sin CUDA (%s): uso el procesador", e)
                    self._modelo = WhisperModel(config.STT_MODELO, device="cpu", compute_type="int8")
            return self._modelo

    async def precalentar(self) -> None:
        if self.instalado:
            try:
                await asyncio.to_thread(self._cargar)
            except Exception as e:
                self.error = str(e)
                log.error("No cargó el modelo de voz a texto: %s", e)

    async def transcribir(self, audio: np.ndarray, vocabulario: list[str]) -> str:
        """`vocabulario`: nombres de la alineación; sesga la transcripción hacia ellos."""
        if not self.instalado:
            raise RuntimeError("La transcripción no está instalada (vuelva a correr el instalador con la opción de voz)")
        return await asyncio.to_thread(self._sync, audio, vocabulario)

    def _sync(self, audio, vocabulario):
        import soxr
        modelo = self._cargar()
        x = soxr.resample(audio, FS, 16000).astype(np.float32)
        pista = "Transmisión deportiva dominicana. " + ", ".join(vocabulario[:40])
        partes, _ = modelo.transcribe(x, language="es", beam_size=1, initial_prompt=pista, vad_filter=True,
                                      condition_on_previous_text=False, without_timestamps=True)
        return " ".join(p.text.strip() for p in partes if p.no_speech_prob < 0.6).strip()
