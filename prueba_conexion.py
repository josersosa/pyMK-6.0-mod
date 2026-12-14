#!/usr/bin/env python3
"""Prueba basica de conexion del MK6.0 y movimiento secuencial de A a F.

Uso:
    sudo python3 prueba_conexion.py
    sudo python3 prueba_conexion.py --parar-bluez
    sudo python3 prueba_conexion.py --device 2 --valor 0.8
    sudo python3 prueba_conexion.py --hci 1 --conexion-espera 10

El script emite primero la trama de conexion y espera a que enciendas el
receptor. Despues mueve cada puerto A..F primero en un sentido y luego en el
contrario, dejando el resto en punto muerto, y termina con todos parados. No
usa GATT ni emparejamiento: solo anuncia por BLE.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import time

import mk6_protocol as mk
from linux_hci import HCIAdvertiser, adapters


def parse_app_id(text: str) -> tuple[int, int]:
    raw = bytes.fromhex(text.replace(" ", "").replace(":", ""))
    if len(raw) != 2:
        raise argparse.ArgumentTypeError("el app id son 2 bytes, por ejemplo 7BA7")
    return raw[0], raw[1]


def mantener(adv: HCIAdvertiser, hub: mk.MK6Hub, segundos: float) -> None:
    """Reemite el mando mientras dura el movimiento para evitar el failsafe."""
    fin = time.monotonic() + segundos
    while True:
        adv.update(hub.command_packet())
        restante = fin - time.monotonic()
        if restante <= 0:
            break
        time.sleep(min(0.4, restante))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hci", type=int, default=0,
                        help="indice del adaptador, hciN (por defecto 0)")
    parser.add_argument("--device", type=int, default=1, choices=(1, 2, 3),
                        help="slot del receptor (por defecto 1)")
    parser.add_argument("--app-id", type=parse_app_id, default=(0x7B, 0xA7),
                        help="identificador de 2 bytes en hexadecimal (por defecto 7BA7)")
    parser.add_argument("--valor", type=float, default=0.6,
                        help="intensidad de cada canal, 0.1 .. 1.0 (por defecto 0.6); "
                             "se prueba en ambos sentidos")
    parser.add_argument("--conexion-espera", type=float, default=8.0,
                        help="segundos para encender el receptor (por defecto 8)")
    parser.add_argument("--duracion", type=float, default=2.0,
                        help="segundos por sentido de cada canal (por defecto 2)")
    parser.add_argument("--hard-reset", action="store_true",
                        help="resetear el controlador antes de anunciar")
    parser.add_argument("--parar-bluez", action="store_true",
                        help="parar bluetooth.service durante la prueba y restaurarlo al final")
    args = parser.parse_args()

    if os.geteuid() != 0:
        print("ERROR: ejecuta el script con sudo.")
        return 1
    if not 0 < abs(args.valor) <= 1:
        print("ERROR: --valor debe estar entre -1.0 y +1.0, y no ser 0.")
        return 1

    print(f"Adaptadores vistos: {', '.join(adapters()) or 'ninguno'}")
    if not adapters():
        print("ERROR: no hay adaptadores Bluetooth visibles.")
        return 1
    if not args.parar_bluez and subprocess.run(
            ["systemctl", "is-active", "--quiet", "bluetooth"], check=False).returncode == 0:
        print("AVISO: bluetooth.service esta activo. Si falla, usa --parar-bluez.")

    hub = mk.MK6Hub(app_id=args.app_id, device=args.device)
    adv = HCIAdvertiser(args.hci)
    bluez_parado = False

    try:
        if args.parar_bluez:
            print("Parando bluetooth.service para liberar el adaptador...")
            bluez_parado = subprocess.run(
                ["systemctl", "stop", "bluetooth"], check=False).returncode == 0
            subprocess.run(["hciconfig", f"hci{args.hci}", "up"], check=False)
            time.sleep(0.5)

        adv.start(hub.connect_packet(), hard_reset=args.hard_reset)
        print(f"Conexion emitida por hci{args.hci}, receptor en el slot {args.device}.")
        print(f"Enciende AHORA la bateria/receptor. Tienes {args.conexion_espera:g} segundos.")
        time.sleep(args.conexion_espera)

        valor = abs(args.valor)
        for puerto in mk.CHANNEL_NAMES:
            for sentido in (valor, -valor):
                hub.stop()
                hub.set_channel(puerto, sentido)
                print(f"Puerto {puerto} a {sentido:+.2f} durante "
                      f"{args.duracion:g} segundos.")
                mantener(adv, hub, args.duracion)
                hub.stop()
                adv.update(hub.command_packet())
                print(f"Puerto {puerto} en punto muerto.")
                time.sleep(0.4)
    except KeyboardInterrupt:
        print("\nInterrumpido por el usuario.")
    except Exception as exc:
        print(f"ERROR: {exc}")
        return 1
    finally:
        hub.stop()
        try:
            adv.update(hub.command_packet())
            print("Todos los canales en punto muerto.")
            time.sleep(0.5)
        except Exception:
            pass
        try:
            adv.stop()
        except Exception:
            pass
        print("Anuncio detenido.")
        if bluez_parado:
            print("Restaurando bluetooth.service...")
            subprocess.run(["systemctl", "start", "bluetooth"], check=False)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
