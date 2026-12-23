-- Panel en internet: cuentas y sincronización con la PC de transmisión.
CREATE TABLE usuarios (
  id INTEGER PRIMARY KEY,
  usuario TEXT NOT NULL UNIQUE COLLATE NOCASE,
  nombre TEXT NOT NULL,
  clave_hash TEXT NOT NULL,
  rol TEXT NOT NULL CHECK (rol IN ('dueno','liga')),   -- dueno: todo; liga: solo las ligas asignadas
  activo INTEGER NOT NULL DEFAULT 1,
  sello INTEGER NOT NULL DEFAULT 0,                    -- sube al cambiar la contraseña: cierra las sesiones abiertas
  creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE usuario_ligas (
  usuario_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
  liga_id INTEGER NOT NULL REFERENCES ligas(id) ON DELETE CASCADE,
  PRIMARY KEY (usuario_id, liga_id)
);
-- En la PC: juegos con cambios que el servidor todavía no recibió. Mientras estén aquí, la PC manda.
CREATE TABLE juegos_pendientes (
  juego_id INTEGER PRIMARY KEY REFERENCES juegos(id) ON DELETE CASCADE,
  version INTEGER NOT NULL DEFAULT 1
);
