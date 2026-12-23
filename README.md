# Narrador IA

Narrador deportivo principal para transmisiones con OBS: béisbol, sóftbol, baloncesto y otros. Corre en su PC, sin mensualidades.

## Instalar (Windows)

1. Descomprima la carpeta en un lugar fijo, por ejemplo `C:\NarradorIA`.
2. Doble clic en **`Instalar.bat`** y responda las preguntas.
3. Para usarlo: acceso directo **Narrador IA** del escritorio. Entre con su usuario y contraseña de la página.

macOS o Linux: `./instalar.sh` y luego `./iniciar.sh`.

La guía completa, con OBS y el audio paso a paso, está en [docs/INSTALACION.md](docs/INSTALACION.md).

## Actualizar

Cierre el programa, descomprima el zip nuevo **sobre la misma carpeta** y acepte reemplazar. Sus ligas (`datos`) y su configuración (`.env`) no vienen en el zip, así que se conservan.

## Crear una liga

Panel → **Ligas y juegos → Nueva liga**. Son cinco pasos y cada uno se guarda al momento:

1. **La liga:** nombre, deporte (o escriba otro, como voleibol), logo, temporada, entradas y nocaut.
2. **Estatutos:** PDF, Word, TXT o MD. Los que quiera.
3. **Equipos y roster:** logo, color y la lista de jugadores, pegada desde Excel o en un CSV.
4. **Personal:** árbitros, anotadores, directores.
5. **Calendario.**

## Calendario

**Armar calendario** hace el todos contra todos con sus días, horas y canchas. Reparte casa y visita, salta los feriados que marque y evita que un equipo juegue dos veces el mismo día o que dos juegos caigan en la misma cancha, aunque sean de ligas distintas. Primero muestra la propuesta; nada se guarda hasta que usted acepte.

¿Llovió? Toque el juego → **Suspender**. Luego ábralo de nuevo y elija una de las fechas libres. En la PC también puede arrastrar un juego a otro día.

Los play-offs se añaden a mano con **Añadir un juego**.

## Panel en internet

La página pública y el panel de ligas pueden vivir en su servidor. Usted entra con usuario y contraseña desde cualquier lugar, y puede dar a cada liga una cuenta que solo ve lo suyo. La transmisión en vivo sigue en la PC.

1. En el servidor: `sudo bash servidor/instalar-servidor.sh`. Al final muestra la dirección y su contraseña.
2. En la PC: abra el programa y entre con ese mismo usuario y contraseña. Queda conectada sola. El programa ya trae la dirección del servidor (`SERVIDOR` en `.env` la cambia).

Contraseña olvidada: vea docs/INSTALACION.md, sección 7.

## Primer ensayo, sin cámaras ni micrófonos

1. Acepte la liga de ejemplo al final del asistente.
2. En el panel: **Ligas y juegos → Transmitir → Empezar transmisión**.
3. Toque *Sencillo*, *Jonrón*, *Ponche*. Escriba `/corregir van dos outs` o `/regla nocaut`.
4. En **Ajustes → Ensayar al co-narrador** escriba lo que diría su compañero.

## Órdenes

Se escriben en el panel o se hablan manteniendo **Espacio** (intercom privado).

| Orden | Qué hace |
|---|---|
| `/evento hr Pérez` o «jonrón de Pérez» | Anota y narra. Acepta nombre o número |
| `/corregir no fue hit, fue error` | Rehace la última jugada. También «van dos outs», «el bateador es Mateo», «no fue Mateo, fue Quezada» |
| `/marcador 3-2`, `/conteo 2-1`, `/outs 1` | Ajuste a mano (visitante-local, bolas-strikes) |
| `/bateador`, `/lanzador` | Quién batea o lanza |
| `/deshacer` | Revierte el último cambio |
| `/di texto` | Lo dice al aire tal cual |
| `/luego corte texto` | Lo deja para el próximo corte, `entrada`, `pausa` o `regreso`. Entre comillas se lee palabra por palabra |
| `/anuncio`, `/saludo`, `/chiste`, `/nota` | Comercial, saludo, chiste, apunte para pantalla |
| `/regla lluvia` | Le responde a usted por intercom |
| `/senalar protesta` | Cita la regla al aire, con tacto y mencionando al árbitro |
| `/zona cam_general` | La IA mira esa zona y le cuenta |
| `/confirmar`, `/descartar` | Responde a la jugada que propuso el ojo |
| `/turno ia`, `compartido`, `humano` | Quién lleva la narración |
| `/pausa`, `/sigue`, `/callar` | Pausar, reanudar, cortar la frase |
| `/inicio`, `/final` | Abrir y cerrar el juego |

## Carpetas

```
narrador-ia/
├─ Instalar.bat · Iniciar.bat · Asistente.bat      Windows
├─ instalar.sh · iniciar.sh                        macOS y Linux
├─ instalador/instalar.ps1
├─ servidor/instalar-servidor.sh                  página y panel en su servidor (Ubuntu + Caddy)
├─ Dockerfile · docker-compose.yml                 solo la página pública
├─ db/migraciones/001_inicial.sql                  esquema (002: calendario, 003 y 004: cuentas y enlace)
├─ narrador/
│  ├─ servidor.py        API, WebSockets, PIN
│  ├─ orquestador.py     une todas las piezas
│  ├─ sesion.py          juego en vivo: marcador, turno, correcciones, deshacer
│  ├─ deportes.py        reglas de marcador por deporte
│  ├─ calendario.py      armado del calendario y fechas libres
│  ├─ cuentas.py         usuarios y permisos del panel en internet
│  ├─ enlace.py          sincronización entre la PC y la página
│  ├─ asistente.py       configuración inicial y diagnóstico
│  ├─ cerebro/           narrador, turnos, comandos, verificador, plantillas, reglas, fichas, llm
│  ├─ audio/             motor (buses), dsp (compresor, limitador, VAD, eco), dispositivos, tts, stt
│  └─ vision/            obs_ws, captura (ojo virtual, zonas), vigia (movimiento, OCR, análisis)
├─ web/
│  ├─ publico/           ligas, equipos, jugadores, juegos, reglamento
│  ├─ control/           panel del director
│  └─ overlay/           marcador y apuntes para OBS
├─ tests/                69 pruebas
└─ docs/                 ARQUITECTURA · INSTALACION · PLAN
```

## Desarrollo

```
.venv\Scripts\python -m pip install pytest
.venv\Scripts\python -m pytest
```

- Chistes y frases propias: `narrador/cerebro/plantillas.py`.
- Otro deporte: una clase nueva en `narrador/deportes.py`.
- Sus datos viven en `datos/narrador.db`. Copie esa carpeta para respaldarlos.
