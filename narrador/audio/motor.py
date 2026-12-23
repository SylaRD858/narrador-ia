"""Motor de audio con cuatro buses que solo se tocan donde está escrito aquí.

  BUS 1 AIRE      -> fuente de navegador en OBS : voz IA + (micrófono director SOLO con PTT "aire")
  BUS 2 INTERCOM  -> audífonos director       : respuestas privadas + escucha del aire
  BUS 3 DIRECTOR  <- micrófono PTT            : órdenes privadas
  BUS 4 HUMANO    <- co-narrador / ambiente   : VAD, ducking y transcripción (OBS lo toma de su propia fuente)
  RETORNO         -> audífonos del invitado   : mix-minus = todo menos su propia voz

`mezclar_*` son funciones de bloque sin dispositivos, para poder probar el aislamiento en automático.
"""
from __future__ import annotations

import collections
import logging
import threading
import time

import numpy as np

from .dsp import BLOQUE, FS, Compresor, DetectorVoz, Eco, Limitador, Rampa, db

log = logging.getLogger("audio")
AIRE, INTERCOM, RETORNO = "aire", "intercom", "retorno"
AJUSTES = {"ganancia_ia": 0.0, "ganancia_intercom": 0.0, "escucha_aire": -14.0, "ducking": -14.0,
           "margen_voz": 9.0, "eco": True, "picos_ambiente": 14.0}
DIRECTO = "obs:directo"         # la voz entra a OBS por una fuente de navegador: sin cable ni controladores
SILENCIO = np.zeros(BLOQUE, dtype=np.float32)


class Reproductor:
    """Cola de audio de un bus."""

    def __init__(self):
        self._trozos: collections.deque[np.ndarray] = collections.deque()
        self._candado = threading.Lock()
        self._baja = 0          # bloques restantes de desvanecido

    def poner(self, audio: np.ndarray) -> None:
        with self._candado:
            self._baja = 0
            self._trozos.append(np.asarray(audio, dtype=np.float32))

    def detener(self) -> None:
        with self._candado:
            if self._trozos and not self._baja:
                self._baja = 8  # 80 ms, para que no suene cortado con cuchillo

    def restante(self) -> float:
        with self._candado:
            return sum(len(t) for t in self._trozos) / FS

    def tomar(self) -> np.ndarray:
        with self._candado:
            if not self._trozos:
                self._baja = 0
                return SILENCIO.copy()
            salida, lleno = np.zeros(BLOQUE, dtype=np.float32), 0
            while lleno < BLOQUE and self._trozos:
                t = self._trozos[0]
                n = min(BLOQUE - lleno, len(t))
                salida[lleno:lleno + n] = t[:n]
                lleno += n
                if n == len(t):
                    self._trozos.popleft()
                else:
                    self._trozos[0] = t[n:]
            if self._baja:
                salida *= np.linspace(self._baja / 8, (self._baja - 1) / 8, BLOQUE, dtype=np.float32)
                self._baja -= 1
                if not self._baja:
                    self._trozos.clear()
            return salida


class Anillo:
    """Pasa bloques entre hilos de dispositivos distintos. Si se atrasa, bota lo viejo (nunca acumula retardo)."""

    def __init__(self, maximo=6):
        self._cola: collections.deque[np.ndarray] = collections.deque(maxlen=maximo)

    def poner(self, x):
        self._cola.append(x)

    def tomar(self):
        try:
            return self._cola.popleft()
        except IndexError:
            return SILENCIO

    def vaciar(self):
        self._cola.clear()


class FlujoDirecto:
    """Hace de "dispositivo" para AIRE: marca el ritmo de 10 ms y reparte el audio a quien esté conectado (OBS)."""
    nombre_bus = DIRECTO

    def __init__(self, funcion):
        self.oyentes: set = set()
        self._fin = threading.Event()
        self._hilo = threading.Thread(target=self._marcar, args=(funcion,), daemon=True)
        self._hilo.start()

    def _marcar(self, funcion):
        proximo, par = time.perf_counter(), []
        while not self._fin.is_set():
            ahora = time.perf_counter()
            if ahora - proximo > 0.25:          # la PC se pegó: no recuperar de golpe
                proximo = ahora
            while proximo <= ahora:
                proximo += BLOQUE / FS
                try:
                    par.append(funcion())
                except Exception:               # el audio no puede morir en plena transmisión
                    log.exception("Error en la mezcla")
                    par.append(SILENCIO)
                if len(par) == 2:
                    if self.oyentes:
                        datos = (np.clip(np.concatenate(par), -1, 1) * 32767).astype("<i2").tobytes()
                        for enviar in list(self.oyentes):
                            enviar(datos)
                    par = []
            self._fin.wait(0.004)

    def close(self):
        self._fin.set()
        self._hilo.join(1)


class EntradaHumana:
    def __init__(self):
        self.vad = DetectorVoz()
        self.eco = Eco()
        self.hablando = False
        self.ultimo = 0.0               # último instante con voz (monotonic)
        self.pico_ambiente = 0.0        # instante del último estallido del público
        self._frase: list[np.ndarray] = []
        self._previo: collections.deque[np.ndarray] = collections.deque(maxlen=25)
        self._largo_plazo = -50.0


class MotorAudio:
    def __init__(self, emitir=None):
        self.emitir = emitir or (lambda *_: None)
        self.reproductores = {AIRE: Reproductor(), INTERCOM: Reproductor()}
        self.niveles = {k: -90.0 for k in ("aire", "intercom", "director", "humano", "retorno")}
        self.activo = False
        self.errores: list[str] = []
        self.ptt: str | None = None         # None | "director" | "aire"
        self.al_terminar_ptt = None         # callback(audio) tras soltar el PTT privado
        self.al_terminar_frase = None       # callback(audio) cuando el humano termina una frase
        self._flujos: list = []
        self.perfil: dict = {}
        self.configurar({})

    def configurar(self, ajustes: dict) -> None:
        self.aj = {**AJUSTES, **{k: v for k, v in ajustes.items() if k in AJUSTES}}
        self.comp, self.lim = Compresor(), Limitador()
        self.lim_int, self.lim_ret = Limitador(-3), Limitador(-3)
        self.duck = Rampa(40, 350)
        self.humano = EntradaHumana()
        self.humano.vad.margen = float(self.aj["margen_voz"])
        self._dir_a_aire, self._dir_a_retorno = Anillo(), Anillo()
        self._aire_a_escucha, self._ref_eco, self._aire_a_retorno = Anillo(), Anillo(12), Anillo()
        self._grabacion: list[np.ndarray] = []

    # ── uso desde el narrador ──
    def reproducir(self, bus: str, audio: np.ndarray) -> None:
        self.reproductores[bus].poner(audio)

    def restante(self, bus: str) -> float:
        return self.reproductores[bus].restante()

    def detener(self, bus: str) -> None:
        self.reproductores[bus].detener()

    def ptt_abrir(self, destino: str) -> None:
        if destino not in ("director", "aire"):
            raise ValueError("Destino de PTT desconocido")
        self._grabacion = []
        self._dir_a_aire.vaciar()
        self.ptt = destino

    def ptt_cerrar(self) -> None:
        destino, self.ptt = self.ptt, None
        audio, self._grabacion = self._grabacion, []
        if destino == "director" and len(audio) > 25 and self.al_terminar_ptt:
            self.al_terminar_ptt(np.concatenate(audio))

    # ── mezclas (un bloque) ──
    def mezclar_aire(self) -> np.ndarray:
        ia = self.reproductores[AIRE].tomar() * db(self.aj["ganancia_ia"])
        ia = self.duck.aplicar(ia, db(self.aj["ducking"]) if self.humano.hablando else 1.0)
        mezcla = ia
        if self.ptt == "aire":                      # única puerta del micrófono del director hacia el aire
            mezcla = mezcla + self._dir_a_aire.tomar()
        salida = self.lim.procesar(self.comp.procesar(mezcla))
        self._ref_eco.poner(salida)
        self._aire_a_escucha.poner(salida)
        self._aire_a_retorno.poner(salida)
        self.niveles["aire"] = _nivel(salida)
        return salida

    def mezclar_intercom(self) -> np.ndarray:
        privado = self.reproductores[INTERCOM].tomar() * db(self.aj["ganancia_intercom"])
        escucha = self._aire_a_escucha.tomar() * db(self.aj["escucha_aire"])
        self.niveles["intercom"] = _nivel(privado)
        return self.lim_int.procesar(privado + escucha)

    def mezclar_retorno(self) -> np.ndarray:
        """Mix-minus del invitado: el aire (IA y director al aire). Su propio micrófono jamás entra aquí."""
        salida = self.lim_ret.procesar(self._aire_a_retorno.tomar())
        self.niveles["retorno"] = _nivel(salida)
        return salida

    def recibir_director(self, x: np.ndarray) -> None:
        self.niveles["director"] = _nivel(x)
        if self.ptt == "aire":
            self._dir_a_aire.poner(x)
        elif self.ptt == "director" and len(self._grabacion) < 3000:    # máx. 30 s
            self._grabacion.append(x)

    def recibir_humano(self, x: np.ndarray) -> None:
        h = self.humano
        ref = self._ref_eco.tomar()
        limpio = h.eco.procesar(x, ref) if self.aj["eco"] else x
        antes = h.hablando
        h.hablando = h.vad.procesar(limpio)
        nivel = h.vad.nivel
        self.niveles["humano"] = nivel
        ahora = time.monotonic()
        # Estallido del público: muy por encima del promedio de los últimos segundos.
        if nivel > h._largo_plazo + self.aj["picos_ambiente"] and nivel > -35:
            h.pico_ambiente = ahora
        h._largo_plazo += (nivel - h._largo_plazo) * 0.002
        if h.hablando:
            if not antes:
                h._frase = list(h._previo)          # no comerse la primera sílaba
            h.ultimo = ahora
            if len(h._frase) < 2000:                # máx. 20 s
                h._frase.append(limpio)
        elif antes:
            frase, h._frase = h._frase, []
            if len(frase) > 60 and self.al_terminar_frase:
                self.al_terminar_frase(np.concatenate(frase))
        h._previo.append(limpio)

    # ── dispositivos ──
    def arrancar(self, perfil: dict) -> list[str]:
        """Abre los flujos del perfil. Devuelve los problemas encontrados."""
        from . import dispositivos as D
        self.parar()
        self.perfil, self.errores = perfil, D.validar_perfil(perfil)
        if any(e.startswith("GRAVE") for e in self.errores):
            return self.errores             # p. ej. intercom y aire en el mismo dispositivo: no se abre nada
        self.configurar(perfil.get("ajustes") or {})
        plan = [("aire_salida", "salida", self.mezclar_aire), ("intercom_salida", "salida", self.mezclar_intercom),
                ("retorno_invitado_salida", "salida", self.mezclar_retorno),
                ("director_entrada", "entrada", self.recibir_director), ("humano_entrada", "entrada", self.recibir_humano)]
        for clave, sentido, funcion in plan:
            if not perfil.get(clave):
                continue
            try:
                self._flujos.append(FlujoDirecto(funcion) if perfil[clave] == DIRECTO else D.abrir(perfil[clave], sentido, funcion))
            except Exception as e:
                self.errores.append(f"{clave}: {e}")
                log.error("No se pudo abrir %s: %s", clave, e)
        self.activo = any(f.nombre_bus == perfil.get("aire_salida") for f in self._flujos) if self._flujos else False
        if not self.activo and not any("aire_salida" in e for e in self.errores):
            self.errores.append("Falta elegir la salida de AIRE")
        return self.errores

    def parar(self) -> None:
        self.activo = False
        for f in self._flujos:
            try:
                f.close()
            except Exception:
                pass
        self._flujos = []

    @property
    def directo(self) -> FlujoDirecto | None:
        return next((f for f in self._flujos if isinstance(f, FlujoDirecto)), None)

    def suena(self, bus: str) -> bool:
        """¿Ese bus tiene por dónde salir? Sin audífonos configurados, el intercom solo se lee en pantalla."""
        return self.activo and (bus == AIRE or any(f.nombre_bus == self.perfil.get("intercom_salida") for f in self._flujos))

    def ver(self) -> dict:
        d = self.directo
        return {"directo": len(d.oyentes) if d else None, "activo": self.activo, "errores": self.errores, "ptt": self.ptt, "humano": self.humano.hablando,
                "niveles": {k: round(v, 1) for k, v in self.niveles.items()}}


def _nivel(x: np.ndarray) -> float:
    return float(20 * np.log10(np.max(np.abs(x)) + 1e-5))


def tono(segundos=0.8, hz=440.0) -> np.ndarray:
    t = np.arange(int(FS * segundos)) / FS
    x = 0.25 * np.sin(2 * np.pi * hz * t)
    borde = int(FS * 0.02)
    x[:borde] *= np.linspace(0, 1, borde)
    x[-borde:] *= np.linspace(1, 0, borde)
    return x.astype(np.float32)
