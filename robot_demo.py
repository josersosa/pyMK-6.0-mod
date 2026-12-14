#!/usr/bin/env python3
"""Robot de orugas con el MK6.0: bucle de control a 20 Hz con rampas.

Este es el esqueleto que recomiendo para robotica: un unico bucle que
calcula los canales, los suaviza y actualiza el anuncio. Sirve igual para un
joystick, para una camara o para un plan de trayectoria, solo cambia de donde
salen el gas y el giro.

    python3 robot_demo.py                 # sin radio, enseña lo que haria
    sudo python3 robot_demo.py --live     # emite de verdad
"""

from __future__ import annotations

import argparse
import time

import mk6_protocol as mk
import motion


def trayectoria(t: float) -> tuple[float, float]:
    """Guion de ejemplo: avanza, gira a la derecha, gira sobre si mismo y para."""
    if t < 2.0:
        return 0.8, 0.0
    if t < 4.0:
        return 0.6, 0.5
    if t < 5.0:
        return 0.0, 1.0
    return 0.0, 0.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--hci", type=int, default=0)
    parser.add_argument("--device", type=int, default=1, choices=(1, 2, 3))
    parser.add_argument("--duracion", type=float, default=6.0)
    parser.add_argument("--hz", type=float, default=20.0)
    args = parser.parse_args()

    hub = mk.MK6Hub(app_id=(0x7B, 0xA7), device=args.device)
    drive = motion.Drive(motion.Ramp(rate=2.0), motion.Ramp(rate=3.0))

    adv = None
    if args.live:
        from linux_hci import HCIAdvertiser
        adv = HCIAdvertiser(args.hci)
        adv.start(hub.connect_packet())
        time.sleep(1.0)          # margen para que el receptor entre en modo Bluetooth

    periodo = 1.0 / args.hz
    inicio = time.monotonic()
    siguiente = inicio
    ultimo_envio = 0.0

    try:
        while True:
            t = time.monotonic() - inicio
            if t > args.duracion:
                break

            gas, giro = trayectoria(t)
            izquierda, derecha = drive.step(gas, giro, periodo)

            hub.values[0] = izquierda      # A: oruga izquierda
            hub.values[1] = derecha        # B: oruga derecha
            hub.values[2] = 0.0            # C: libre
            hub.values[3] = 0.0            # D: libre
            hub.values[4] = 0.0            # E: libre
            hub.values[5] = 0.0            # F: libre

            # 10 envios por segundo bastan, no hace falta saturar el aire
            if adv is not None and t - ultimo_envio >= 0.1:
                adv.update(hub.command_packet())
                ultimo_envio = t
            elif adv is None and t - ultimo_envio >= 0.5:
                print(f"t={t:4.1f} A={hub.bytes_out()[0]:02x} B={hub.bytes_out()[1]:02x}")
                ultimo_envio = t

            siguiente += periodo
            time.sleep(max(0.0, siguiente - time.monotonic()))
    finally:
        if adv is not None:
            hub.stop()
            adv.update(hub.command_packet())
            time.sleep(0.3)
            adv.stop()
        print("Fin: canales a 0 y anuncio detenido.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
