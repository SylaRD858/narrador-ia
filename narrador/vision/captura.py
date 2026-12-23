"""Los "ojos de la IA": de dónde sale la imagen del multiview.

  obs_ws          fotos de la escena por WebSocket. No instala nada ni necesita monitor. ~2 a 8 fps.
  camara_virtual  Cámara virtual de OBS con salida = escena del multiview. No necesita monitor.
  monitor         proyector de escena en un monitor físico o virtual (Virtual Display Driver).
  ventana         proyector de OBS en modo ventana (debe estar a la vista).
  archivo         video grabado, para ensayar.
"""
from __future__ import annotations

import asyncio
import sys
import threading

import cv2
import numpy as np

MODOS = ("obs_ws", "camara_virtual", "monitor", "ventana", "archivo")
ANCHO = 1280


def _achicar(img: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    return img if w <= ANCHO else cv2.resize(img, (ANCHO, round(h * ANCHO / w)), interpolation=cv2.INTER_AREA)


class Fuente:
    async def leer(self) -> np.ndarray | None:
        raise NotImplementedError

    def cerrar(self) -> None:
        pass


class FuenteOBS(Fuente):
    def __init__(self, obs, escena: str):
        self.obs, self.escena = obs, escena

    async def leer(self):
        if not self.obs.conectado:
            raise RuntimeError(self.obs.error or "OBS no está conectado")
        datos = await self.obs.foto(self.escena, ANCHO)
        return cv2.imdecode(np.frombuffer(datos, np.uint8), cv2.IMREAD_COLOR)


class FuenteVideo(Fuente):
    """Cámara (incluida la virtual de OBS) o archivo. Un hilo conserva solo el cuadro más nuevo."""

    def __init__(self, origen: str, es_archivo: bool):
        if es_archivo:
            self.cap = cv2.VideoCapture(origen)
        else:
            self.cap = cv2.VideoCapture(int(origen or 0), cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY)
        if not self.cap.isOpened():
            raise RuntimeError("No se pudo abrir el video" if es_archivo else
                               "No se pudo abrir esa cámara. ¿Está encendida la Cámara virtual de OBS?")
        self.es_archivo = es_archivo
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30
        self.cuadro = None
        self._fin = threading.Event()
        self._hilo = threading.Thread(target=self._leer, daemon=True)
        self._hilo.start()

    def _leer(self):
        while not self._fin.is_set():
            ok, img = self.cap.read()
            if not ok:
                if self.es_archivo:
                    self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                self._fin.wait(0.1)
                continue
            self.cuadro = img
            if self.es_archivo:
                self._fin.wait(1 / self.fps)
        self.cap.release()

    async def leer(self):
        return None if self.cuadro is None else _achicar(self.cuadro)

    def cerrar(self):
        self._fin.set()


class FuentePantalla(Fuente):
    def __init__(self, modo: str, origen: str):
        import mss
        self._mss = mss
        self.modo, self.origen = modo, origen
        self._local = threading.local()     # mss no se puede compartir entre hilos

    def _toma(self):
        if not hasattr(self._local, "sct"):
            self._local.sct = self._mss.mss()
        sct = self._local.sct
        if self.modo == "monitor":
            n = int(self.origen or 2)
            if n >= len(sct.monitors):
                raise RuntimeError(f"No existe el monitor {n}")
            area = sct.monitors[n]
        else:
            area = area_ventana(self.origen)
        return _achicar(np.asarray(sct.grab(area))[:, :, :3])

    async def leer(self):
        return await asyncio.to_thread(self._toma)


def area_ventana(titulo: str) -> dict:
    """Área visible de la ventana cuyo título contenga `titulo` (o la del proyector de OBS)."""
    if sys.platform != "win32":
        raise RuntimeError("El modo ventana es solo para Windows; en macOS use obs_ws o monitor")
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    buscados = [titulo.lower()] if titulo else ["proyector", "projector"]
    halladas = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def ver(hwnd, _):
        if u.IsWindowVisible(hwnd) and not u.IsIconic(hwnd):
            texto = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(hwnd, texto, 256)
            if any(b in texto.value.lower() for b in buscados):
                halladas.append(hwnd)
        return True
    u.EnumWindows(ver, 0)
    if not halladas:
        raise RuntimeError("No veo la ventana del proyector de OBS (no debe estar minimizada)")
    r, p = wintypes.RECT(), wintypes.POINT(0, 0)
    u.GetClientRect(halladas[0], ctypes.byref(r))
    u.ClientToScreen(halladas[0], ctypes.byref(p))
    return {"left": p.x, "top": p.y, "width": max(1, r.right), "height": max(1, r.bottom)}


def monitores() -> list[dict]:
    try:
        import mss
        with mss.mss() as s:
            return [{"n": i, "ancho": m["width"], "alto": m["height"]} for i, m in enumerate(s.monitors) if i]
    except Exception:
        return []


def abrir(modo: str, origen: str, obs) -> Fuente:
    if modo == "obs_ws":
        if not origen:
            raise RuntimeError("Elija la escena del multiview")
        return FuenteOBS(obs, origen)
    if modo in ("camara_virtual", "archivo"):
        return FuenteVideo(origen, modo == "archivo")
    if modo in ("monitor", "ventana"):
        return FuentePantalla(modo, origen)
    raise RuntimeError(f"Modo desconocido: {modo}")


def recortar(img: np.ndarray, z: dict) -> np.ndarray:
    h, w = img.shape[:2]
    x0, y0 = int(z["x"] * w), int(z["y"] * h)
    x1, y1 = max(x0 + 2, round((z["x"] + z["w"]) * w)), max(y0 + 2, round((z["y"] + z["h"]) * h))
    return img[y0:min(y1, h), x0:min(x1, w)]


def a_jpg(img: np.ndarray, calidad: int = 75) -> bytes:
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, calidad])[1].tobytes()
