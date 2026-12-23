"""Proceso de audio en bloques de 10 ms, mono float32 a 48 kHz. Sin dependencias fuera de numpy."""
from __future__ import annotations

import collections

import numpy as np

FS = 48000
BLOQUE = 480        # 10 ms


def db(x: float) -> float:
    return 10 ** (x / 20)


def rms_db(x: np.ndarray) -> float:
    return float(10 * np.log10(np.mean(np.square(x, dtype=np.float64)) + 1e-12))


class Rampa:
    """Ganancia que persigue un objetivo sin saltos (ataque y relevo en ms)."""

    def __init__(self, ataque: float, relevo: float, inicial: float = 1.0):
        self.a = 1 - np.exp(-10 / ataque)
        self.r = 1 - np.exp(-10 / relevo)
        self.g = inicial

    def aplicar(self, x: np.ndarray, objetivo: float) -> np.ndarray:
        antes = self.g
        self.g += (objetivo - self.g) * (self.a if objetivo < self.g else self.r)
        return x * np.linspace(antes, self.g, len(x), dtype=np.float32)


class Compresor:
    def __init__(self, umbral=-20.0, razon=3.0, realce=5.0):
        self.umbral, self.razon, self.realce = umbral, razon, realce
        self.rampa = Rampa(8, 120)

    def procesar(self, x: np.ndarray) -> np.ndarray:
        exceso = max(0.0, rms_db(x) - self.umbral)
        return self.rampa.aplicar(x, db(-exceso * (1 - 1 / self.razon))) * db(self.realce)


class Limitador:
    """Techo absoluto con un bloque de anticipación (10 ms): la salida nunca pasa de `techo`."""

    def __init__(self, techo=-1.5):
        self.techo = db(techo)
        self.previo = np.zeros(BLOQUE, dtype=np.float32)
        self.g = 1.0

    def procesar(self, x: np.ndarray) -> np.ndarray:
        def tope(b):
            pico = float(np.max(np.abs(b)))
            return self.techo / pico if pico > self.techo else 1.0
        objetivo = min(tope(self.previo), tope(x), self.g + 0.02)
        sale = self.previo * np.linspace(self.g, objetivo, len(self.previo), dtype=np.float32)
        self.previo, self.g = x.copy(), objetivo
        return np.clip(sale, -self.techo, self.techo)


class Eco:
    """Cancelador de eco (filtro adaptativo FDAF por particiones).

    Quita del micrófono del invitado la voz de la IA que se cuele por sus audífonos o por un monitor.
    `referencia` es exactamente lo que se mandó a sonar.
    """

    def __init__(self, particiones=16, mu=0.5):     # 16 x 10 ms = 160 ms de cola
        self.n = BLOQUE
        self.P = particiones
        self.W = np.zeros((self.P, self.n + 1), dtype=np.complex128)
        self.X = np.zeros((self.P, self.n + 1), dtype=np.complex128)
        self.ref_previa = np.zeros(self.n)
        self.pot = np.full(self.n + 1, 1e-3)
        self.mu = mu
        self._turno = 0

    def procesar(self, mic: np.ndarray, referencia: np.ndarray) -> np.ndarray:
        n = self.n
        self.X = np.roll(self.X, 1, axis=0)
        self.X[0] = np.fft.rfft(np.concatenate([self.ref_previa, referencia]))
        self.ref_previa = referencia.astype(np.float64)
        eco = np.fft.irfft(np.sum(self.W * self.X, axis=0))[n:]
        error = mic - eco
        e_mic, e_err = float(np.sum(mic ** 2)), float(np.sum(error ** 2))
        if e_err > 4 * e_mic + 1e-9:        # divergió: empezar de nuevo antes que ensuciar la voz
            self.W[:] = 0
            return mic
        energia = np.sum(np.abs(self.X) ** 2, axis=0)
        self.pot = 0.8 * self.pot + 0.2 * energia
        if float(np.mean(referencia ** 2)) > 1e-7:
            E = np.fft.rfft(np.concatenate([np.zeros(n), error]))
            # Con el humano hablando encima (doble voz) se aprende poco, para no desajustar el filtro.
            paso = self.mu * (0.1 if e_mic > 1e-9 and e_err > 0.5 * e_mic and np.any(self.W) else 1.0)
            G = np.conj(self.X) * E / (self.pot + 1e-3) * paso
            self.W += G
            p = self._turno % self.P        # restricción de gradiente, una partición por bloque
            w = np.fft.irfft(self.W[p])
            w[n:] = 0
            self.W[p] = np.fft.rfft(w)
            self._turno += 1
        return error.astype(np.float32)


class DetectorVoz:
    """VAD: energía sobre un piso de ruido adaptable + WebRTC si está instalado.

    El estadio hace bulla constante: el piso sube con ella y solo cuenta lo que sobresale.
    """

    def __init__(self, margen=9.0, ataque=6, cola=45):
        self.margen, self.ataque, self.cola = margen, ataque, cola   # bloques de 10 ms
        self.piso = -55.0
        self.nivel = -90.0
        self._si = self._no = 0
        self._niveles: collections.deque[float] = collections.deque(maxlen=300)     # 3 s
        self._n = 0
        self.hablando = False
        try:
            import webrtcvad
            self._vad = webrtcvad.Vad(2)
        except ImportError:
            self._vad = None

    def procesar(self, x: np.ndarray) -> bool:
        self.nivel = rms_db(x)
        # Piso = percentil 15 de los últimos 3 s. La voz tiene huecos entre sílabas; la bulla sostenida no,
        # así que una ovación larga termina siendo "piso" y no deja muda a la IA.
        self._niveles.append(self.nivel)
        self._n += 1
        if self._n % 10 == 0:
            self.piso = min(max(float(np.percentile(self._niveles, 15)), -70.0), -15.0)
        voz = self.nivel > max(self.piso + self.margen, -50.0)
        if voz and self._vad:
            pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()
            voz = self._vad.is_speech(pcm, FS)
        self._si, self._no = (self._si + 1, 0) if voz else (0, self._no + 1)
        if self._si >= self.ataque:
            self.hablando = True
        elif self._no >= self.cola:
            self.hablando = False
        return self.hablando
