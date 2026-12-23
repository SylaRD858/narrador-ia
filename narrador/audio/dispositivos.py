"""Dispositivos de audio: lista, detección de cables virtuales, validación del ruteo y apertura de flujos."""
from __future__ import annotations

import logging
import sys

import numpy as np

from .dsp import BLOQUE, FS

log = logging.getLogger("audio")
CABLES = ("cable input", "cable-a input", "cable-b input", "hi-fi cable input", "voicemeeter", "vaio", "virtual audio cable",
          "line 1 (virtual", "blackhole", "loopback", "narrador_aire", "null output")
SEP = " · "


def _sd():
    try:
        import sounddevice
        return sounddevice
    except (ImportError, OSError) as e:
        raise RuntimeError("El audio no está disponible en este equipo (falta PortAudio)") from e


def es_cable(nombre: str) -> bool:
    n = nombre.lower()
    return any(c in n for c in CABLES)


def listar() -> list[dict]:
    """Un renglón por dispositivo físico. En Windows se usa solo WASAPI para no ver cada aparato cuatro veces."""
    try:
        sd = _sd()
        apis, dispositivos = sd.query_hostapis(), sd.query_devices()
    except Exception as e:
        log.warning("%s", e)
        return []
    salida = []
    for i, d in enumerate(dispositivos):
        api = apis[d["hostapi"]]["name"]
        if sys.platform == "win32" and "WASAPI" not in api:
            continue
        salida.append({"indice": i, "clave": f"{d['name']}{SEP}{api}", "nombre": d["name"], "entradas": d["max_input_channels"],
                       "salidas": d["max_output_channels"], "cable": es_cable(d["name"]), "fs": d["default_samplerate"]})
    return salida


def buscar(clave: str, sentido: str) -> dict:
    campo = "entradas" if sentido == "entrada" else "salidas"
    for d in listar():
        if d["clave"] == clave and d[campo]:
            return d
    raise RuntimeError(f"No está conectado: {clave.split(SEP)[0]}")


def validar_perfil(p: dict) -> list[str]:
    """Los mensajes GRAVE impiden arrancar: protegen el intercom de salir al público."""
    e = []
    aire, inter, ret = p.get("aire_salida"), p.get("intercom_salida"), p.get("retorno_invitado_salida")
    if aire and inter and aire == inter:
        e.append("GRAVE: el intercom privado y el AIRE están en el mismo dispositivo; el público oiría al director")
    if inter and es_cable(inter):
        e.append("GRAVE: el intercom apunta a un cable virtual que OBS podría estar grabando; use sus audífonos")
    if inter and ret and inter == ret:
        e.append("GRAVE: el intercom privado y el retorno del invitado son el mismo dispositivo")
    if aire and ret and aire == ret:
        e.append("GRAVE: el retorno del invitado y el AIRE son el mismo dispositivo")
    if aire and not es_cable(aire):
        e.append("Aviso: la salida de AIRE no parece un cable virtual; OBS no la recibirá aislada")
    if p.get("director_entrada") and p.get("director_entrada") == p.get("humano_entrada"):
        e.append("Aviso: director y co-narrador usan el mismo micrófono; las órdenes privadas activarán el ducking")
    return e


def sugerir() -> dict:
    """Perfil inicial razonable para el asistente."""
    ds = listar()
    cables = [d for d in ds if d["salidas"] and d["cable"]]
    fisicas = [d for d in ds if d["salidas"] and not d["cable"]]
    mics = [d for d in ds if d["entradas"] and not d["cable"] and "cable output" not in d["nombre"].lower()]
    cable = next((d for d in cables if "16ch" not in d["nombre"].lower()), None)
    audif = next((d for d in fisicas if any(x in d["nombre"].lower() for x in ("head", "aud", "auric"))), fisicas[0] if fisicas else None)
    return {"aire_salida": cable and cable["clave"], "intercom_salida": audif and audif["clave"],
            "director_entrada": mics[0]["clave"] if mics else None,
            "humano_entrada": mics[1]["clave"] if len(mics) > 1 else None, "retorno_invitado_salida": None}


def abrir(clave: str, sentido: str, funcion):
    """Abre un flujo de 48 kHz y bloques de 10 ms. `funcion` recibe o devuelve un bloque mono."""
    sd = _sd()
    d = buscar(clave, sentido)
    canales = min(2, d["entradas"] if sentido == "entrada" else d["salidas"])
    extra = sd.WasapiSettings(auto_convert=True) if sys.platform == "win32" else None

    if sentido == "salida":
        def llamada(salida, n, tiempo, estado):
            try:
                salida[:] = funcion()[:, None] if n == BLOQUE else 0
            except Exception:           # el hilo de audio no puede morir en plena transmisión
                salida[:] = 0
                log.exception("Error en la mezcla")
        flujo = sd.OutputStream(device=d["indice"], samplerate=FS, blocksize=BLOQUE, channels=canales, dtype="float32",
                                latency="low", callback=llamada, extra_settings=extra)
    else:
        def llamada(entrada, n, tiempo, estado):
            try:
                if n == BLOQUE:
                    funcion(np.mean(entrada, axis=1, dtype=np.float32))
            except Exception:
                log.exception("Error en la captura")
        flujo = sd.InputStream(device=d["indice"], samplerate=FS, blocksize=BLOQUE, channels=canales, dtype="float32",
                               latency="low", callback=llamada, extra_settings=extra)
    flujo.nombre_bus = clave
    flujo.start()
    return flujo
