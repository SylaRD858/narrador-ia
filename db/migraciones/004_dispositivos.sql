-- PCs de transmisión que entraron con la cuenta del dueño. Cada una tiene su propia llave y se puede quitar.
CREATE TABLE dispositivos (
  id INTEGER PRIMARY KEY,
  usuario_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
  nombre TEXT NOT NULL,
  llave_hash TEXT NOT NULL UNIQUE,
  creado TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  UNIQUE (usuario_id, nombre)
);
