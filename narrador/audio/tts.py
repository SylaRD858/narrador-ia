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
import re
import zlib
from pathlib import Path

import numpy as np

from .. import config
from .dsp import FS

log = logging.getLogger("tts")
# Ritmo (%) y tono (Hz) que se suman a los que eligió la persona.
EMOCION = {"normal": (0, 0), "euforia": (4, 14), "calma": (-6, -3)}
MUESTRA = ("¡Muy buenas, mi gente! Dos outs, corredor en segunda, y viene al bate Luis Mateo. "
           "¡Le dio con todo! ¡Se va, se va, se va... y se fue! ¡Jonrón! Esa pelota pidió pasaporte.")
MUESTRA_ANUNCIO = ("Este juego llega a ustedes gracias a nuestros patrocinadores. "
                   "Visítenos hoy mismo y pregunte por la oferta especial de la liga. ¡Los esperamos!")
# Voces conocidas primero. Las multilingües entonan de forma más humana; las dominicanas tienen el acento.
PREFERIDAS = {
    "en-US-AndrewMultilingualNeural": ("Andrew", "hombre, natural y cálida"), "en-US-BrianMultilingualNeural": ("Brian", "hombre, natural y relajada"),
    "en-US-AvaMultilingualNeural": ("Ava", "mujer, natural y expresiva"), "en-US-EmmaMultilingualNeural": ("Emma", "mujer, natural y alegre"),
    "es-DO-EmilioNeural": ("Emilio", "hombre, acento dominicano"), "es-DO-RamonaNeural": ("Ramona", "mujer, acento dominicano"),
}
PAISES = {"AR": "Argentina", "BO": "Bolivia", "CL": "Chile", "CO": "Colombia", "CR": "Costa Rica", "CU": "Cuba", "DO": "Rep. Dominicana", "EC": "Ecuador",
          "ES": "España", "GQ": "Guinea Ec.", "GT": "Guatemala", "HN": "Honduras", "MX": "México", "NI": "Nicaragua", "PA": "Panamá", "PE": "Perú",
          "PR": "Puerto Rico", "PY": "Paraguay", "SV": "El Salvador", "US": "Estados Unidos", "UY": "Uruguay", "VE": "Venezuela"}


def _a_48k(x: np.ndarray, fs: int) -> np.ndarray:
    if x.ndim > 1:
        x = x.mean(axis=1)
    if fs != FS:
        import soxr
        x = soxr.resample(x, fs, FS)
    x = x.astype(np.float32)
    pico = float(np.max(np.abs(x))) if len(x) else 0
    return x * (0.7 / pico) if pico > 0.01 else x


def cabina(x: np.ndarray) -> np.ndarray:
    """Color de micrófono de radio: cuerpo en los graves, menos caja de cartón y algo de brillo. Quita lo seco de la voz sintética."""
    if len(x) < 2400:
        return x
    n = len(x) + FS // 10
    f = np.fft.rfftfreq(n, 1 / FS)
    campana = lambda hz, ancho, db: db * np.exp(-0.5 * (np.log2(np.maximum(f, 1) / hz) / ancho) ** 2)
    curva = campana(140, 0.7, 3.0) + campana(420, 0.6, -2.0) + campana(3600, 0.8, 2.0) + campana(9500, 0.6, 1.5)
    curva -= 30 * np.clip((70 - f) / 30, 0, 1)          # sin retumbo por debajo de 70 Hz
    y = np.fft.irfft(np.fft.rfft(x, n) * 10 ** (curva / 20), n)[:len(x)]
    y = np.tanh(1.15 * y) / np.tanh(1.15)               # calor muy leve
    pico = float(np.max(np.abs(y)))
    return (y * (0.7 / pico) if pico > 0.01 else y).astype(np.float32)


def frases(texto: str, minimo: int = 12) -> list[str]:
    """Trozos con sentido propio, para que cada uno lleve su entonación. Ninguno queda por debajo de `minimo` letras."""
    partes = [p.strip() for p in re.split(r"(?<=[.!?…])\s+(?=[¡¿A-ZÁÉÍÓÚÑ0-9])", texto) if p.strip()]
    salida: list[str] = []
    for p in partes:
        if salida and len(salida[-1]) < minimo:
            salida[-1] += " " + p
        else:
            salida.append(p)
    if len(salida) > 1 and len(salida[-1]) < minimo:
        salida[-2:] = [" ".join(salida[-2:])]
    return salida or [texto]


def idioma(voz: str) -> str:
    """Las voces multilingües se piden en español de México; las demás, en el suyo."""
    return "es-MX" if "Multilingual" in voz or not voz.startswith("es-") else "-".join(voz.split("-")[:2])


def _hablar_espanol() -> bool:
    """edge-tts marca todo como inglés y las voces multilingües leen «se va» como «sava». Aquí se marca el idioma real."""
    from edge_tts import communicate
    original = getattr(communicate, "mkssml", None)
    if original is None:                      # otra versión de la librería: se queda como venga
        return False
    if not getattr(original, "en_espanol", False):
        def mkssml(tc, texto):
            corto = re.sub(r".*[(,]\s*([a-z]{2,3}-[A-Z]{2}),\s*(\w+)\)$", r"\1-\2", tc.voice)    # la librería alarga el nombre de la voz
            return original(tc, texto).replace("xml:lang='en-US'", f"xml:lang='{idioma(corto) if _espanol else 'en-US'}'", 1)
        mkssml.en_espanol = True
        communicate.mkssml = mkssml
    return True


_espanol = True        # pasa a False si el servicio rechazara el pedido marcado en español
REPETIDO = re.compile(r"\b(\w+(?: \w+){0,2}),? +\1\b", re.I)


class Voz:
    def __init__(self, carpeta: Path):
        self.cache = carpeta / "voz"
        self.cache.mkdir(parents=True, exist_ok=True)

    async def sintetizar(self, texto: str, emocion: str = "normal", voz: str = "") -> np.ndarray:
        """`voz`: solo para probar otra sin cambiar la que está en uso."""
        voz = voz or config.TTS_VOZ
        orden = [config.TTS_PROVEEDOR] + (["piper"] if config.TTS_PROVEEDOR != "piper" and config.PIPER_MODELO else [])
        ultimo: Exception | None = None
        for p in orden:
            clave = hashlib.sha1(f"3|{p}|{voz}|{config.VOZ_RITMO}|{config.VOZ_TONO}|{config.PIPER_MODELO}|{emocion}|{texto}".encode()).hexdigest()
            archivo = self.cache / f"{clave}.npy"
            if archivo.exists():                    # frases repetidas salen sin espera
                return np.load(archivo).astype(np.float32) / 32767
            try:
                audio = await getattr(self, "_" + p)(texto, emocion, voz)
            except Exception as e:
                ultimo = e
                log.warning("Voz «%s» falló: %s", p, e)
                continue
            if len(texto) < 90:
                np.save(archivo, (np.clip(audio, -1, 1) * 32767).astype(np.int16))
            return audio
        raise RuntimeError(str(ultimo) or "sin proveedor de voz")

    async def _edge(self, texto, emocion, voz):
        import edge_tts
        import soundfile
        ritmo, tono = EMOCION[emocion]
        # Una voz multilingüe adivina el idioma por el texto: con frases largas no se confunde.
        trozos = frases(texto, 60 if "Multilingual" in voz else 12)

        async def bajar(i: int, frase: str) -> np.ndarray:
            # Pequeña variación fija por frase: nadie dice todo a la misma velocidad y en el mismo tono.
            azar = zlib.crc32(frase.encode())
            grito = 5 if "¡" in frase and emocion != "calma" else 0
            r = max(-40, min(60, config.VOZ_RITMO + ritmo + azar % 7 - 3))
            if REPETIDO.search(frase):         # «se va, se va, se va»: despacio, para que no se peguen las sílabas
                r = min(r, -8)
            t = max(-40, min(60, config.VOZ_TONO + tono + grito + (azar >> 8) % 7 - 3))
            datos = b""
            async for parte in edge_tts.Communicate(frase, voz, rate=f"{r:+d}%", pitch=f"{t:+d}Hz").stream():
                if parte["type"] == "audio":
                    datos += parte["data"]
            x, fs = await asyncio.to_thread(soundfile.read, io.BytesIO(datos), dtype="float32")
            return _recortar(await asyncio.to_thread(_a_48k, x, fs))

        async def todo():
            return await asyncio.wait_for(asyncio.gather(*(bajar(i, f) for i, f in enumerate(trozos))), 12)
        global _espanol
        marcado = _hablar_espanol() and _espanol
        try:
            partes = await todo()
        except edge_tts.exceptions.NoAudioReceived:
            if not marcado:
                raise
            _espanol = False                  # si así tampoco responde, la falla no era del idioma
            try:
                partes = await todo()
            except Exception:
                _espanol = True
                raise
            log.warning("El servicio de voz no aceptó el idioma español; sigo sin marcarlo")
        return await asyncio.to_thread(cabina, _unir(partes, trozos))

    async def _piper(self, texto, emocion, voz):
        return await asyncio.to_thread(self._piper_sync, texto)

    def _piper_sync(self, texto):
        from piper import PiperVoice
        if not hasattr(self, "_modelo_piper"):
            self._modelo_piper = PiperVoice.load(config.PIPER_MODELO)
        trozos = list(self._modelo_piper.synthesize(texto))
        return cabina(_a_48k(np.concatenate([t.audio_float_array for t in trozos]), trozos[0].sample_rate))

    async def _tono(self, texto, emocion, voz):
        from .motor import tono
        return np.concatenate([tono(0.12, 220 + 20 * (len(p) % 8)) for p in texto.split()[:40]])


def _recortar(x: np.ndarray) -> np.ndarray:
    """Quita el silencio que el servicio pone al inicio y al final."""
    fuerte = np.flatnonzero(np.abs(x) > 0.01)
    return x[max(0, fuerte[0] - 480):fuerte[-1] + 1440] if len(fuerte) else x


def _unir(partes: list[np.ndarray], textos: list[str]) -> np.ndarray:
    """Junta las frases con pausas de respiración: corta tras un grito, más larga tras puntos suspensivos."""
    salida = []
    for x, t in zip(partes, textos):
        salida += [x, np.zeros(int(FS * (0.34 if t.endswith(("...", "…")) else 0.13 if t.endswith("!") else 0.22)), dtype=np.float32)]
    return np.concatenate(salida[:-1])


async def voces_disponibles() -> list[dict]:
    import edge_tts
    todas = {v["ShortName"]: v for v in await asyncio.wait_for(edge_tts.list_voices(), 10)}
    salida = [{"id": i, "nombre": n, "detalle": d, "grupo": "Recomendadas"} for i, (n, d) in PREFERIDAS.items() if i in todas]
    for i, v in sorted(todas.items()):
        if i in PREFERIDAS or not (i.startswith("es-") or "Multilingual" in i):
            continue
        genero, pais = "hombre" if v["Gender"] == "Male" else "mujer", v["Locale"].split("-")[-1]
        salida.append({"id": i, "nombre": re.sub(r"(Multilingual)?Neural$", "", i.split("-")[-1]),
                       "detalle": f"{genero}, {'multilingüe' if 'Multilingual' in i else PAISES.get(pais, pais)}", "grupo": "Otras"})
    return salida
