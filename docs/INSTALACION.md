# Instalación y conexión con OBS

## 1. Antes de empezar

- Windows 10/11 de 64 bits u macOS 12 o superior. OBS 28 o superior.
- Con 16 GB de RAM y una RTX 3050 alcanza para OBS, la voz y la transcripción `small`.
- Clave gratis de Gemini: aistudio.google.com → *Get API key*. En el nivel gratis, Google puede usar lo enviado para mejorar sus productos; no mande información delicada.

## 2. Instalar

`Instalar.bat` hace esto: busca o instala Python, prepara el programa, ofrece la transcripción, ofrece el monitor virtual y abre el asistente. Puede repetirlo sin perder datos.

Si algo falla: `.venv\Scripts\python -m narrador revisar` dice qué falta.

## 3. Audio

Panel → **Audio**:

| Bus | Elija |
|---|---|
| 1. Aire | Directo a OBS |
| 2. Intercom privado | Sus audífonos |
| 3. Micrófono del director | El suyo |
| 4. Co-narrador o ambiente | El micrófono de su compañero |
| Retorno del invitado | Los audífonos de él, si tiene salida aparte |

**Guardar y activar**, luego **Voz** en cada bus. La prueba del intercom debe oírse solo en sus audífonos y no mover ningún medidor de OBS.

En OBS:
1. Conecte OBS en **Ojo y OBS** y toque **Poner la voz en OBS**. Agrega una fuente de navegador invisible en sus escenas; no hace falta ningún cable virtual.
2. El micrófono de su compañero, como otra fuente.
3. En *Propiedades avanzadas de audio*, la voz de la IA con *Monitorización desactivada*.
4. **No agregue «Captura de salida de audio» de sus audífonos** ni el *Audio de escritorio* si sus audífonos son el dispositivo predeterminado de Windows: por ahí sí se colaría el intercom. Revíselo en *Ajustes → Audio*. Es el único camino que este programa no puede bloquear.

## 4. OBS y el ojo

1. OBS → *Herramientas → Ajustes del servidor WebSocket* → activar y copiar la contraseña. Péguela en `Asistente.bat`.
2. Arme una escena **Multiview** con la cámara general, la del aire y, si quiere, el marcador.
3. En las propiedades de cada cámara, apague *Desactivar cuando no se muestre*. Si no, se congela cuando esa escena no está al aire.
4. Panel → **Ojo y OBS** → modo *Directo de OBS* → escena Multiview → **Guardar**.
5. Agregue *Cámara general* y arrastre el cuadro sobre esa imagen. Guarde de nuevo.
6. En **Escenas de OBS** marque cuáles son comerciales, gráficos o pausa.
7. **Agregar marcador y apuntes** crea las dos fuentes en la escena que está al aire.

### Verlo como un monitor

Si quiere el *Proyector de escena → monitor*, acepte el monitor virtual en el instalador. OBS lo muestra con el nombre que le pone el controlador (suele llevar *VDD*), no como «Ojos de la IA». En Mac, una app como BetterDisplay crea pantallas virtuales. Desde el panel, modo *Monitor*, puede abrir el proyector con un botón. Tenga presente que el ratón puede irse a esa pantalla invisible.

### Leer el marcador de la imagen

Agregue una zona *Número del marcador* por cada número y diga cuál es. Encierre solo los dígitos. Active *Leer el marcador* en Ajustes. Un ajuste a mano manda por dos minutos sobre la lectura.

## 5. Voz

En el panel, sección **Voz**, puede oír todas las voces, poner otra distinta para los anuncios y ajustar ritmo y tono.

- **edge** (por defecto): voces multilingües (Andrew, Brian, Ava, Emma), que suenan más naturales, y dominicanas (Emilio, Ramona). Gratis. Usa un servicio de Microsoft por una vía no oficial: puede cambiar o cortarse, y conviene revisar sus condiciones antes de uso comercial.
- **piper** (respaldo local): baje una voz en español (`.onnx` y `.onnx.json`) y ponga la ruta en `PIPER_MODELO` del archivo `.env`. Entra sola si falla la otra. Hágalo antes de su primera transmisión de verdad.

La primera vez que use la transcripción se descarga el modelo. Hágalo con internet, antes del juego.

## 6. Panel en el teléfono

`Asistente.bat` → responda que sí a la pregunta de la misma red. Entre a `http://IP-DE-LA-PC:8787/control`. Permita el puerto en el Firewall solo para redes privadas.

## 7. Página y panel en internet

En un servidor Ubuntu con Caddy (su máquina de Oracle), con la carpeta del programa copiada allá:

```
sudo bash servidor/instalar-servidor.sh
```

Sin dominio usa una dirección gratis `ligas.SU-IP.sslip.io` con HTTPS. Cuando compre el dominio, apúntelo a esa IP y repita el comando con él: `... instalar-servidor.sh ligas.sudominio.com`. Luego ponga `SERVIDOR=` y `ESPEJO_URL=` con la dirección nueva en el `.env` de la PC.

**Conectar la PC:** abra el programa y entre con la cuenta del dueño. Si la PC ya tenía ligas, pregunta qué hacer con ellas y guarda una copia. Después la misma cuenta sirve también sin internet. Las PCs conectadas se ven y se quitan en el panel, en **Usuarios**.

**Quién manda en qué**
- Ligas, equipos, jugadores, reglamentos y calendario viven en internet. Si los cambia en el panel de la PC, el cambio va a internet y vuelve; por eso necesita conexión.
- El juego que se transmite vive en la PC: marcador, jugadas y alineación funcionan sin internet y suben al volver.
- Un juego que no se transmitió se cierra desde Calendario → el juego → *Poner resultado*.

**Contraseña olvidada**, en el servidor:

```
sudo -u narrador-ligas env NARRADOR_ROL=web DATOS_DIR=/var/lib/narrador-ligas sh -c 'cd /opt/narrador-ligas && .venv/bin/python -m narrador usuario eucar'
```

Hay una copia diaria de la base en `/var/lib/narrador-ligas/copias` (14 días).

Con Docker en vez de Caddy: `ESPEJO_CLAVE=una-clave-larga docker compose up -d --build` y luego `docker compose exec web python -m narrador usuario eucar`.

## Antes de cada juego

- [ ] Prueba de voz en Aire (OBS la mide) e Intercom (OBS no la mide).
- [ ] El ojo muestra imagen y OBS dice «Al aire: juego».
- [ ] Alineación, lanzadores y árbitros cargados.
- [ ] Una jugada de ensayo y `/deshacer`.
