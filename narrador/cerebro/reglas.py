"""Reglamentos: extracción (PDF, DOCX, TXT, MD), corte por artículo y búsqueda local con FTS5 (BM25)."""
from __future__ import annotations

import io
import re
from pathlib import Path

from ..db import Base
from .verificador import plano

ENCABEZADO = re.compile(
    r"^[\s#*]*((?:art[íi]culo|art\.|regla|secci[óo]n|cap[íi]tulo)\s+(?:\d+(?:[.\-]\d+)*|[IVXLC]+)(?:\s*[a-z]\))?)"
    r"[\s.:;\-–—*º°]*(.*)$", re.I)
SINONIMOS = {
    "umpire": ["arbitro", "principal"], "arbitro": ["umpire"], "jonron": ["cuadrangular", "homerun"],
    "ponche": ["strikeout", "ponchado"], "nocaut": ["ko", "knockout", "diferencia"], "lluvia": ["suspendido", "clima"],
    "protesta": ["reclamo", "apelacion"], "expulsion": ["expulsado", "sancion"], "refuerzo": ["refuerzos", "elegibilidad"],
    "lanzador": ["pitcher"], "pitcher": ["lanzador"], "tardanza": ["forfeit", "confiscado", "espera"],
    "obstruccion": ["interferencia"], "interferencia": ["obstruccion"], "falta": ["foul", "personal"],
}
VACIAS = set("a al ante como con cual cuando de del desde donde dice el ella en es esa ese eso esta este esto hay la las lo "
             "los mas me mi no o para pero por porque puede que quien se segun ser si sin sobre son su sus un una uno y ya "
             "regla reglas reglamento articulo liga juego pasa cuantos cuantas".split())
MAX_TROZO = 1200


def extraer(nombre: str, datos: bytes) -> list[tuple[int | None, str]]:
    ext = Path(nombre).suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        paginas = [(i, p.extract_text() or "") for i, p in enumerate(PdfReader(io.BytesIO(datos)).pages, 1)]
        if sum(len(t.strip()) for _, t in paginas) < 40:
            raise ValueError("Ese PDF es una imagen escaneada, sin texto. Páselo por OCR o suba el Word original.")
        return paginas
    if ext == ".docx":
        from docx import Document
        doc = Document(io.BytesIO(datos))
        lineas = [p.text for p in doc.paragraphs]
        lineas += [" | ".join(c.text for c in fila.cells) for t in doc.tables for fila in t.rows]
        return [(None, "\n".join(lineas))]
    if ext in (".txt", ".md"):
        for cod in ("utf-8-sig", "cp1252"):
            try:
                return [(None, datos.decode(cod))]
            except UnicodeDecodeError:
                continue
    raise ValueError("Formato no admitido. Use PDF, DOCX, TXT o MD.")


def trocear(paginas: list[tuple[int | None, str]]) -> list[dict]:
    """Un trozo por artículo; los muy largos se parten sin perder a qué artículo pertenecen."""
    trozos, actual = [], {"articulo": None, "titulo": None, "pagina": None, "lineas": []}

    def cerrar():
        texto = re.sub(r"\s+", " ", " ".join(actual["lineas"])).strip()
        if not texto and not actual["titulo"]:
            return
        texto = texto or actual["titulo"]
        base = {k: actual[k] for k in ("articulo", "titulo", "pagina")}
        while len(texto) > MAX_TROZO:
            corte = texto.rfind(". ", 300, MAX_TROZO) + 1 or MAX_TROZO
            trozos.append({**base, "texto": texto[:corte].strip()})
            texto = texto[corte:].strip()
        if texto:
            trozos.append({**base, "texto": texto})

    for pagina, contenido in paginas:
        for linea in contenido.splitlines():
            m = ENCABEZADO.match(linea)
            if m:
                cerrar()
                resto = m.group(2).strip(" *")
                corto = len(resto) <= 80 and not resto.endswith(".")
                actual = {"articulo": re.sub(r"\s+", " ", m.group(1)).strip().capitalize(), "pagina": pagina,
                          "titulo": resto if corto and resto else None, "lineas": [] if corto else [resto]}
            elif linea.strip():
                if actual["pagina"] is None:
                    actual["pagina"] = pagina
                actual["lineas"].append(linea.strip())
    cerrar()
    return trozos


def cargar(db: Base, liga_id: int, nombre: str, archivo: str, datos: bytes) -> dict:
    trozos = trocear(extraer(archivo, datos))
    if not trozos:
        raise ValueError("No encontré texto en ese documento.")
    with db.transaccion():
        rid = db.insertar("reglamentos", liga_id=liga_id, nombre=nombre, archivo=archivo, trozos=len(trozos))
        for t in trozos:
            db.insertar("reglas_trozos", reglamento_id=rid, **t)
    return {"id": rid, "trozos": len(trozos), "articulos": sum(1 for t in trozos if t["articulo"])}


def buscar(db: Base, liga_id: int, consulta: str, limite: int = 5) -> list[dict]:
    base = """SELECT t.id, t.articulo, t.titulo, t.texto, t.pagina, r.nombre AS reglamento
              FROM reglas_trozos t JOIN reglamentos r ON r.id = t.reglamento_id"""
    # Consulta directa: "artículo 12"
    m = re.search(r"\b(art[íi]culo|regla|secci[óo]n|cap[íi]tulo)\s+(\d+(?:[.\-]\d+)*)", consulta, re.I)
    if m:
        exactos = [t for t in db.todos(base + " WHERE r.liga_id=? AND t.articulo IS NOT NULL", liga_id)
                   if re.search(rf"(?<![\d.]){re.escape(m.group(2))}(?![\d]|\.\d)", t["articulo"])]
        if exactos:
            return exactos[:limite]
    palabras = [p for p in re.findall(r"[a-zñ0-9]+", plano(consulta)) if p not in VACIAS and len(p) > 1]
    if not palabras:
        return []
    terminos = set()
    for p in palabras:
        for q in [p, *SINONIMOS.get(p, [])]:
            raiz = q[:-2] if len(q) > 6 else q[:-1] if len(q) > 4 else q   # raíz simple: "lanzadores" ~ "lanzador"
            terminos.add(f'"{raiz}"*')
    return db.todos(base + """ JOIN reglas_fts f ON f.rowid = t.id
        WHERE r.liga_id=? AND reglas_fts MATCH ? ORDER BY bm25(reglas_fts, 4.0, 3.0, 1.0) LIMIT ?""",
                    liga_id, " OR ".join(sorted(terminos)), limite)


def cita_corta(trozo: dict, maximo: int = 260) -> str:
    """Primeras oraciones del artículo, textuales, para leer al aire."""
    texto, salida = trozo["texto"], ""
    for oracion in re.split(r"(?<=[.;])\s+", texto):
        if salida and len(salida) + len(oracion) > maximo:
            break
        salida = f"{salida} {oracion}".strip()
    if len(salida) > maximo * 1.6:
        salida = salida[:maximo].rsplit(" ", 1)[0] + "…"
    return salida.rstrip(".;")
