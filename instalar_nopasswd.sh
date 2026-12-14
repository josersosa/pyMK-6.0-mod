#!/bin/sh
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: ejecuta este instalador con sudo." >&2
    exit 1
fi

usuario=${SUDO_USER:-radxa}
aqui=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
python=/usr/bin/python3
destino=/etc/sudoers.d/mk6
temporal=$(mktemp)

cat > "$temporal" <<EOF
$usuario ALL=(root) NOPASSWD: $python $aqui/prueba_conexion.py
$usuario ALL=(root) NOPASSWD: $python $aqui/prueba_conexion.py *
$usuario ALL=(root) NOPASSWD: $python $aqui/robot_demo.py
$usuario ALL=(root) NOPASSWD: $python $aqui/robot_demo.py *
$usuario ALL=(root) NOPASSWD: $python $aqui/demo.py
$usuario ALL=(root) NOPASSWD: $python $aqui/demo.py *
$usuario ALL=(root) NOPASSWD: $python $aqui/linux_hci.py
$usuario ALL=(root) NOPASSWD: $python $aqui/linux_hci.py *
EOF

chmod 0440 "$temporal"
/usr/sbin/visudo -cf "$temporal"
install -m 0440 -o root -g root "$temporal" "$destino"
rm -f "$temporal"

echo "Instalado $destino para el usuario $usuario."
echo "Prueba: sudo -n $python $aqui/prueba_conexion.py --help"
echo "Aviso: el usuario puede editar esos scripts y ejecutarlos como root."
