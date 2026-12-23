# Solo la página pública (NARRADOR_ROL=web). El audio y OBS viven en la PC de transmisión, no en un contenedor.
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY narrador narrador
COPY web web
COPY db db
RUN useradd -m app && mkdir /datos && chown app /datos
USER app
ENV NARRADOR_ROL=web HOST=0.0.0.0 PUERTO=8787 DATOS_DIR=/datos TZ=AST4
VOLUME /datos
EXPOSE 8787
CMD ["python", "-m", "narrador"]
