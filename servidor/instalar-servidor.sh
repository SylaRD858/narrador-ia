#!/usr/bin/env bash
# Pone la página y el panel de ligas en un servidor Ubuntu que ya usa Caddy (por ejemplo, su máquina de Oracle).
# No toca las otras apps: usa su propio usuario, su carpeta, un puerto libre y un bloque aparte en Caddy.
#
#   sudo bash servidor/instalar-servidor.sh                       dirección gratis: ligas.IP.sslip.io
#   sudo bash servidor/instalar-servidor.sh ligas.sudominio.com   con su dominio
#   (repetir el comando actualiza el programa y conserva los datos y las claves)
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Córralo con sudo."; exit 1; }
ORIGEN="$(cd "$(dirname "$0")/.." && pwd)"
APP=/opt/narrador-ligas; DATOS=/var/lib/narrador-ligas; CONF=/etc/narrador-ligas.env; CADDY=/etc/caddy/Caddyfile; SVC=narrador-ligas
command -v caddy >/dev/null && [[ -f $CADDY ]] || { echo "No encuentro Caddy en este servidor. Este instalador lo necesita para el HTTPS."; exit 1; }

if [[ ! -f $CONF ]]; then
  PUERTO=8790; while (exec 3<>"/dev/tcp/127.0.0.1/$PUERTO") 2>/dev/null; do PUERTO=$((PUERTO + 1)); done
  CLAVE="$(head -c 32 /dev/urandom | base64 | tr -d '/+=\n' | head -c 40)"
else
  # shellcheck disable=SC1090
  . "$CONF"; CLAVE="$ESPEJO_CLAVE"
fi
DOMINIO="${1:-${DOMINIO:-}}"
if [[ -z "$DOMINIO" ]]; then
  IP="$(curl -fsS4 --max-time 8 https://api.ipify.org || true)"
  [[ "$IP" =~ ^[0-9.]+$ ]] || { echo "No pude averiguar la IP pública. Repita con la dirección: ... instalar-servidor.sh ligas.MI-IP-CON-GUIONES.sslip.io"; exit 1; }
  DOMINIO="ligas.${IP//./-}.sslip.io"
fi
[[ "$DOMINIO" =~ ^[a-z0-9.-]+$ ]] || { echo "Dirección no válida: $DOMINIO"; exit 1; }

echo "== Programa en $APP"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "Hace falta Python 3.10 o superior."; exit 1; }
python3 -c 'import ensurepip, venv' 2>/dev/null || { apt-get update -q; apt-get install -y -q python3-venv; }
id narrador-ligas &>/dev/null || useradd --system --home "$DATOS" --shell /usr/sbin/nologin narrador-ligas
install -d -o narrador-ligas -g narrador-ligas -m 750 "$DATOS"
install -d "$APP"
for d in narrador web db; do rm -rf "${APP:?}/$d"; cp -r "$ORIGEN/$d" "$APP/$d"; done
cp "$ORIGEN/requirements.txt" "$APP/"
[[ -x $APP/.venv/bin/python ]] || python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --disable-pip-version-check -r "$APP/requirements.txt"

umask 077
cat > "$CONF" <<EOF
NARRADOR_ROL=web
HOST=127.0.0.1
PUERTO=$PUERTO
DATOS_DIR=$DATOS
ESPEJO_CLAVE=$CLAVE
DOMINIO=$DOMINIO
TZ=America/Santo_Domingo
EOF
umask 022

cat > /etc/systemd/system/$SVC.service <<EOF
[Unit]
Description=Pagina y panel de ligas (Narrador IA)
After=network.target
[Service]
User=narrador-ligas
WorkingDirectory=$APP
EnvironmentFile=$CONF
ExecStart=$APP/.venv/bin/python -m narrador
Restart=always
RestartSec=3
MemoryMax=300M
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ReadWritePaths=$DATOS
[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/$SVC-copia.service <<EOF
[Unit]
Description=Copia diaria de las ligas
[Service]
Type=oneshot
User=narrador-ligas
ExecStart=$APP/.venv/bin/python -c "import sqlite3,time,pathlib as p; d=p.Path('$DATOS'); c=d/'copias'; c.mkdir(exist_ok=True); f=c/time.strftime('%%Y-%%m-%%d.db'); f.unlink(missing_ok=True); sqlite3.connect(d/'narrador.db').execute('VACUUM INTO ?',(str(f),)); [x.unlink() for x in sorted(c.glob('*.db'))[:-14]]"
EOF
cat > /etc/systemd/system/$SVC-copia.timer <<EOF
[Unit]
Description=Copia diaria de las ligas
[Timer]
OnCalendar=*-*-* 08:10:00
Persistent=true
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable -q $SVC $SVC-copia.timer
systemctl restart $SVC
systemctl start $SVC-copia.timer
for _ in $(seq 40); do curl -fsS "http://127.0.0.1:$PUERTO/salud" &>/dev/null && break; sleep 0.5; done
curl -fsS "http://127.0.0.1:$PUERTO/salud" >/dev/null || { echo "El programa no arrancó:"; journalctl -u $SVC -n 20 --no-pager; exit 1; }

echo "== HTTPS para $DOMINIO"
COPIA="$CADDY.antes-de-ligas.$(date +%s)"; cp "$CADDY" "$COPIA"
sed -i '/^# >>> narrador-ligas$/,/^# <<< narrador-ligas$/d' "$CADDY"
cat >> "$CADDY" <<EOF
# >>> narrador-ligas
$DOMINIO {
	encode gzip
	request_body {
		max_size 40MB
	}
	reverse_proxy 127.0.0.1:$PUERTO
}
# <<< narrador-ligas
EOF
if caddy validate --config "$CADDY" --adapter caddyfile &>/tmp/caddy-ligas.log && caddy reload --config "$CADDY" --adapter caddyfile &>>/tmp/caddy-ligas.log; then :; else
  cp "$COPIA" "$CADDY"; caddy reload --config "$CADDY" --adapter caddyfile &>/dev/null || true
  echo "Caddy no aceptó el cambio; lo dejé como estaba, sus otras páginas siguen igual. Detalle:"; tail -5 /tmp/caddy-ligas.log; exit 1
fi

echo; echo "LISTO"
echo "  Página : https://$DOMINIO"
echo "  Panel  : https://$DOMINIO/control"
HAY=$(runuser -u narrador-ligas -- "$APP/.venv/bin/python" -c "import sqlite3; print(sqlite3.connect('$DATOS/narrador.db').execute('SELECT COUNT(*) FROM usuarios').fetchone()[0])")
if [[ "$HAY" == 0 ]]; then
  (cd "$APP" && runuser -u narrador-ligas -- env NARRADOR_ROL=web DATOS_DIR="$DATOS" "$APP/.venv/bin/python" -m narrador usuario "${DUENO:-eucar}") | sed 's/^/  /'
  echo "  Clave de enlace para la PC (Conectar.bat): $CLAVE"
  echo; echo "Guarde la contraseña y la clave de enlace. No se vuelven a mostrar."
fi
