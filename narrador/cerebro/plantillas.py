"""Frases seguras. Se usan para el grito inmediato de cada jugada y como respaldo si la IA no responde.

Los remates no llevan cifras: son puro sabor. Puede agregar los suyos en las listas.
Campos: {jugador} {equipo} {rival} {lanzador} {situacion} {marcador}
"""
from __future__ import annotations

import random
import re

JUGADA: dict[str, list[str]] = {
    "hr": ["¡Se va, se va, se va... y se fue! ¡Jonrón de {jugador}!",
           "¡Le dio con todo! ¡Díganle adiós a esa pelota! ¡Cuadrangular de {jugador}!",
           "¡Para la calle! ¡{jugador} la desapareció!"],
    "k": ["¡Ponchado! Se va {jugador} abanicando la brisa.", "¡Le cantaron el tercero! Ponche para {jugador}.",
          "¡Lo poncharon! {lanzador} se queda con el duelo ante {jugador}."],
    "h1": ["¡Línea, y es hit! Sencillo de {jugador}.", "¡Imparable de {jugador}!"],
    "h2": ["¡Al hueco! ¡Doble de {jugador}!", "¡{jugador} llega de pie a la segunda, tubey!"],
    "h3": ["¡Corre, corre, corre! ¡Triple de {jugador}!"],
    "bb": ["Cuarta mala. Base por bolas para {jugador}.", "{jugador} negocia el boleto y se va a primera."],
    "golpeado": ["¡Le dieron! {jugador} va a la inicial golpeado por el lanzamiento."],
    "out": ["Out. Se retira {jugador}.", "¡Fuera! {jugador} es dominado."],
    "dp": ["¡Doble matanza! ¡Dos por el precio de una!", "¡A segunda, a primera... doble play!"],
    "sf": ["Elevado profundo, pisa y corre... ¡anota! Sacrificio de {jugador}."],
    "error": ["¡Se le fue! Error de {equipo}, y {jugador} está a salvo.", "¡Pifia de {equipo}! Vive {jugador}."],
    "robo": ["¡Se va el corredor... y quieto! ¡Base robada por {jugador}!", "¡{jugador} se la llevó en las patas! Robo."],
    "cogido": ["¡Lo atraparon! {jugador} es cogido robando."],
    "wp": ["¡Se le escapó al receptor! Avanzan los corredores."],
    "carrera": ["¡Anota {equipo}!", "¡Carrera para {equipo}!"],
    "cambio_lanzador": ["Movimiento en la lomita: entra a lanzar {jugador} por {equipo}."],
    "tiempo": ["Hay tiempo pedido.", "Piden tiempo; respiramos un momentito."],
    "p2": ["¡Adentro! Canasto de {jugador} para {equipo}.", "¡{jugador} la deposita! Suma {equipo}."],
    "p3": ["¡De larga distancia... limpiecita! ¡Triple de {jugador}!", "¡Desde su casa! ¡Triple para {equipo}!"],
    "tl": ["Bueno el libre de {jugador}."],
    "clave": ["¡Canastazo de {jugador} en el momento grande! ¡Qué clase de sangre fría!"],
    "clavada": ["¡La clavó! ¡{jugador} se colgó del aro!"],
    "falta": ["Falta señalada a {jugador}, de {equipo}."],
    "robo_balon": ["¡Se la quitó! Robo de {jugador}."],
    "tapon": ["¡Para allá! ¡Taponazo de {jugador}!"],
    "rebote": ["Rebote para {jugador}."],
    "punto": ["¡Punto para {equipo}!"],
}

CONTEO = {
    "bola": ["Mala. {conteo}.", "Afuera. {conteo}."],
    "strike": ["¡Strike! {conteo}.", "Cantado el strike. {conteo}."],
    "foul": ["Foul. {conteo}.", "La manda para atrás. {conteo}."],
}

REMATES: dict[str, list[str]] = {
    "hr": ["¡Esa bola pidió pasaporte y ni visa le revisaron!", "¡A esa pelota hay que mandarle el almuerzo, que no vuelve hoy!",
           "¡El que la encuentre que la traiga, que las bolas están caras!", "¡Esa iba con maleta, neceser y todo!",
           "¡Apaguen los radares, que eso fue un vuelo comercial!", "¡Se la llevó con todo y costura!"],
    "k": ["¡Abanicó tanto que refrescó el dugout completo!", "Con ese swing se quitó el calor medio estadio.",
          "Le tiraron un acertijo y no trajo lápiz.", "Ese bate hoy vino de adorno, pero mañana es otro día.",
          "La vio pasar como guagua llena."],
    "error": ["La pelota venía con mantequilla, mi gente.", "Eso le pasa hasta al más pintao; a sacudirse el polvo.",
              "El guante pidió un minuto de vacaciones.", "Esa bola salió más viva que gato en marquesina."],
    "dp": ["¡Barrieron, trapearon y cerraron la puerta!", "¡Eso fue un combo con papas y refresco!",
           "¡Mataron la jugada con todo y mudanza!"],
    "robo": ["¡Salió más rápido que motoconcho sin luz roja!", "¡Pidió la base prestada y no la piensa devolver!",
             "¡Cuando el receptor miró, ya él estaba preguntando qué hay de cena!"],
    "clave": ["¡Ese hombre no tiene nervios, tiene cables pelaos!", "¡Con ese pulso puede enhebrar una aguja en una guagua!"],
    "p3": ["¡Eso cayó más limpio que patio de abuela!", "¡Pidió permiso desde el parqueo y le dijeron que sí!"],
    "clavada": ["¡Al aro hay que ponerle hielo!", "¡Bajó del aire con noticias de allá arriba!"],
    "tapon": ["¡Devuelto al remitente!", "¡Hoy no se fía, mañana sí!"],
    "general": ["¡Esto está más bueno que un sancocho un domingo!", "¡El que se paró a buscar agua se perdió media película!",
                "¡Agárrense, que esto está sabroso!", "¡Aquí no se duerme ni el que vende el café!"],
}

RELLENO = ["{situacion}. {marcador}.", "Seguimos con ustedes: {marcador}. {situacion}.",
           "Para el que acaba de llegar: {marcador}."]
TRANSICION = ["Cambian los papeles. {marcador}. Nos vamos: {situacion}.", "Se acabó ese capítulo. {marcador}. Ahora, {situacion}."]
APERTURA = ["¡Muy buenas, mi gente! Bienvenidos: hoy se miden {visitante} y {local}. ¡Pónganse cómodos, que esto arranca!"]
CIERRE = ["¡Y se acabó lo que se daba! {marcador}. Gracias por acompañarnos, mi gente. ¡Hasta la próxima!"]
DIPLOMATICO = ["Jugada apretada, y con todo respeto a {arbitro}, que la tuvo más cerca que nosotros: el reglamento de la liga, "
               "en su {articulo}, dice lo siguiente: {cita}. El criterio final siempre es de quien está en el terreno.",
               "Vamos con calma en esta. {articulo} del reglamento establece: {cita}. {arbitro} tomó su decisión con el ángulo "
               "que tenía, y eso se respeta."]


class _Hueco(dict):
    def __missing__(self, k):
        return ""


def llenar(opciones: list[str], **campos) -> str:
    # Evita frases que mencionen a alguien que no conocemos.
    validas = [o for o in opciones if all(campos.get(c) for c in _campos(o))] or opciones
    return pulir(random.choice(validas).format_map(_Hueco(campos)))


def pulir(texto: str) -> str:
    """Contracciones (a el -> al), espacios y mayúscula al abrir oración."""
    t = re.sub(r"\b([Aa]|[Dd]e) el (?=[a-z])", lambda m: m[1] + "l ", " ".join(texto.split()))
    return re.sub(r"(^|[.!?]\s+)([a-záéíóúñ])", lambda m: m[1] + m[2].upper(), t)


def _campos(texto: str) -> list[str]:
    import string
    return [c for _, c, _, _ in string.Formatter().parse(texto) if c]
