#!/usr/bin/env python3
"""Ejemplo de control de un receptor Mould King MK6.0 desde Python.

Sin argumentos solo enseña los paquetes que se emitirian (no toca la radio).
Con --live emite de verdad (Linux, requiere root y adaptador BLE).

    python3 demo.py                  # vista previa de los paquetes
    sudo python3 demo.py --live      # control real de un receptor
    sudo python3 demo.py --live --device 2 --app-id 7BA7

Secuencia: conexion, avance 1 s, giro, parada y fin del anuncio.
"""

from __future__ import annotations

import argparse
import time

import mk6_protocol as mk


def parse_app_id(text: str) -> tuple[int, int]:
    raw = bytes.fromhex(text.replace(" ", "").replace(":", ""))
    if len(raw) != 2:
        raise argparse.ArgumentTypeError("el app id son 2 bytes, por ejemplo 7BA7")
    return raw[0], raw[1]


def show(titulo: str, hub: mk.MK6Hub, packet: bytes) -> None:
    print(f"{titulo:<22} canales={' '.join(f'{b:02x}' for b in hub.bytes_out())}")
    print(f"{'':<22} advertising={packet.hex(' ')}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live", action="store_true", help="emitir de verdad (Linux, root)")
    parser.add_argument("--device", type=int, default=1, choices=(1, 2, 3),
                        help="slot del receptor, se elige con su boton (por defecto 1)")
    parser.add_argument("--app-id", type=parse_app_id, default=(0x7B, 0xA7),
                        help="identificador de 2 bytes en hexadecimal (por defecto 7BA7)")
    parser.add_argument("--hci", type=int, default=0, help="indice del adaptador, hciN (por defecto 0)")
    args = parser.parse_args()

    hub = mk.MK6Hub(app_id=args.app_id, device=args.device)

    connect = hub.connect_packet()
    show("conexion", hub, connect)

    hub.set_channel("A", 1.0)                       # puerto A a tope hacia delante
    hub.set_channel("B", -0.6)                      # puerto B al 60 por ciento atras
    avance = hub.command_packet()
    show("avance", hub, avance)

    hub.set_channel("A", -1.0)                      # giro: A atras, B alante
    hub.set_channel("B", 1.0)
    giro = hub.command_packet()
    show("giro", hub, giro)

    hub.stop()
    parada = hub.command_packet()
    show("parada", hub, parada)

    if not args.live:
        print("\nModo vista previa: no se ha emitido nada. Usa --live para controlar el receptor.")
        return 0

    from linux_hci import HCIAdvertiser

    print(f"\nEmitiendo por hci{args.hci} ... (Ctrl+C para cortar)")
    with HCIAdvertiser(args.hci) as adv:
        # la trama de conexion tiene que llegar con el receptor recien encendido
        adv.start(connect)
        time.sleep(1.5)
        adv.update(avance)
        time.sleep(1.0)
        adv.update(giro)
        time.sleep(1.0)
        adv.update(parada)
        time.sleep(0.5)
    print("Anuncio detenido.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
