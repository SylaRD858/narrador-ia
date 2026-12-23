-- Narrador IA · esquema inicial (SQLite 3.35+)
-- Convención: 'v' = visitante, 'l' = local. Fechas en ISO-8601 (hora local).

-- ───────────── Ligas, equipos, jugadores ─────────────
CREATE TABLE ligas (
  id INTEGER PRIMARY KEY,
  nombre TEXT NOT NULL UNIQUE,
  deporte TEXT NOT NULL,                      -- beisbol | softbol | baloncesto | generico
  pais TEXT, descripcion TEXT, logo_url TEXT,
  reglas_json TEXT NOT NULL DEFAULT '{}'      -- {"entradas":7,"nocaut":[{"desde":5,"diferencia":10}]}
);

CREATE TABLE temporadas (
  id INTEGER PRIMARY KEY,
  liga_id INTEGER NOT NULL REFERENCES ligas(id) ON DELETE RESTRICT,
  nombre TEXT NOT NULL,
  inicio TEXT, fin TEXT,
  activa INTEGER NOT NULL DEFAULT 1,
  UNIQUE (liga_id, nombre)
);

CREATE TABLE equipos (
  id INTEGER PRIMARY KEY,
  liga_id INTEGER NOT NULL REFERENCES ligas(id) ON DELETE RESTRICT,
  nombre TEXT NOT NULL,
  abreviatura TEXT NOT NULL,
  ciudad TEXT,
  color TEXT NOT NULL DEFAULT '#1f4e9e',
  logo_url TEXT,
  UNIQUE (liga_id, nombre)
);

CREATE TABLE jugadores (
  id INTEGER PRIMARY KEY,
  nombre TEXT NOT NULL,
  apodo TEXT, posicion TEXT, batea TEXT, lanza TEXT,
  foto_url TEXT,
  notas TEXT                                  -- datos curiosos confirmados; el narrador puede usarlos
);

-- Historial de equipos. Un traspaso CIERRA la fila vigente y ABRE otra; nunca se sobrescribe.
CREATE TABLE jugador_equipo_historial (
  id INTEGER PRIMARY KEY,
  jugador_id INTEGER NOT NULL REFERENCES jugadores(id) ON DELETE RESTRICT,
  liga_id INTEGER NOT NULL REFERENCES ligas(id) ON DELETE RESTRICT,
  equipo_id INTEGER NOT NULL REFERENCES equipos(id) ON DELETE RESTRICT,
  temporada_id INTEGER REFERENCES temporadas(id) ON DELETE RESTRICT,
  numero TEXT,
  fecha_alta TEXT NOT NULL,
  fecha_baja TEXT,
  tipo TEXT NOT NULL DEFAULT 'alta',          -- alta | traspaso | prestamo | regreso
  notas TEXT,
  CHECK (fecha_baja IS NULL OR fecha_baja >= fecha_alta)
);
-- Un solo equipo vigente por jugador y liga.
CREATE UNIQUE INDEX ux_membresia_vigente ON jugador_equipo_historial (jugador_id, liga_id) WHERE fecha_baja IS NULL;
CREATE INDEX ix_membresia_equipo ON jugador_equipo_historial (equipo_id, fecha_baja);

CREATE TRIGGER historial_no_se_borra BEFORE DELETE ON jugador_equipo_historial
BEGIN SELECT RAISE(ABORT, 'El historial de equipos no se borra: cierre la membresía con fecha de baja'); END;
CREATE TRIGGER historial_no_cambia_equipo BEFORE UPDATE OF jugador_id, equipo_id, liga_id ON jugador_equipo_historial
BEGIN SELECT RAISE(ABORT, 'Para cambiar de equipo registre un traspaso, no edite la membresía'); END;

-- Estadísticas anteriores al sistema (o importadas), atadas al equipo de entonces.
CREATE TABLE estadisticas_previas (
  id INTEGER PRIMARY KEY,
  jugador_id INTEGER NOT NULL REFERENCES jugadores(id) ON DELETE RESTRICT,
  temporada_id INTEGER REFERENCES temporadas(id),
  equipo_id INTEGER REFERENCES equipos(id),
  datos_json TEXT NOT NULL,                   -- {"vb":64,"h":20,"hr":3,"ci":11}
  fuente TEXT,
  UNIQUE (jugador_id, temporada_id, equipo_id)
);

CREATE TABLE personal (
  id INTEGER PRIMARY KEY,
  liga_id INTEGER REFERENCES ligas(id),
  nombre TEXT NOT NULL,
  rol TEXT NOT NULL,                          -- umpire | arbitro | anotador | compilador | director_campo | otro
  notas TEXT,
  activo INTEGER NOT NULL DEFAULT 1
);

-- ───────────── Juegos ─────────────
CREATE TABLE juegos (
  id INTEGER PRIMARY KEY,
  liga_id INTEGER NOT NULL REFERENCES ligas(id),
  temporada_id INTEGER REFERENCES temporadas(id),
  deporte TEXT NOT NULL,
  visitante_id INTEGER NOT NULL REFERENCES equipos(id),
  local_id INTEGER NOT NULL REFERENCES equipos(id),
  fecha TEXT NOT NULL,
  estadio TEXT,
  estado TEXT NOT NULL DEFAULT 'programado',  -- programado | en_vivo | final | suspendido
  estado_json TEXT NOT NULL DEFAULT '{}',     -- marcador vivo completo
  puntos_v INTEGER NOT NULL DEFAULT 0,
  puntos_l INTEGER NOT NULL DEFAULT 0,
  resumen TEXT,
  CHECK (visitante_id <> local_id)
);

CREATE TABLE juego_personal (
  juego_id INTEGER NOT NULL REFERENCES juegos(id) ON DELETE CASCADE,
  personal_id INTEGER NOT NULL REFERENCES personal(id),
  funcion TEXT NOT NULL,                      -- principal | primera | segunda | tercera | anotador | compilador | ...
  PRIMARY KEY (juego_id, personal_id, funcion)
);

CREATE TABLE alineaciones (
  juego_id INTEGER NOT NULL REFERENCES juegos(id) ON DELETE CASCADE,
  lado TEXT NOT NULL CHECK (lado IN ('v','l')),
  jugador_id INTEGER NOT NULL REFERENCES jugadores(id),
  orden INTEGER,                              -- turno al bate; NULL = banca / lanzador sin turno
  posicion TEXT, numero TEXT,
  PRIMARY KEY (juego_id, jugador_id)
);

-- El equipo se guarda EN el evento: si el jugador cambia de equipo, sus números viejos quedan donde ocurrieron.
CREATE TABLE eventos (
  id INTEGER PRIMARY KEY,
  juego_id INTEGER NOT NULL REFERENCES juegos(id) ON DELETE CASCADE,
  tipo TEXT NOT NULL,
  periodo INTEGER, mitad TEXT, lado TEXT,
  equipo_id INTEGER REFERENCES equipos(id),
  jugador_id INTEGER REFERENCES jugadores(id),
  rival_id INTEGER REFERENCES jugadores(id),  -- lanzador en béisbol/sóftbol
  datos_json TEXT NOT NULL DEFAULT '{}',
  fuente TEXT NOT NULL,                       -- panel | voz | ocr | vision | humano
  anulado INTEGER NOT NULL DEFAULT 0,
  creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX ix_eventos_juego ON eventos (juego_id, id);
CREATE INDEX ix_eventos_jugador ON eventos (jugador_id, tipo);

-- Foto del estado ANTES de cada cambio: permite deshacer y auditar el marcador.
CREATE TABLE estados_historial (
  id INTEGER PRIMARY KEY,
  juego_id INTEGER NOT NULL REFERENCES juegos(id) ON DELETE CASCADE,
  evento_id INTEGER REFERENCES eventos(id) ON DELETE CASCADE,
  estado_json TEXT NOT NULL,
  motivo TEXT NOT NULL, fuente TEXT NOT NULL,
  creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- ───────────── Guion, apuntes, comerciales ─────────────
CREATE TABLE apuntes (
  id INTEGER PRIMARY KEY,
  juego_id INTEGER REFERENCES juegos(id) ON DELETE CASCADE,
  tipo TEXT NOT NULL DEFAULT 'nota',          -- nota | jugada | dato | regla | alerta
  titulo TEXT, texto TEXT NOT NULL,
  estado TEXT NOT NULL DEFAULT 'listo',       -- listo | al_aire | archivado
  publico INTEGER NOT NULL DEFAULT 0,         -- solo pasa a 1 cuando sale al aire
  fuente TEXT NOT NULL DEFAULT 'productor',
  creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE directrices (
  id INTEGER PRIMARY KEY,
  juego_id INTEGER REFERENCES juegos(id) ON DELETE CASCADE,
  texto TEXT NOT NULL,
  disparador TEXT NOT NULL DEFAULT 'corte',   -- corte | entrada | pausa | regreso
  literal INTEGER NOT NULL DEFAULT 0,
  estado TEXT NOT NULL DEFAULT 'pendiente',   -- pendiente | dicha | cancelada
  creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE comerciales (
  id INTEGER PRIMARY KEY,
  liga_id INTEGER REFERENCES ligas(id),
  patrocinador TEXT NOT NULL,
  texto TEXT NOT NULL,                        -- se lee LITERAL, la IA no lo cambia
  activo INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE comerciales_emitidos (
  id INTEGER PRIMARY KEY,
  comercial_id INTEGER NOT NULL REFERENCES comerciales(id) ON DELETE CASCADE,
  juego_id INTEGER REFERENCES juegos(id) ON DELETE CASCADE,
  creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE remates_usados (
  juego_id INTEGER NOT NULL REFERENCES juegos(id) ON DELETE CASCADE,
  tipo TEXT NOT NULL,
  huella TEXT NOT NULL,
  creado REAL NOT NULL,                       -- epoch; sirve de enfriamiento por tipo
  PRIMARY KEY (juego_id, huella)
);

-- ───────────── Reglamentos (RAG local con FTS5) ─────────────
CREATE TABLE reglamentos (
  id INTEGER PRIMARY KEY,
  liga_id INTEGER NOT NULL REFERENCES ligas(id) ON DELETE CASCADE,
  nombre TEXT NOT NULL,
  archivo TEXT NOT NULL,
  trozos INTEGER NOT NULL DEFAULT 0,
  creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE reglas_trozos (
  id INTEGER PRIMARY KEY,
  reglamento_id INTEGER NOT NULL REFERENCES reglamentos(id) ON DELETE CASCADE,
  articulo TEXT,                              -- tal como aparece: "Artículo 12", "Regla 5.09"
  titulo TEXT,
  texto TEXT NOT NULL,
  pagina INTEGER
);
CREATE VIRTUAL TABLE reglas_fts USING fts5 (articulo, titulo, texto, content='reglas_trozos', content_rowid='id',
  tokenize="unicode61 remove_diacritics 2");
CREATE TRIGGER reglas_ai AFTER INSERT ON reglas_trozos BEGIN
  INSERT INTO reglas_fts(rowid, articulo, titulo, texto) VALUES (new.id, new.articulo, new.titulo, new.texto); END;
CREATE TRIGGER reglas_ad AFTER DELETE ON reglas_trozos BEGIN
  INSERT INTO reglas_fts(reglas_fts, rowid, articulo, titulo, texto) VALUES ('delete', old.id, old.articulo, old.titulo, old.texto); END;

-- ───────────── Producción: audio, multiview, OBS ─────────────
CREATE TABLE perfiles_audio (
  id INTEGER PRIMARY KEY,
  nombre TEXT NOT NULL UNIQUE,
  aire_salida TEXT,                           -- bus 1: cable virtual hacia OBS
  intercom_salida TEXT,                       -- bus 2: audífonos del director
  director_entrada TEXT,                      -- bus 3: micrófono PTT
  humano_entrada TEXT,                        -- bus 4: co-narrador / invitado / ambiente
  retorno_invitado_salida TEXT,               -- mix-minus: todo menos su propia voz
  ajustes_json TEXT NOT NULL DEFAULT '{}',    -- ganancias, ducking, umbral VAD, eco
  activo INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE perfiles_multiview (
  id INTEGER PRIMARY KEY,
  nombre TEXT NOT NULL UNIQUE,
  modo TEXT NOT NULL DEFAULT 'obs_ws',        -- obs_ws | camara_virtual | monitor | ventana | archivo
  origen TEXT,                                -- escena, índice de cámara/monitor, título de ventana o ruta
  activo INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE zonas_multiview (
  id INTEGER PRIMARY KEY,
  perfil_id INTEGER NOT NULL REFERENCES perfiles_multiview(id) ON DELETE CASCADE,
  nombre TEXT NOT NULL,                       -- cam_general | cam_aire | zona_marcador_ocr | libre
  campo TEXT,                                 -- solo OCR: puntos.v, puntos.l, periodo, outs...
  x REAL NOT NULL, y REAL NOT NULL, w REAL NOT NULL, h REAL NOT NULL,  -- fracciones 0..1
  CHECK (x >= 0 AND y >= 0 AND w > 0 AND h > 0 AND x + w <= 1.0001 AND y + h <= 1.0001)
);

CREATE TABLE escenas_obs (
  nombre TEXT PRIMARY KEY,
  papel TEXT NOT NULL                         -- juego | comercial | grafico | pausa
);

CREATE TABLE alertas_camara (
  id INTEGER PRIMARY KEY,
  juego_id INTEGER REFERENCES juegos(id) ON DELETE CASCADE,
  zona TEXT NOT NULL, motivo TEXT NOT NULL,
  puntaje REAL, escena_aire TEXT, papel_aire TEXT,
  propuesta_json TEXT,
  resolucion TEXT NOT NULL DEFAULT 'pendiente', -- pendiente | confirmada | descartada
  creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- ───────────── Bitácoras y ajustes ─────────────
CREATE TABLE narracion_log (
  id INTEGER PRIMARY KEY,
  juego_id INTEGER REFERENCES juegos(id) ON DELETE CASCADE,
  canal TEXT NOT NULL,                        -- aire | intercom
  tipo TEXT NOT NULL, texto TEXT NOT NULL,
  origen TEXT NOT NULL,                       -- plantilla | ia | literal
  creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE correcciones_log (
  id INTEGER PRIMARY KEY,
  juego_id INTEGER REFERENCES juegos(id) ON DELETE CASCADE,
  texto TEXT NOT NULL, cambios_json TEXT NOT NULL, fuente TEXT NOT NULL,
  creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE ajustes (clave TEXT PRIMARY KEY, valor TEXT NOT NULL);
