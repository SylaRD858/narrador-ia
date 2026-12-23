"""Reglas de marcador por deporte. Funciones puras: estado + evento -> estado nuevo.

Para agregar un deporte: herede de Deporte, defina `eventos` y `aplicar`, y regístrelo en DEPORTES.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

ORDINALES = ["", "primera", "segunda", "tercera", "cuarta", "quinta", "sexta", "séptima", "octava", "novena",
             "décima", "undécima", "duodécima", "decimotercera", "decimocuarta", "decimoquinta"]


def ordinal(n: int, masculino: bool = False) -> str:
    if n >= len(ORDINALES):
        return f"número {n}"
    texto = ORDINALES[n]
    if not masculino:
        return texto
    return {"primera": "primer", "tercera": "tercer"}.get(texto, texto[:-1] + "o")


@dataclass
class Resultado:
    estado: dict
    tipo: str                       # tipo final (un tercer strike se convierte en 'k')
    puntos: int = 0
    lado: str = "v"                 # equipo que protagoniza
    cambio_turno: bool = False      # entra otro bateador
    cambio_periodo: bool = False    # cambió la media entrada / el cuarto
    avisos: list[str] = field(default_factory=list)  # para el director, no al aire
    corredor: int | None = None     # quién robó / fue cogido (-1 = desconocido)
    lado_puntos: str | None = None  # si anota un equipo distinto al protagonista (error)


class Deporte:
    clave = "generico"
    nombre = "Deporte"
    periodo_nombre = "periodo"
    eventos: dict[str, str] = {"punto": "Punto", "tiempo": "Tiempo", "fin_periodo": "Fin del periodo"}
    alias: dict[str, str] = {}
    usa_orden = False

    def __init__(self, reglas: dict | None = None):
        self.reglas = reglas or {}
        if self.clave == "generico":        # voleibol, fútbol, dominó...: la liga dice cómo se llama y en qué se divide
            self.nombre = self.reglas.get("deporte_nombre") or self.nombre
            self.periodo_nombre = self.reglas.get("periodo_nombre") or self.periodo_nombre

    def inicial(self) -> dict:
        return {"periodo": 1, "puntos": {"v": 0, "l": 0}}

    def normalizar(self, tipo: str) -> str | None:
        t = tipo.lower().strip()
        return t if t in self.eventos else self.alias.get(t)

    def lado_ofensivo(self, e: dict) -> str | None:
        return None

    def aplicar(self, e: dict, tipo: str, *, jugador: int | None = None, lado: str | None = None,
                datos: dict | None = None) -> Resultado:
        e = copy.deepcopy(e)
        datos = datos or {}
        r = Resultado(e, tipo, lado=lado or "v")
        if tipo == "punto":
            r.puntos = int(datos.get("n", 1))
            e["puntos"][r.lado] += r.puntos
        elif tipo == "fin_periodo":
            e["periodo"] += 1
            r.cambio_periodo = True
        return r

    def situacion(self, e: dict) -> str:
        return f"{self.periodo_nombre.capitalize()} {e['periodo']}"


class Beisbol(Deporte):
    clave = "beisbol"
    nombre = "Béisbol"
    periodo_nombre = "entrada"
    usa_orden = True
    entradas = 9
    eventos = {
        "bola": "Bola", "strike": "Strike", "foul": "Foul", "k": "Ponche", "bb": "Base por bolas",
        "golpeado": "Golpeado", "h1": "Sencillo", "h2": "Doble", "h3": "Triple", "hr": "Jonrón",
        "out": "Out", "dp": "Doble matanza", "sf": "Elevado de sacrificio", "error": "Error",
        "robo": "Robo de base", "cogido": "Cogido robando", "wp": "Lanzamiento descontrolado",
        "carrera": "Carrera", "tiempo": "Tiempo", "cambio_lanzador": "Cambio de lanzador",
    }
    alias = {
        "homerun": "hr", "jonron": "hr", "jonrón": "hr", "cuadrangular": "hr", "ponche": "k", "strikeout": "k",
        "hit": "h1", "sencillo": "h1", "doble": "h2", "triple": "h3", "base": "bb", "boleto": "bb",
        "doblematanza": "dp", "dobleplay": "dp", "matanza": "dp", "robada": "robo", "sacrificio": "sf",
    }

    def inicial(self) -> dict:
        return {"periodo": 1, "mitad": "alta", "outs": 0, "bolas": 0, "strikes": 0, "bases": [None, None, None],
                "puntos": {"v": 0, "l": 0}, "hits": {"v": 0, "l": 0}, "errores": {"v": 0, "l": 0},
                "orden": {"v": 0, "l": 0}, "linea": {"v": [0], "l": []}, "lanzador": {"v": None, "l": None}}

    def lado_ofensivo(self, e: dict) -> str:
        return "v" if e["mitad"] == "alta" else "l"

    # Corredores: id del jugador, o -1 si no se sabe quién es.
    def aplicar(self, e, tipo, *, jugador=None, lado=None, datos=None) -> Resultado:
        e = copy.deepcopy(e)
        datos = datos or {}
        at = self.lado_ofensivo(e)
        df = "l" if at == "v" else "v"
        r = Resultado(e, tipo, lado=at, lado_puntos=at)
        bat = jugador or -1
        bases = e["bases"]

        def anota(n=1):
            r.puntos += n
            e["puntos"][at] += n
            while len(e["linea"][at]) < e["periodo"]:
                e["linea"][at].append(0)
            e["linea"][at][e["periodo"] - 1] += n

        def avanzan(n):
            """Avance estándar: cada corredor avanza n bases. El director ajusta si hubo algo distinto."""
            for i in (2, 1, 0):
                if bases[i] is not None:
                    quien, bases[i] = bases[i], None
                    if i + n > 2:
                        anota()
                    else:
                        bases[i + n] = quien

        def siguiente():
            r.cambio_turno = True
            e["bolas"] = e["strikes"] = 0
            e["orden"][at] += 1

        def outs(n):
            e["outs"] += n

        def forzados():
            if bases[0] is not None:
                if bases[1] is not None:
                    if bases[2] is not None:
                        anota()
                    bases[2] = bases[1]
                bases[1] = bases[0]
            bases[0] = bat

        if tipo == "strike":
            e["strikes"] += 1
            if e["strikes"] >= 3:
                tipo = "k"
        elif tipo == "bola":
            e["bolas"] += 1
            if e["bolas"] >= 4:
                tipo = "bb"
        elif tipo == "foul":
            e["strikes"] = min(2, e["strikes"] + 1)
        r.tipo = tipo

        if tipo in ("k", "out"):
            outs(1); siguiente()
        elif tipo in ("bb", "golpeado"):
            forzados(); siguiente()
        elif tipo in ("h1", "h2", "h3"):
            n = int(tipo[1])
            avanzan(n); bases[n - 1] = bat
            e["hits"][at] += 1; siguiente()
        elif tipo == "hr":
            avanzan(3); anota()
            e["hits"][at] += 1; siguiente()
        elif tipo == "dp":
            if not any(b is not None for b in bases):
                raise ValueError("No hay corredores en base para una doble matanza")
            if e["outs"] == 2:
                raise ValueError("Con dos outs no puede haber doble matanza")
            bases[next(i for i in (0, 1, 2) if bases[i] is not None)] = None
            outs(2); siguiente()
        elif tipo == "sf":
            if bases[2] is None:
                raise ValueError("No hay corredor en tercera para el elevado de sacrificio")
            if e["outs"] == 2:
                raise ValueError("Con dos outs ese elevado es el tercer out: use /evento out")
            bases[2] = None
            outs(1)
            anota(); siguiente()
        elif tipo == "error":
            r.lado = df
            avanzan(1); bases[0] = bat
            e["errores"][df] += 1; siguiente()
        elif tipo in ("robo", "cogido"):
            desde = datos.get("desde")
            i = int(desde) - 1 if desde else next(
                (i for i in (2, 1, 0) if bases[i] is not None and (i == 2 or bases[i + 1] is None)), None)
            if i is None or not 0 <= i <= 2 or bases[i] is None:
                raise ValueError("No hay corredor que pueda robar")
            r.corredor = bases[i]
            quien, bases[i] = bases[i], None
            if tipo == "cogido":
                outs(1)
            elif i == 2:
                anota()
            else:
                bases[i + 1] = quien
        elif tipo == "wp":
            avanzan(1)
        elif tipo == "carrera":
            i = next((i for i in (2, 1, 0) if bases[i] is not None), None)
            if i is not None:
                bases[i] = None
            anota()
        elif tipo == "cambio_lanzador":
            r.lado = df
            e["lanzador"][df] = jugador

        if e["outs"] >= 3:
            self._cambio(e, r)
        self._finales(e, r)
        return r

    def _cambio(self, e, r):
        r.cambio_periodo = True
        e.update(outs=0, bolas=0, strikes=0, bases=[None, None, None])
        if e["mitad"] == "alta":
            e["mitad"] = "baja"
        else:
            e["mitad"] = "alta"
            e["periodo"] += 1
        at = self.lado_ofensivo(e)
        while len(e["linea"][at]) < e["periodo"]:
            e["linea"][at].append(0)

    def _finales(self, e, r):
        total = int(self.reglas.get("entradas", self.entradas))
        v, l = e["puntos"]["v"], e["puntos"]["l"]
        if e["mitad"] == "baja" and e["periodo"] >= total and l > v:
            r.avisos.append("El local está arriba en la baja de la última entrada: ¿juego terminado? Use /final")
        elif r.cambio_periodo and e["mitad"] == "alta" and e["periodo"] > total and v != l:
            r.avisos.append("Se completaron las entradas reglamentarias: ¿juego terminado? Use /final")
        # Nocaut: solo si la liga lo configuró. Entradas completas para el que va perdiendo.
        jugadas_perdedor = e["periodo"] - 1 if (e["mitad"] == "alta" or v > l) else e["periodo"]
        for regla in self.reglas.get("nocaut", []):
            if r.puntos or r.cambio_periodo:
                if abs(v - l) >= regla["diferencia"] and jugadas_perdedor >= regla["desde"]:
                    r.avisos.append(f"Diferencia de {abs(v - l)} carreras: podría aplicar el nocaut de la liga")
                    break

    def situacion(self, e: dict) -> str:
        outs = {0: "sin outs", 1: "un out", 2: "dos outs"}.get(e["outs"], "")
        ocup = [n for n, b in zip(("primera", "segunda", "tercera"), e["bases"]) if b is not None]
        bases = ("bases llenas" if len(ocup) == 3 else
                 "bases limpias" if not ocup else "corredor en " + ocup[0] if len(ocup) == 1 else
                 "corredores en " + " y ".join(ocup))
        return f"{e['mitad'].capitalize()} de la {ordinal(e['periodo'])} entrada, {outs}, {bases}"


class Softbol(Beisbol):
    clave = "softbol"
    nombre = "Sóftbol"
    entradas = 7


class Baloncesto(Deporte):
    clave = "baloncesto"
    nombre = "Baloncesto"
    periodo_nombre = "cuarto"
    eventos = {
        "p2": "Canasto de 2", "p3": "Triple", "tl": "Tiro libre", "clave": "Canasto clave", "clavada": "Clavada",
        "falta": "Falta", "robo_balon": "Robo de balón", "tapon": "Tapón", "rebote": "Rebote",
        "tiempo": "Tiempo pedido", "fin_periodo": "Fin del cuarto",
    }
    alias = {"canasto": "p2", "doble": "p2", "triple": "p3", "libre": "tl", "donqueo": "clavada",
             "foul": "falta", "robo": "robo_balon", "tapón": "tapon", "bloqueo": "tapon"}
    VALOR = {"p2": 2, "p3": 3, "tl": 1, "clave": 2, "clavada": 2}

    def inicial(self) -> dict:
        return {"periodo": 1, "puntos": {"v": 0, "l": 0}, "faltas": {"v": 0, "l": 0},
                "linea": {"v": [0], "l": [0]}, "posesion": None}

    def aplicar(self, e, tipo, *, jugador=None, lado=None, datos=None) -> Resultado:
        e = copy.deepcopy(e)
        datos = datos or {}
        if tipo not in ("tiempo", "fin_periodo") and lado not in ("v", "l"):
            raise ValueError("Diga el jugador o el equipo (visitante / local)")
        r = Resultado(e, tipo, lado=lado or "v")
        if tipo in self.VALOR:
            r.puntos = int(datos.get("n", self.VALOR[tipo]))
            e["puntos"][lado] += r.puntos
            e["linea"][lado][-1] += r.puntos
        elif tipo == "falta":
            e["faltas"][lado] += 1
            if e["faltas"][lado] == int(self.reglas.get("faltas_bonus", 5)):
                r.avisos.append("Ese equipo llegó al límite de faltas del cuarto")
        elif tipo == "fin_periodo":
            r.cambio_periodo = True
            e["periodo"] += 1
            e["faltas"] = {"v": 0, "l": 0}
            for s in "vl":
                e["linea"][s].append(0)
            if e["periodo"] > int(self.reglas.get("cuartos", 4)) and e["puntos"]["v"] != e["puntos"]["l"]:
                r.avisos.append("Terminó el tiempo reglamentario: ¿juego terminado? Use /final")
        return r

    def situacion(self, e: dict) -> str:
        n = e["periodo"]
        total = int(self.reglas.get("cuartos", 4))
        return f"{ordinal(n, True).capitalize()} cuarto" if n <= total else "Tiempo extra"


DEPORTES = {c.clave: c for c in (Beisbol, Softbol, Baloncesto, Deporte)}


def crear(clave: str, reglas: dict | None = None) -> Deporte:
    return DEPORTES.get(clave, Deporte)(reglas)
