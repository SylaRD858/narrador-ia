"""Órdenes del director: con barra (/evento hr Pérez) o habladas por intercom («jonrón de Pérez»)."""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime

from ..sesion import ErrorJuego
from . import reglas
from .verificador import UNIDADES, numeros, plano

AYUDA = {
    "/evento": "<jugada> [jugador o número] — anota y narra (hr, k, bb, h1, h2, h3, out, dp, robo, error…)",
    "/marcador": "3-2 — fija el marcador (visitante-local)",
    "/conteo": "2-1 — bolas y strikes",
    "/outs": "0, 1 o 2",
    "/bateador": "<jugador> — quién está al bate",
    "/lanzador": "<jugador> — quién está lanzando",
    "/corregir": "<texto> — «van dos outs», «no fue hit, fue error», «el bateador es Pérez»",
    "/deshacer": "revierte el último cambio",
    "/di": "<texto> — lo dice al aire tal cual",
    "/luego": "[corte|entrada|pausa|regreso] <texto> — lo deja en cola",
    "/anuncio": "[patrocinador] — lee el siguiente comercial",
    "/saludo": "<a quién>",
    "/chiste": "un comentario jocoso",
    "/nota": "<texto> — apunte para pantalla",
    "/regla": "<consulta> — responde por intercom",
    "/senalar": "<consulta> — cita la regla al aire, con tacto",
    "/turno": "ia | compartido | humano",
    "/pausa": "la IA deja de hablar",
    "/sigue": "la IA vuelve a hablar",
    "/callar": "corta lo que está diciendo",
    "/zona": "<nombre> — la IA analiza esa zona del multiview ahora",
    "/confirmar": "acepta la jugada que propuso el ojo",
    "/descartar": "rechaza la jugada que propuso el ojo",
    "/inicio": "arranca el juego con la bienvenida",
    "/final": "cierra el juego",
}
ALIAS = {"/comercial": "/anuncio", "/correccion": "/corregir", "/reglamento": "/regla", "/señalar": "/senalar",
         "/continuar": "/sigue", "/calla": "/callar", "/undo": "/deshacer", "/si": "/confirmar", "/no": "/descartar"}

_JUGADAS_VOZ = [
    (r"jonr[oó]n|home ?r[uo]n|cuadrangular|se la llev[oó] completa", "hr"), (r"doble matanza|doble ?play", "dp"),
    (r"ponche|ponchado|strike ?out|se poncho", "k"), (r"base por bolas|boleto", "bb"), (r"golpeado", "golpeado"),
    (r"triple", "h3|p3"), (r"doblete|tubey|doble", "h2|p2"), (r"sencillo|hit|imparable", "h1"),
    (r"robo de (?:la )?base|se rob[oó]|base robada", "robo"), (r"robo(?: de balon)?", "robo|robo_balon"),
    (r"cogido robando|atrapado robando", "cogido"), (r"error", "error"), (r"elevado de sacrificio|fly de sacrificio", "sf"),
    (r"canasto clave|canasta clave", "clave"), (r"clavada|donqueo", "clavada"), (r"canast[oa]", "p2"),
    (r"tiro libre", "tl"), (r"tapon|bloqueo", "tapon"), (r"falta", "falta"), (r"foul", "foul|falta"),
    (r"strike", "strike"), (r"bola(?: mala)?", "bola"), (r"out", "out"), (r"fin(?:al)? del? (?:cuarto|periodo)", "fin_periodo"),
    (r"tiempo(?: pedido)?", "tiempo"),
]


def par(texto: str) -> tuple[int, int] | None:
    """«3-2», «3 a 2», «dos y uno» -> (3, 2)"""
    t = plano(texto)
    m = re.search(r"(\d+)\s*(?:-|–|a|y|por)\s*(\d+)", t)
    if m:
        return int(m[1]), int(m[2])
    palabras = "|".join(sorted(UNIDADES, key=len, reverse=True))
    m = re.search(rf"\b({palabras})\b\s*(?:a|y|por)\s*\b({palabras})\b", t)
    return (UNIDADES[m[1]], UNIDADES[m[2]]) if m else None


def desde_voz(texto: str, deporte) -> str | None:
    """Traduce una orden hablada a comando. None = no se reconoció."""
    t = texto.strip().strip(".!¡¿? ")
    p = plano(t)
    if t.startswith("/"):
        return t

    def cola(patron: str) -> str | None:
        """Texto original (con tildes) después del patrón."""
        m = re.match(patron, p)
        return t[m.end():].strip(" ,:.") if m else None

    m = re.match(r"(?:en|despues del?|para|al|cuando)\s*(?:el|la|llegue el|venga el)?\s*(?:proximo|proxima|siguiente)?\s*"
                 r"(corte|entrada|cambio de entrada|cambio|pausa|regreso|volver)[ ,]*(?:diga|di|menciona|dile|recuerda)?(?: que)?\s+", p)
    if m:
        cuando = {"cambio": "entrada", "cambio de entrada": "entrada", "volver": "regreso"}.get(m[1], m[1])
        return f"/luego {cuando} {t[m.end():]}"
    for patron, comando in (
        (r"(?:di|diga|dile al publico)(?: al aire)?(?: que)?\s+", "/di"), (r"salud[aeo]\w*(?: a| para)?\s+", "/saludo"),
        (r"(?:corrige|corrijo|correccion|corregir)[ ,:]*", "/corregir"), (r"(?:apunta|toma nota|nota)(?: que)?[ ,:]+", "/nota"),
        (r"(?:senala|cita)(?: la regla| el articulo)?(?: de| del| sobre)?\s+", "/senalar"),
        (r"(?:que dice|busca|consulta)\s+(?:la regla|el reglamento|las reglas|los estatutos|el articulo)(?: de| del| sobre)?\s*", "/regla"),
        (r"(?:anuncio|comercial|lee el (?:anuncio|comercial))(?: de)?\s*", "/anuncio"),
        (r"(?:el )?marcador(?: es| va| esta)?\s*", "/marcador"), (r"(?:el )?conteo(?: es| va| esta en| en)?\s*", "/conteo"),
        (r"(?:al bate|batea|bateador)(?: es)?\s+", "/bateador"), (r"(?:lanza|lanzador)(?: es)?\s+", "/lanzador"),
        (r"(?:mira|revisa|vigila)(?: la)?(?: zona| camara)?\s+", "/zona"),
    ):
        r = cola(patron)
        if r is not None:
            return f"{comando} {r}".strip()
    for patron, comando in ((r"(?:pausa|silencio|descansa)$", "/pausa"), (r"(?:callate|corta)$", "/callar"),
                            (r"(?:sigue|continua|dale)$", "/sigue"), (r".*\bchiste\b", "/chiste"),
                            (r"(?:deshacer|deshaz|borra eso|quita eso)", "/deshacer"), (r"(?:confirma\w*|correcto)$", "/confirmar"),
                            (r"(?:descarta\w*|negativo)$", "/descartar")):
        if re.match(patron, p):
            return comando
    # Jugada: «(fue) jonrón de Pérez», «anota un ponche al 24»
    limpio = re.sub(r"^(?:anota|fue|es|hubo|un|una|marca)\s+(?:un |una |el |la )?", "", p)
    for patron, claves in _JUGADAS_VOZ:
        m = re.match(rf"(?:{patron})\b", limpio)
        if m:
            clave = next((c for c in claves.split("|") if c in deporte.eventos), None)
            if clave:
                resto = re.sub(r"^\s*(?:de|del|a|al|para|por)\s+(?:el |la |numero )?", "", limpio[m.end():]).strip(" ,.")
                return f"/evento {clave} {resto}".strip()
    return None


class Comandos:
    def __init__(self, app):
        self.app = app      # Orquestador: da acceso a sesión, narrador, turnos y visión

    async def ejecutar(self, texto: str, fuente: str = "panel") -> str:
        """Ejecuta una orden y devuelve la confirmación para el director."""
        s = self.app.sesion
        texto = texto.strip()
        if not texto.startswith("/"):
            traducido = desde_voz(texto, s.deporte) or await self._con_ia(texto)
            if not traducido:
                raise ErrorJuego(f"No entendí la orden: «{texto}»")
            texto = traducido
        cmd, _, resto = texto.partition(" ")
        cmd = ALIAS.get(cmd.lower(), cmd.lower())
        if cmd not in AYUDA:
            raise ErrorJuego(f"No existe el comando {cmd}")
        r = getattr(self, "_" + cmd[1:])(resto.strip(), fuente)
        if asyncio.iscoroutine(r):
            r = await r
        self.app.publicar()
        return r

    async def _con_ia(self, texto: str) -> str | None:
        permitidos = {c: a for c, a in AYUDA.items() if c not in ("/final", "/inicio", "/di")}
        d = await self.app.llm.pedir_json(
            "Convierta la orden hablada de un director de transmisión en UN comando de la lista. Si no corresponde a ninguno, comando null.\n"
            + "\n".join(f"{c} {a}" for c, a in permitidos.items())
            + "\nJugadas válidas: " + json.dumps(self.app.sesion.deporte.eventos, ensure_ascii=False),
            f"Orden: {texto}\nFormato: {{\"comando\": \"/evento\", \"argumento\": \"hr Perez\"}}", max_tokens=80, espera=5)
        if d and d.get("comando") in permitidos:
            return f"{d['comando']} {d.get('argumento') or ''}".strip()
        return None

    # ── jugadas y marcador ──
    def _jugador(self, texto: str, lado: str | None = None) -> dict:
        j = self.app.sesion.buscar_jugador(texto, lado)
        if not j:
            raise ErrorJuego(f"No encuentro a «{texto}» en la alineación")
        return j

    def _evento(self, resto, fuente):
        s = self.app.sesion
        s.exigir()
        tipo, _, quien = resto.partition(" ")
        if not tipo:
            raise ErrorJuego("¿Qué jugada? Ejemplo: /evento hr Pérez")
        lado, jid = None, None
        if quien:
            q = plano(quien)
            lados = {"v": ("visitante", "v", plano(s.equipo("v")), plano(s.juego["visitante_abr"])),
                     "l": ("local", "l", plano(s.equipo("l")), plano(s.juego["local_abr"]))}
            lado = next((k for k, v in lados.items() if q in v), None)
            if not lado:
                clave = s.deporte.normalizar(tipo)
                ofensivo = s.deporte.lado_ofensivo(s.estado)
                j = (s.buscar_jugador(quien, ofensivo) if ofensivo and clave != "cambio_lanzador" else None) or self._jugador(quien)
                jid = j["jugador_id"]
        r, ev = self.app.anotar(tipo, jugador_id=jid, lado=lado, fuente=fuente)
        nombre = s.nombre(ev["jugador_id"])
        return f"{s.deporte.eventos[r.tipo]}{' de ' + nombre if nombre else ''}. {s.marcador_texto()}"

    def _marcador(self, resto, fuente):
        p = par(resto)
        if not p:
            raise ErrorJuego("Escriba el marcador así: /marcador 3-2 (visitante-local)")
        self.app.sesion.fijar({"puntos.v": p[0], "puntos.l": p[1]}, fuente, "marcador")
        return "Marcador: " + self.app.sesion.marcador_texto()

    def _conteo(self, resto, fuente):
        p = par(resto)
        if not p:
            raise ErrorJuego("Escriba el conteo así: /conteo 2-1 (bolas-strikes)")
        self.app.sesion.fijar({"bolas": p[0], "strikes": p[1]}, fuente, "conteo")
        return f"Conteo {p[0]}-{p[1]}"

    def _outs(self, resto, fuente):
        n = next(iter(numeros(resto)), "1" if re.search(r"\bun", plano(resto)) else None)
        if n is None:
            raise ErrorJuego("¿Cuántos outs? 0, 1 o 2")
        self.app.sesion.fijar({"outs": int(n)}, fuente, "outs")
        return f"Outs: {n}"

    def _bateador(self, resto, fuente):
        s = self.app.sesion
        s.exigir()
        j = self._jugador(resto, s.deporte.lado_ofensivo(s.estado))
        s.fijar({"bateador": j["jugador_id"]}, fuente, "bateador")
        self.app.turnos.purgar("turno")
        self.app.narrador._fondo(self.app.narrador.presentar_turno())
        return f"Al bate: {j['nombre']}"

    def _lanzador(self, resto, fuente):
        s = self.app.sesion
        s.exigir()
        at = s.deporte.lado_ofensivo(s.estado)
        j = (s.buscar_jugador(resto, "l" if at == "v" else "v") if at else None) or self._jugador(resto)
        s.fijar({"lanzador": j["jugador_id"]}, fuente, "lanzador")
        return f"Lanzando: {j['nombre']}"

    def _deshacer(self, _, fuente):
        self.app.turnos.purgar("jugada", "comentario", "turno", "conteo", "transicion")
        motivo = self.app.sesion.deshacer()
        return f"Deshecho: {motivo}. {self.app.sesion.marcador_texto()}"

    # ── correcciones ──
    def _corregir(self, resto, fuente):
        hecho = self.corregir(resto, fuente)
        if not hecho:
            raise ErrorJuego("No entendí qué corregir. Ejemplos: «van dos outs», «el bateador es Pérez», «no fue hit, fue error»")
        return "Corregido: " + ", ".join(hecho)

    def corregir(self, texto: str, fuente: str) -> list[str]:
        """Interpreta y aplica una corrección. Lista vacía = no era una corrección reconocible."""
        s = self.app.sesion
        if not s.juego:
            return []
        t = plano(texto).strip(" .!")
        cambios, hecho = {}, []

        m = re.search(r"\bfue\b(?!.*\bno fue\b)\s+(?:un |una |el |la |de )?([a-z0-9ñ .]+)$", t)
        if m and ("no fue" in t or t.startswith("fue")):
            dicho = m[1].strip()
            voz = desde_voz(dicho, s.deporte)
            tipo = voz.split()[1] if voz and voz.startswith("/evento") else None
            j = None if tipo else s.buscar_jugador(dicho)
            if tipo:
                hecho.append("la jugada fue " + s.cambiar_tipo_ultimo(tipo).lower())
            elif j:
                hecho.append("la jugada fue de " + s.reasignar_ultimo(j["jugador_id"]))
        if not hecho:
            ofensivo = s.deporte.lado_ofensivo(s.estado)
            if (m := re.search(r"(?:bateador|al bate|batea|el que batea)\s*(?:es|esta|ahora es)?\s+(.+?)(?:,|$)", t)) and ofensivo:
                if j := s.buscar_jugador(m[1], ofensivo):
                    cambios["bateador"] = j["jugador_id"]
            elif m := re.search(r"(?:lanzador|pitcher|lanza|lanzando)\s*(?:es|esta|ahora es)?\s+(.+?)(?:,|$)", t):
                if j := s.buscar_jugador(m[1]):
                    cambios["lanzador"] = j["jugador_id"]
            elif (m := re.search(r"\bno es (.+?),? (?:es|sino) (.+)$", t)) and ofensivo:
                if j := s.buscar_jugador(m[2]):
                    cambios["bateador" if j["lado"] == ofensivo else "lanzador"] = j["jugador_id"]
            if "conteo" in t and (p := par(t.split("conteo", 1)[1])):
                cambios["bolas"], cambios["strikes"] = p
            elif re.search(r"\b(marcador|juego|partido|score|van|gana|ganando)\b", t) and "out" not in t and (p := par(t)):
                mayor, menor = max(p), min(p)
                m = re.search(r"(?:favor de|gana|ganando|arriba)\s+(?:los |las |el |la )?([a-zñ ]+)", t)
                favorito = next((k for k in "vl" if m and plano(s.equipo(k)) in m[1] + " "), None)
                if favorito:
                    cambios[f"puntos.{favorito}"], cambios[f"puntos.{'l' if favorito == 'v' else 'v'}"] = mayor, menor
                else:
                    cambios["puntos.v"], cambios["puntos.l"] = p
            if m := re.search(r"\b(\w+) outs?\b", t):
                n = {"sin": 0, "un": 1, "no hay": 0}.get(m[1], UNIDADES.get(m[1], int(m[1]) if m[1].isdigit() else None))
                if n is not None and n <= 2:
                    cambios["outs"] = n
            if m := re.search(r"\b(alta|baja)\b", t):
                cambios["mitad"] = m[1]
        if cambios:
            validos = {k: v for k, v in cambios.items() if s.deporte.usa_orden or k.startswith("puntos")}
            hecho += s.fijar(validos, fuente, "correccion") if validos else []
        if hecho:
            self.app.db.insertar("correcciones_log", juego_id=s.juego["id"], texto=texto, fuente=fuente,
                                 cambios_json=json.dumps(hecho, ensure_ascii=False))
            # Lo que estaba por decirse pudo quedar mal: fuera.
            self.app.turnos.purgar("jugada", "comentario", "turno", "conteo", "relleno")
            self.app.publicar()
        return hecho

    # ── voz ──
    def _di(self, resto, fuente):
        if not resto:
            raise ErrorJuego("¿Qué digo?")
        self.app.turnos.aire(resto, "directo", origen="literal")
        return "Va al aire"

    def _luego(self, resto, fuente):
        self.app.sesion.exigir()
        m = re.match(r"(corte|entrada|cuarto|pausa|regreso)\s+(.+)", resto, re.I | re.S)
        cuando, texto = (m[1].lower(), m[2]) if m else ("corte", resto)
        cuando = "entrada" if cuando == "cuarto" else cuando
        if not texto.strip():
            raise ErrorJuego("¿Qué digo luego?")
        literal = texto.startswith(('"', "«"))      # entre comillas = palabra por palabra
        self.app.db.insertar("directrices", juego_id=self.app.sesion.juego["id"], texto=texto.strip('"«» '), disparador=cuando, literal=int(literal))
        return f"Anotado para {'el próximo corte' if cuando == 'corte' else 'el cambio de ' + s_periodo(self.app) if cuando == 'entrada' else 'la pausa' if cuando == 'pausa' else 'el regreso'}"

    def _anuncio(self, resto, fuente):
        return "Comercial en cola: " + self.app.narrador.comercial(resto or None)

    async def _saludo(self, resto, fuente):
        self.app.sesion.exigir()
        if not resto:
            raise ErrorJuego("¿A quién saludo?")
        await self.app.narrador.saludo(resto)
        return f"Saludo en cola para {resto}"

    async def _chiste(self, resto, fuente):
        self.app.sesion.exigir()
        await self.app.narrador.chiste()
        return "Chiste en cola"

    def _turno(self, resto, fuente):
        modo = {"ia": "ia", "principal": "ia", "compartido": "compartido", "ambos": "compartido", "humano": "humano",
                "invitado": "humano"}.get(plano(resto))
        if not modo:
            raise ErrorJuego("Use /turno ia, /turno compartido o /turno humano")
        self.app.turnos.modo = modo
        return {"ia": "La IA lleva la narración", "compartido": "Narración compartida", "humano": "El humano lleva la narración"}[modo]

    def _pausa(self, resto, fuente):
        self.app.turnos.pausado = True
        self.app.turnos.callar()
        return "Narración en pausa"

    def _sigue(self, resto, fuente):
        self.app.turnos.pausado = False
        return "Narración activa"

    def _callar(self, resto, fuente):
        self.app.turnos.callar()
        return "Cortado"

    # ── apuntes y reglas ──
    def _nota(self, resto, fuente):
        if not resto:
            raise ErrorJuego("¿Qué apunto?")
        s = self.app.sesion
        self.app.db.insertar("apuntes", juego_id=s.juego["id"] if s.juego else None, texto=resto, titulo=datetime.now().strftime("%H:%M"), fuente=fuente)
        return "Apuntado"

    def _regla(self, resto, fuente):
        juego = self.app.sesion.exigir()
        r = reglas.buscar(self.app.db, juego["liga_id"], resto, 1)
        if not r:
            return "No encuentro nada sobre eso en los reglamentos cargados"
        t = r[0]
        cab = ", ".join(x for x in (t["articulo"], t["titulo"]) if x) or t["reglamento"]
        return f"{cab}: {reglas.cita_corta(t, 400)}"

    def _senalar(self, resto, fuente):
        self.app.sesion.exigir()
        t = self.app.narrador.senalar(resto)
        return f"Al aire: {t['articulo']} de {t['reglamento']}"

    # ── visión ──
    async def _zona(self, resto, fuente):
        return await self.app.vigia.mirar(resto or "cam_general")

    async def _confirmar(self, resto, fuente):
        return self.app.resolver_propuesta(True, int(resto) if resto.isdigit() else None)

    def _descartar(self, resto, fuente):
        return self.app.resolver_propuesta(False, int(resto) if resto.isdigit() else None)

    # ── juego ──
    def _inicio(self, resto, fuente):
        self.app.sesion.exigir()
        self.app.sesion.cambiar_estado("en_vivo")
        self.app.narrador.apertura()
        return "Arrancamos"

    def _final(self, resto, fuente):
        s = self.app.sesion
        s.exigir()
        s.cambiar_estado("final")
        self.app.db.actualizar("juegos", s.juego["id"], resumen=resto or f"Final: {s.marcador_texto()}")
        self.app.narrador.cierre()
        return f"Juego cerrado. {s.marcador_texto()}"


def s_periodo(app) -> str:
    return app.sesion.deporte.periodo_nombre
