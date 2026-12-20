---
name: mk6-live-test
description: "Use when running or debugging real Mould King MK6.0 BLE emission from the Radxa Rock 5T: hci0 preflight, BlueZ conflicts, safe --live execution, failsafe shutdown and P0-P2 bench checks."
---

# Pruebas reales del MK6.0 en Radxa Rock 5T

## Cuando usar

Usa esta skill antes de ejecutar `--live`, al diagnosticar que el receptor no
obedece, o al comprobar el adaptador Bluetooth de la Radxa. No la uses para
simple vista previa: para eso basta `python3 demo.py`.

## Requisitos del equipo

- Trabaja siempre desde `codigo/` del repositorio.
- Plataforma de referencia: Radxa Rock 5T con Debian 12 bookworm, Python 3.11,
  BlueZ 5.66 y adaptador USB Realtek en `hci0`.
- `python3`, `bluez`, `rfkill`, `hciconfig`, `btmgmt`, `btmon` y `bluetoothctl`
  deben existir. En este equipo ya estan instalados; no instales nada mas.
- `rfkill` vive en `/usr/sbin/rfkill`, fuera del PATH de un usuario normal.
- `--live` necesita root para abrir el socket HCI en crudo.
- El adaptador actual es `hci0` (USB Realtek, Bluetooth 5.2). Confirma antes de
  emitir: puede cambiar si se mueve el dongle.
- El receptor debe estar encendido despues del script, no antes, si se quiere
  que aprenda el `app_id`. Si dudo, apagalo y enciendelo de nuevo.
- Deja el robot en un banco, con ruedas en el aire o alimentacion desconectada
  de la traccion, hasta validar P2. Ten a mano el interruptor de alimentacion
  del receptor.

## Preflight sin radio

```bash
cd codigo
python3 -m unittest discover -p "test_*.py" -v
python3 demo.py
python3 robot_demo.py --duracion 2
```

Las 29 pruebas no tocan la radio. Si fallan, no sigas: el fallo esta en el
codec o en `motion.py`, no en el adaptador.

Comprueba el adaptador y el estado de BlueZ:

```bash
hciconfig -a
systemctl is-active bluetooth
/usr/sbin/rfkill list bluetooth
```

Si `hciconfig -a` no muestra `hci0`, revisa `dmesg | grep -i blue` y que el
dongle USB este bien conectado.

## Diagnostico HCI

```bash
sudo python3 linux_hci.py 0
```

Debe imprimir `OK: hci0 accesible y filtro HCI aceptado`. El filtro debe medir
16 bytes (`struct hci_ufilter`); si mide 32 en aarch64, el opcode queda en
`0xffff` y no llega ningun evento. Si falla:

- `Permission denied`: falta `sudo`.
- `no se puede usar hci0`: el indice no existe; prueba `--hci 1` o revisa la
  lista de adaptadores.
- `status 0x0c`: el controlador esta en un estado que rechaza el comando.
  Prueba un reset con `HCIAdvertiser.start(..., hard_reset=True)` o reinicia el
  adaptador con `sudo hciconfig hci0 reset`.

## Preparar la radio

BlueZ puede reescribir los parametros de advertising. Para una prueba de banco:

```bash
sudo systemctl stop bluetooth
sudo hciconfig hci0 up
```

No es obligatorio parar BlueZ, pero si el anuncio se corta solo, es la primera
causa. Al terminar, restaura el servicio:

```bash
sudo systemctl start bluetooth
```

## Ejecucion live segura

Para una primera prueba con un solo motor en A usa `prueba_conexion.py`. Emite
la conexion, espera 8 s a que enciendas el receptor y mueve A al 60 por ciento:

```bash
cd codigo
sudo python3 prueba_conexion.py
```

Si BlueZ interfiere o el controlador no contesta, usa `--parar-bluez`; el
script para `bluetooth.service`, sube `hci0` y lo restaura al terminar:

```bash
sudo python3 prueba_conexion.py --parar-bluez
```

Para el robot usa `robot_demo.py`: su `finally` pone los canales a cero y para
el anuncio incluso si lo interrumpes. Ejecuta siempre con timeout envolviendo a
Python, no solo a `sudo`:

```bash
cd codigo
sudo bash -c 'timeout --signal=INT --kill-after=2s 15s python3 robot_demo.py --live --hci 0 --duracion 8'
```

Para una comprobacion corta de un solo motor, `demo.py` tambien vale, pero no
lo dejes sin supervisar:

```bash
sudo bash -c 'timeout --signal=INT --kill-after=2s 10s python3 demo.py --live --hci 0'
```

Nunca lances `--live` sin timeout, sin el receptor a la vista y sin una forma
fisica de cortar la alimentacion.

## Si el receptor no obedece

| Sintoma | Causa probable | Accion |
|---|---|---|
| No se mueve nada | primera trama distinta de la conexion | apagar/encender receptor y ejecutar de nuevo |
| No se mueve nada | `app_id` aprendido por la app del movil | apagar/encender receptor |
| Se mueve y se para | el anuncio se corta | parar BlueZ, `sudo hciconfig hci0 up`, repetir |
| Se mueve a tirones | envios demasiado espaciados | usar `robot_demo.py` a 20 Hz |
| Solo obedece un slot | `--device` no coincide con el boton | elegir 1, 2 o 3 |

## Cierre

- Confirma que el script imprimio `Fin: canales a 0 y anuncio detenido.`
- Si paraste BlueZ, ejecuta `sudo systemctl start bluetooth`.
- Recuerda que el anuncio vive en el controlador: si matas el proceso sin
  `finally`, el adaptador puede seguir emitiendo el ultimo valor hasta que el
  receptor pierda la senal (failsafe de unos 2 s).
