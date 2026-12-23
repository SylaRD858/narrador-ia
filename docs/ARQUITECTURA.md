# Arquitectura

## Decisiones

| Decisión | Por qué |
|---|---|
| Un solo programa en Python, sin Node ni compilación | Se instala con un doble clic y hay una sola cosa que puede fallar |
| Nativo en la PC, no en Docker | Un contenedor en Windows no alcanza el cable virtual, sus audífonos ni la ventana de OBS. Docker queda solo para la página pública |
| SQLite | No hay servidor de base de datos que mantener. El juego se guarda en cada jugada y se retoma si la PC se reinicia |
| Grito con plantilla, comentario con IA | El jonrón se canta sin esperar a internet. La IA añade el sabor uno o dos segundos después |
| El verificador es código, no una petición al modelo | «No inventes» no es garantía. Comparar contra la base de datos sí se puede probar |
| El ojo propone, el director confirma | Unas fotos no bastan para distinguir un quieto de un out |

## Vista general

```mermaid
flowchart LR
  subgraph PC["PC de transmisión"]
    OBS["OBS Studio"]
    subgraph N["Narrador IA"]
      OJO["Ojo: movimiento, OCR, análisis"]
      SES["Sesión: marcador y memoria"]
      CER["Cerebro: narrador, reglas, verificador"]
      TUR["Turnos: colas AIRE e INTERCOM"]
      MOT["Motor de audio"]
    end
    DB[("SQLite")]
  end
  OBS -- "multiview y escena al aire" --> OJO
  OJO -- "propuesta" --> SES
  SES <--> DB
  SES --> CER --> TUR --> MOT
  MOT -- "Bus 1, voz de aire" --> OBS
  SES -- "marcador y apuntes" --> OBS
  SES <-. "enlace opcional" .-> WEB["Página y panel en internet"]
```

## Buses de audio

```mermaid
flowchart LR
  IA["Voz IA"] --> DUCK["Ducking"] --> SUM(("+")) --> COMP["Compresor"] --> LIM["Limitador"] --> B1["BUS 1 · AIRE → fuente de navegador → OBS"]
  B3["BUS 3 · Mic director"] -- "solo con el botón Hablar al aire" --> SUM
  B3 -- "Intercom (Espacio)" --> STT["Voz a texto → orden"]
  PRIV["Respuestas y alertas"] --> B2["BUS 2 · INTERCOM → sus audífonos"]
  LIM -- "escucha" --> B2
  LIM --> RET["Retorno del invitado (mix-minus)"]
  B4["BUS 4 · Mic humano"] --> ECO["Cancelador de eco"] --> VAD["Detector de voz"] --> DUCK
  LIM -. "referencia" .-> ECO
```

- **Aislamiento.** `mezclar_aire()` no tiene ninguna línea que lea el intercom. El motor se niega a arrancar si intercom y aire comparten dispositivo, o si el intercom apunta a un cable virtual.
- **Sin cable virtual.** La voz de AIRE entra a OBS por una fuente de navegador (`/overlay/voz`), con unos 100 ms de retardo. Solo lleva el bus de aire y solo atiende a la misma PC. Un cable virtual sigue siendo opcional.
- **Mix-minus.** El retorno del invitado se arma con lo que sale al aire. Su micrófono no entra ahí, por construcción.
- **El micrófono humano va directo a OBS** como su propia fuente. Aquí solo se escucha, así que un fallo de este programa no deja mudo a su compañero.
- **Cesión del turno.** Al hablar el humano la IA baja en unos 40 ms. Si sigue 1.3 s, la IA se calla (3.5 s en una jugada).
- **Retardo.** Bloques de 10 ms. Las colas entre dispositivos botan lo viejo, así que el retardo no crece con las horas.
- **Bulla del estadio.** El detector aprende el nivel de ruido en 3 s. Una ovación sostenida no se confunde con el co-narrador.

## Quién habla

Dos colas que no se mezclan. En la de aire, por prioridad: orden directa y corrección, jugada, comentario y respuesta, comercial, saludo, encargo y regla, transición y presentación, conteo, relleno. Cada tipo vence: un conteo a los 3 s, una jugada a los 7. Una jugada nueva corta el relleno.

## Regla anti-alucinación

`cerebro/verificador.py` compara cada frase de la IA contra los hechos que recibió y la descarta si trae:

1. una cifra, en dígitos o en palabras, que no está en los hechos;
2. una afirmación estadística sin respaldo (récord, racha, líder, promedio…);
3. un nombre propio desconocido;
4. una cita de reglamento sin documento, o una ofensa.

Lo descartado sale como plantilla y queda visible en **Ajustes → Frases que no salieron**. El límite: detecta datos falsos, no una mala interpretación. Si la IA dice «qué batazo» en un toque de bola, pasa.

En los señalamientos arbitrales la IA no redacta. El artículo y la cita salen textuales del documento.

## Ojo virtual

| Modo | Monitor extra | Instala algo | Uso |
|---|---|---|---|
| Directo de OBS | No | No | Por defecto. Fotos de la escena por WebSocket |
| Cámara virtual de OBS | No | No | Más fluido. Salida de la cámara virtual = escena del multiview |
| Monitor | Físico o virtual | Controlador opcional | Clic derecho → Proyector de escena → monitor |
| Ventana | No | No | Proyector en ventana, a la vista (Windows) |
| Video | No | No | Ensayar con un juego grabado |

NDI no está incluido como modo propio. Una fuente NDI dentro de su escena multiview se ve igual que cualquier otra.

**Costo.** El movimiento se mide en la PC con imágenes de 160×90. Solo al detectar acción o un estallido del público sube a ráfaga y manda tres fotos a la IA, con 6 s mínimos entre análisis y un tope diario.

**Comerciales.** OBS avisa qué escena está al aire. Si es comercial o pausa, la IA calla y sigue vigilando `cam_general`. Una jugada ahí se le avisa por intercom; si la confirma, se anota y se cuenta al volver.

## Datos

- `jugador_equipo_historial`: un traspaso cierra una fila y abre otra. Disparadores de la base impiden borrar o reescribir. Un índice impide dos equipos vigentes en la misma liga.
- `eventos.equipo_id` guarda el equipo del momento, así que los números viejos se quedan donde ocurrieron.
- `estados_historial` guarda el marcador anterior a cada cambio: de ahí sale Deshacer.
- **Cada dato tiene un dueño.** Internet manda en ligas y calendario; la PC, en el juego que transmite. `juegos_pendientes` marca lo que falta subir y lo protege mientras tanto.
- `reglas_trozos` + FTS5: un trozo por artículo, búsqueda local con sinónimos (umpire/árbitro, jonrón/cuadrangular). No usa embeddings.

## Seguridad

- Escucha solo en la propia PC, salvo que lo cambie en el asistente. El panel exige PIN, con cinco intentos por minuto.
- El canal público recibe solo el marcador y el apunte puesto al aire.
- Si se cae la pantalla con «Hablar al aire» presionado, el micrófono se cierra solo.
- En internet: contraseñas con scrypt, sesión firmada, cinco intentos por minuto. Una cuenta de liga solo pasa si todo lo que toca la petición es de sus ligas; ante la duda se niega.
- A internet no suben el intercom, los apuntes sin mostrar, la bitácora ni los ajustes. Los comerciales y las notas del personal suben, pero solo se ven dentro del panel.
