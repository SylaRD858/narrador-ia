"""Voz de la IA. Proveedores intercambiables:

  edge  : voces neuronales dominicanas (es-DO), gratis, requiere internet. Servicio no oficial de Microsoft.
  piper : voz local sin internet (respaldo)
  tono  : un pitido por sílaba; solo para pruebas de audio sin voz
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import logging
from pathlib import Path

import numpy as np

from .. import config
from .dsp import FS

log = logging.getLogger("tts")
EMOCION = {"normal": ("+6%", "+0Hz"), "euforia": ("+18%", "+12Hz"), "calma": ("-2%", "-4Hz")}


def _a_48k(x: np.ndarray, fs: int) -> np.ndarray:
    if x.ndim > 1:
        x = x.mean(axis=1)
    if fs != FS:
        import soxr
        x = soxr.resample(x, fs, FS)
    x = x.astype(np.float32)
    pico = float(np.max(np.abs(x))) if len(x) else 0
    return x * (0.7 / pico) if pico > 0.01 else x


class Voz:
    def __init__(self, carpeta: Path):
        self.cache = carpeta / "voz"
        self.cache.mkdir(parents=True, exist_ok=True)

    async def sintetizar(self, texto: str, emocion: str = "normal") -> np.ndarray:
        orden = [config.TTS_PROVEEDOR] + (["piper"] if config.TTS_PROVEEDOR != "piper" and config.PIPER_MODELO else [])
        ultimo: Exception | None = None
        for p in orden:
            clave = hashlib.sha1(f"{p}|{config.TTS_VOZ}|{config.PIPER_MODELO}|{emocion}|{texto}".encode()).hexdigest()
            archivo = self.cache / f"{clave}.npy"
            if archivo.exists():                    # frases repetidas salen sin espera
                return np.load(archivo).astype(np.float32) / 32767
            try:
                audio = await getattr(self, "_" + p)(texto, emocion)
            except Exception as e:
                ultimo = e
                log.warning("Voz «%s» falló: %s", p, e)
                continue
            if len(texto) < 90:
                np.save(archivo, (np.clip(audio, -1, 1) * 32767).astype(np.int16))
            return audio
        raise RuntimeError(str(ultimo) or "sin proveedor de voz")

    async def _edge(self, texto, emocion):
        import edge_tts
        import soundfile
        ritmo, tono = EMOCION[emocion]
        datos = b""

        async def bajar():
            nonlocal datos
            async for parte in edge_tts.Communicate(texto, config.TTS_VOZ, rate=ritmo, pitch=tono).stream():
                if parte["type"] == "audio":
                    datos += parte["data"]
        await asyncio.wait_for(bajar(), 10)
        x, fs = await asyncio.to_thread(soundfile.read, io.BytesIO(datos), dtype="float32")
        return await asyncio.to_thread(_a_48k, x, fs)

    async def _piper(self, texto, emocion):
        return await asyncio.to_thread(self._piper_sync, texto)

    def _piper_sync(self, texto):
        from piper import PiperVoice
        if not hasattr(self, "_modelo_piper"):
            self._modelo_piper = PiperVoice.load(config.PIPER_MODELO)
        trozos = list(self._modelo_piper.synthesize(texto))
        return _a_48k(np.concatenate([t.audio_float_array for t in trozos]), trozos[0].sample_rate)

    async def _tono(self, texto, emocion):
        from .motor import tono
        return np.concatenate([tono(0.12, 220 + 20 * (len(p) % 8)) for p in texto.split()[:40]])


async def voces_disponibles() -> list[dict]:
    import edge_tts
    todas = await asyncio.wait_for(edge_tts.list_voices(), 10)
    return [{"id": v["ShortName"], "genero": v["Gender"], "region": v["Locale"]} for v in todas if v["Locale"].startswith("es-")]
