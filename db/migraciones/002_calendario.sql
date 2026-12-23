-- Calendario de la liga. Los logos y fotos se guardan como archivos en datos/imagenes; aquí solo va su dirección.
ALTER TABLE juegos ADD COLUMN hora TEXT;                -- HH:MM
ALTER TABLE juegos ADD COLUMN jornada INTEGER;
ALTER TABLE ligas ADD COLUMN calendario_json TEXT NOT NULL DEFAULT '{}';  -- última configuración: días, horas, canchas
CREATE INDEX ix_juegos_fecha ON juegos (fecha, hora);
