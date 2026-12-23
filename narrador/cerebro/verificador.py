"""Regla anti-alucinación, aplicada por CÓDIGO y no por confianza en el modelo.

Todo texto que genere la IA pasa por aquí antes de llegar al aire. Si menciona una cifra, una racha, un
artículo o un nombre propio que no esté en los hechos confirmados, se descarta y sale la plantilla segura.
"""
from __future__ import annotations

import re
import unicodedata

UNIDADES = {n: i for i, n in enumerate(
    "cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciseis diecisiete "
    "dieciocho diecinueve veinte veintiuno veintidos veintitres veinticuatro veinticinco veintiseis veintisiete "
    "veintiocho veintinueve".split())}
UNIDADES |= {"un": 1, "una": 1, "veintiun": 21}
DECENAS = dict(zip("treinta cuarenta cincuenta sesenta setenta ochenta noventa".split(), range(30, 100, 10)))
CENTENAS = {"cien": 100, "ciento": 100, "doscientos": 200, "trescientos": 300, "cuatrocientos": 400,
            "quinientos": 500, "seiscientos": 600, "setecientos": 700, "ochocientos": 800, "novecientos": 900}
ORDINALES = {}
for _i, _n in enumerate("primer segund tercer cuart quint sext septim octav noven decim undecim duodecim".split(), 1):
    for _s in ("", "o", "a"):
        ORDINALES[_n + _s] = _i

# Palabras que afirman un dato histórico o estadístico: solo valen si esa idea está en los hechos.
AFIRMACIONES = ("record", "racha", "consecutiv", "lider", "invict", "campeon", "historic", "primera vez", "de por vida",
                "promedio", "temporada pasada", "ultimos juegos", "mejor bateador", "mas valioso", "novato",
                "efectividad", "ha conectado", "lleva conectad", "el ano pasado", "seleccion nacional")
OFENSAS = ("ciego", "ladron", "vendido", "incompetente", "verguenza", "robo descarado", "nos robaron", "burro",
           "inepto", "corrupt", "malisimo", "payaso", "bruto", "idiota", "pesimo", "descarad", "comprado", "lentes")
COMUNES = set("dios senor senora republica dominicana caribe quisqueya virgen altagracia navidad si no ia obs "
              "compadre mi que ay wow".split())


def plano(texto: str) -> str:
    t = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _sin_ceros(n: str) -> str:
    return n.lstrip("0") or "0"


def numeros(texto: str) -> set[str]:
    """Todas las cifras de un texto, en dígitos o en palabras. 'un/una' se ignora: es artículo."""
    t = plano(texto)
    salida: set[str] = set()
    for m in re.findall(r"\d+", t):
        salida.add(_sin_ceros(m))
    palabras = re.findall(r"[a-zñ]+", t)
    i = 0
    while i < len(palabras):
        p = palabras[i]
        total, usado = 0, 0
        if p in CENTENAS:
            total, usado = CENTENAS[p], 1
            p = palabras[i + 1] if i + 1 < len(palabras) else ""
        if p in DECENAS:
            total, usado = total + DECENAS[p], usado + 1
            j = i + usado
            if j + 1 < len(palabras) and palabras[j] == "y" and 1 <= UNIDADES.get(palabras[j + 1], 0) <= 9:
                total, usado = total + UNIDADES[palabras[j + 1]], usado + 2
        elif p in UNIDADES and (usado or p not in ("un", "una", "uno")):
            total, usado = total + UNIDADES[p], usado + 1
        if usado:
            if i + usado < len(palabras) and palabras[i + usado] == "mil":
                total, usado = total * 1000, usado + 1
            salida.add(str(total))
            i += usado
            continue
        if p in ("mil", "millon", "millones"):
            salida.add(p)
        if p in ORDINALES and i + 1 < len(palabras) and \
                palabras[i + 1] in ("entrada", "inning", "episodio", "cuarto", "periodo", "turno", "juego", "jonron",
                                    "ponche", "hit"):
            salida.add(str(ORDINALES[p]))
        i += 1
    return salida


def _nombres(texto: str) -> set[str]:
    """Palabras con mayúscula que no abren oración."""
    salida = set()
    for oracion in re.split(r"[.!?¡¿:\n\"«»—…]+", texto):
        palabras = re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+", oracion)
        for p in palabras[1:]:
            if p[0].isupper() and len(p) > 2 and not p.isupper():
                salida.add(plano(p))
    return salida


def verificar(texto: str, hechos: str) -> list[str]:
    """Devuelve la lista de problemas; vacía = se puede decir al aire."""
    problemas = []
    t, h = plano(texto), plano(hechos)
    if not texto.strip():
        return ["texto vacío"]
    extra = numeros(texto) - numeros(hechos)
    if extra:
        problemas.append("cifras sin respaldo: " + ", ".join(sorted(extra)))
    for a in AFIRMACIONES:
        if a in t and a not in h:
            problemas.append(f"afirmación sin respaldo: «{a}»")
    palabras_h = set(re.findall(r"[a-zñ]+", h))
    raros = {n for n in _nombres(texto) if n not in palabras_h and n not in COMUNES}
    if raros:
        problemas.append("nombres sin respaldo: " + ", ".join(sorted(raros)))
    if re.search(r"\b(articulo|regla|seccion|capitulo|inciso)\s+[\dIVX]", t, re.I) and \
            not re.search(r"\b(articulo|regla|seccion|capitulo|inciso)\b", h):
        problemas.append("cita de reglamento sin documento")
    return problemas


def ofensivo(texto: str) -> bool:
    t = plano(texto)
    return any(re.search(rf"\b{o}", t) for o in OFENSAS)


def para_voz(texto: str) -> str:
    """Adapta el texto escrito a como se debe pronunciar."""
    t = re.sub(r"(?<!\d)\.(\d{3})\b", r"\1", texto)            # .312 -> 312
    t = re.sub(r"(?<![\d\-–])(\d{1,3})[-–](\d{1,3})(?![\d\-–])", r"\1 a \2", t)  # 3-2 -> 3 a 2 (no toca teléfonos)
    t = re.sub(r"\b([a-záéíóúñ]+) \(\d+\)", r"\1", t)            # «diez (10)» -> «diez»
    return re.sub(r"[*_#`]+", "", t).strip()
