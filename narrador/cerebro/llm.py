"""Cliente para cualquier API compatible con OpenAI: Gemini (nivel gratis), Ollama (local), Groq, etc.

Si no hay clave, no hay internet o se agotó el tope del día, devuelve None y el narrador usa plantillas.
"""
from __future__ import annotations

import base64
import json
import logging
import re
import time
from datetime import date

import httpx

from .. import config

log = logging.getLogger("llm")


class LLM:
    def __init__(self):
        self.cliente = httpx.AsyncClient(timeout=httpx.Timeout(8, connect=3))
        self._fallos = 0
        self._pausado_hasta = 0.0
        self._dia = date.today()
        self.usos = {"texto": 0, "vision": 0}
        self.ultimo_error = ""

    @property
    def configurado(self) -> bool:
        return bool(config.LLM_URL)

    def disponible(self, clase: str = "texto") -> bool:
        if date.today() != self._dia:
            self._dia, self.usos = date.today(), {"texto": 0, "vision": 0}
        tope = config.VISION_MAX_DIA if clase == "vision" else config.LLM_MAX_DIA
        return self.configurado and time.monotonic() >= self._pausado_hasta and self.usos[clase] < tope

    async def pedir(self, sistema: str, usuario: str, *, imagenes: list[bytes] | None = None,
                    max_tokens: int = 220, temperatura: float = 0.9, espera: float = 6) -> str | None:
        clase = "vision" if imagenes else "texto"
        if not self.disponible(clase):
            return None
        contenido: str | list = usuario
        if imagenes:
            contenido = [{"type": "text", "text": usuario}] + [
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(i).decode()}}
                for i in imagenes]
        cuerpo = {
            "model": config.VISION_MODELO if imagenes else config.LLM_MODELO,
            "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": contenido}],
            "temperature": temperatura, "max_tokens": max_tokens,
        }
        cab = {"Authorization": f"Bearer {config.LLM_CLAVE}"} if config.LLM_CLAVE else {}
        self.usos[clase] += 1
        try:
            r = await self.cliente.post(config.LLM_URL + "/chat/completions", json=cuerpo, headers=cab, timeout=espera)
            r.raise_for_status()
            texto = (r.json()["choices"][0]["message"].get("content") or "").strip()
            self._fallos, self.ultimo_error = 0, ""
            return re.sub(r"<think>.*?</think>", "", texto, flags=re.S).strip() or None
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
            self._fallos += 1
            codigo = getattr(getattr(e, "response", None), "status_code", None)
            self.ultimo_error = f"HTTP {codigo}" if codigo else type(e).__name__
            if codigo == 429 or self._fallos >= 3:      # cortacircuito: no estorbar la transmisión
                self._pausado_hasta = time.monotonic() + 60
            log.warning("LLM sin respuesta (%s)", self.ultimo_error)
            return None

    async def pedir_json(self, sistema: str, usuario: str, **kw) -> dict | None:
        kw.setdefault("temperatura", 0.1)
        texto = await self.pedir(sistema, usuario + "\nResponda SOLO con un objeto JSON.", **kw)
        m = re.search(r"\{.*\}", texto or "", re.S)
        try:
            dato = json.loads(m.group(0)) if m else None
            return dato if isinstance(dato, dict) else None
        except ValueError:
            return None
