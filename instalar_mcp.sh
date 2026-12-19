#!/bin/sh
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: ejecuta este instalador con sudo." >&2
    exit 1
fi

no_firewall=0
no_start=0
for arg in "$@"; do
    case "$arg" in
        --no-firewall) no_firewall=1 ;;
        --no-start) no_start=1 ;;
        --help|-h)
            echo "Uso: sudo bash instalar_mcp.sh [--no-firewall] [--no-start]"
            echo "Instala el servicio systemd mk6-mcp y, si hay LAN y ufw, limita el puerto al rango local."
            exit 0
            ;;
        *)
            echo "ERROR: opcion desconocida: $arg" >&2
            exit 2
            ;;
    esac
done

aqui=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
python=/usr/bin/python3
destino=/etc/systemd/system/mk6-mcp.service
if [ -f "$aqui/../.env" ]; then
    env_file=$(CDPATH= cd -- "$aqui/.." && pwd)/.env
elif [ -f "$aqui/.env" ]; then
    env_file="$aqui/.env"
else
    echo "ERROR: no existe .env en $aqui/.. ni en $aqui." >&2
    echo "Crea .env con MK6_MCP_TOKEN=... (ver .env.example)." >&2
    exit 1
fi
if ! grep -q '^MK6_MCP_TOKEN=.' "$env_file"; then
    echo "ERROR: $env_file no define MK6_MCP_TOKEN." >&2
    exit 1
fi
if grep -q '^MK6_MCP_TOKEN=cambia-este-token' "$env_file"; then
    echo "ERROR: sustituye el token de ejemplo en $env_file por uno real." >&2
    exit 1
fi

puerto=$(grep -E '^MK6_MCP_PORT=' "$env_file" | tail -n 1 | cut -d= -f2- | tr -d '"'"'"' ')
[ -n "$puerto" ] || puerto=8765
host=$(grep -E '^MK6_MCP_HOST=' "$env_file" | tail -n 1 | cut -d= -f2- | tr -d '"'"'"' ')
[ -n "$host" ] || host=127.0.0.1

temporal=$(mktemp)
cat > "$temporal" <<EOF
[Unit]
Description=Servidor MCP para el receptor Mould King MK6.0
After=bluetooth.target
Wants=bluetooth.target

[Service]
Type=simple
User=root
WorkingDirectory=$aqui
ExecStart=$python $aqui/mk6_mcp.py --transport http --env-file $env_file
Restart=on-failure
RestartSec=2
TimeoutStopSec=5
KillSignal=SIGTERM

[Install]
WantedBy=multi-user.target
EOF

install -m 0644 -o root -g root "$temporal" "$destino"
rm -f "$temporal"
systemctl daemon-reload

if [ "$host" = "127.0.0.1" ] || [ "$host" = "localhost" ] || [ "$host" = "::1" ]; then
    echo "Aviso: MK6_MCP_HOST=$host es solo local; no se abre firewall."
else
    if [ "$no_firewall" -eq 0 ] && command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q '^Status: active'; then
        red_local=$(ip -o -4 addr show scope global 2>/dev/null | awk '{print $4}' | head -n 1 | cut -d. -f1-3)
        if [ -n "$red_local" ]; then
            ufw allow from "${red_local}.0/24" to any port "$puerto" proto tcp >/dev/null
            echo "Firewall: ufw permite ${red_local}.0/24 al puerto $puerto/tcp."
        else
            echo "Aviso: no se detecto la red local; abre el puerto $puerto/tcp solo para tu LAN."
        fi
    else
        echo "Aviso: revisa el firewall y permite el puerto $puerto/tcp solo desde tu LAN."
    fi
fi

if [ "$no_start" -eq 0 ]; then
    systemctl enable --now mk6-mcp.service
    systemctl --no-pager --full status mk6-mcp.service || true
else
    echo "Servicio instalado sin arrancar. Usa: sudo systemctl enable --now mk6-mcp"
fi
echo "Logs: journalctl -u mk6-mcp -f"
echo "El token no se imprime; esta en $env_file."
