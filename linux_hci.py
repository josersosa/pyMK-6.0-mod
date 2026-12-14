"""Emisor de anuncios BLE en Linux usando HCI en crudo (solo stdlib).

Funciona con cualquier adaptador que soporte LE advertising: el Bluetooth
integrado de una Raspberry Pi, un dongle USB, o el de una Radxa.

Estado: el troceado de los comandos HCI y la estructura del filtro estan
cubiertos por pruebas. Los comandos de advertising se han probado en un
adaptador USB Realtek hci0 de una Radxa Rock 5T; falta validar la recepcion del
receptor MK6.0 en el banco.

Requisitos:
  * adaptador BLE libre (no vale uno ocupado por otra aplicacion)
  * root, los sockets HCI en crudo lo necesitan
  * BlueZ. Conviene parar el servicio para que no reescriba los parametros
    de advertising mientras emitimos:

        sudo systemctl stop bluetooth
        sudo hciconfig hci0 up        (o: sudo btmgmt power on)
        sudo python3 demo.py --live

    Si prefieres no parar BlueZ, normalmente tambien funciona; solo hay riesgo
    de que bluetoothd reinicie el anuncio al encender el adaptador.

Como funciona: el receptor solo escucha anuncios, asi que basta con fijar los
datos de advertising una vez y dejar el anuncio encendido. El controlador
repite el paquete cada 20 o 30 ms, que es lo que mantiene vivo el enlace (el
receptor se para solo si deja de recibir, alrededor de 2 s).
"""

from __future__ import annotations

import glob
import os
import socket
import struct

AF_BLUETOOTH = getattr(socket, "AF_BLUETOOTH", 31)
BTPROTO_HCI = getattr(socket, "BTPROTO_HCI", 1)
SOL_HCI = getattr(socket, "SOL_HCI", 0)
HCI_FILTER = 2

PKT_COMMAND = 0x01
PKT_EVENT = 0x04
EVT_COMMAND_COMPLETE = 0x0E
EVT_COMMAND_STATUS = 0x0F

OCF_RESET = 0x0003
OCF_SET_ADV_PARAMS = 0x0006
OCF_SET_ADV_DATA = 0x0008
OCF_SET_ADV_ENABLE = 0x000A

ADV_NONCONN_IND = 0x03
ADV_INTERVAL_MIN = 0x20   # 32 x 0.625 ms = 20 ms
ADV_INTERVAL_MAX = 0x30   # 48 x 0.625 ms = 30 ms


def _filter_all() -> bytes:
    """struct hci_ufilter de 16 bytes que acepta todos los eventos.

    El kernel copia exactamente 16 bytes: type_mask (4), event_mask[2] (8),
    opcode (2) y dos de relleno. No uses unsigned long aqui: en aarch64
    ocuparia 32 bytes y el opcode se leeria como 0xffff, filtrando todo.
    """
    return struct.pack("<IIIH2x", 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0x0000)


def _cmd(opcode: int, params: bytes) -> bytes:
    return bytes([PKT_COMMAND]) + struct.pack("<H", opcode) + bytes([len(params)]) + params


def _event_opcode_status(ev: bytes) -> tuple[int | None, int | None]:
    """Devuelve (opcode, status) de Command Complete o Command Status.

    Los dos eventos colocan el opcode y el status en sitios distintos; algunos
    controladores responden a LE Set Advertising Enable con Command Status en
    vez de Command Complete.
    """
    if len(ev) < 3 or ev[0] != PKT_EVENT:
        return None, None
    if ev[1] == EVT_COMMAND_COMPLETE and len(ev) >= 7:
        return struct.unpack("<H", ev[4:6])[0], ev[6]
    if ev[1] == EVT_COMMAND_STATUS and len(ev) >= 7:
        return struct.unpack("<H", ev[5:7])[0], ev[3]
    return None, None


def reset() -> bytes:
    """HCI Reset: deja el controlador en estado conocido. Corta lo que hubiera."""
    return _cmd(0x0C03, b"")


def set_adv_params(interval_min: int = ADV_INTERVAL_MIN,
                   interval_max: int = ADV_INTERVAL_MAX,
                   adv_type: int = ADV_NONCONN_IND) -> bytes:
    """LE Set Advertising Parameters: no conectable, direccion publica, 3 canales."""
    if not 0x20 <= interval_min <= interval_max <= 0x4000:
        raise ValueError("intervalos fuera de rango (0x20..0x4000)")
    params = struct.pack("<HH", interval_min, interval_max)
    params += bytes([adv_type, 0x00])          # tipo de anuncio, direccion publica
    params += bytes([0x00])                     # tipo de direccion del peer
    params += bytes(6)                          # direccion del peer (no se usa)
    params += bytes([0x07])                     # canales 37, 38, 39
    params += bytes([0x00])                     # sin filtrado
    return _cmd(0x2000 | OCF_SET_ADV_PARAMS, params)


def set_adv_data(ad: bytes) -> bytes:
    """LE Set Advertising Data: maximo 31 bytes."""
    if len(ad) > 31:
        raise ValueError("los datos de advertising no pueden pasar de 31 bytes")
    return _cmd(0x2000 | OCF_SET_ADV_DATA, bytes([len(ad)]) + bytes(ad))


def set_adv_enable(enable: bool) -> bytes:
    return _cmd(0x2000 | OCF_SET_ADV_ENABLE, bytes([1 if enable else 0]))


def adapters() -> list[str]:
    """Adaptadores que ve el kernel, por ejemplo ['hci0', 'hci1']."""
    return sorted(os.path.basename(p) for p in glob.glob("/sys/class/bluetooth/hci*"))


class HCIAdvertiser:
    """Fija los datos de advertising y los mantiene emitidos hasta stop().

    Uso:
        adv = HCIAdvertiser(0)          # hci0
        adv.start(packet_31_bytes)
        ...
        adv.update(packet_31_bytes)     # cambia canales sin cortar el anuncio
        adv.stop()
    """

    def __init__(self, dev_id: int = 0) -> None:
        self.dev_id = dev_id
        self._sock: socket.socket | None = None
        self._enabled = False

    # -- infraestructura
    def _open(self) -> socket.socket:
        if not hasattr(socket, "AF_BLUETOOTH"):
            raise RuntimeError("este Python no soporta AF_BLUETOOTH (falta soporte de Bluetooth)")
        try:
            sock = socket.socket(AF_BLUETOOTH, socket.SOCK_RAW, BTPROTO_HCI)
        except PermissionError as exc:
            raise PermissionError("hacen falta permisos de root para abrir el socket HCI") from exc
        try:
            sock.bind((self.dev_id,))
        except OSError as exc:
            sock.close()
            raise OSError(
                f"no se puede usar hci{self.dev_id} ({exc}). Adaptadores vistos: "
                f"{', '.join(adapters()) or 'ninguno'}"
            ) from exc
        sock.setsockopt(SOL_HCI, HCI_FILTER, _filter_all())
        sock.settimeout(2.0)
        return sock

    def _send(self, cmd: bytes, ignorar_error: bool = False) -> None:
        assert self._sock is not None
        self._sock.send(cmd)
        opcode = struct.unpack("<H", cmd[1:3])[0]
        while True:
            try:
                ev = self._sock.recv(260)
            except socket.timeout as exc:
                raise TimeoutError(f"el controlador no contesto al comando 0x{opcode:04x}") from exc
            ev_opcode, status = _event_opcode_status(ev)
            if ev_opcode == opcode:
                if status != 0 and not ignorar_error:
                    raise OSError(f"el controlador rechazo el comando 0x{opcode:04x} "
                                  f"(status 0x{status:02x})")
                return

    # -- API
    def start(self, ad: bytes, hard_reset: bool = False) -> None:
        if self._sock is None:
            self._sock = self._open()
        if hard_reset:
            self._send(reset())
        # por si el controlador ya estaba anunciando algo
        self._send(set_adv_enable(False), ignorar_error=True)
        self._send(set_adv_params())
        self._send(set_adv_data(ad))
        self._send(set_adv_enable(True))
        self._enabled = True

    def update(self, ad: bytes) -> None:
        """Cambia los datos emitidos (el anuncio sigue activo)."""
        if not self._enabled:
            raise RuntimeError("el anuncio no esta activo, llama antes a start()")
        self._send(set_adv_data(ad))

    def stop(self) -> None:
        if self._sock is None:
            return
        try:
            if self._enabled:
                self._send(set_adv_enable(False), ignorar_error=True)
        finally:
            self._sock.close()
            self._sock = None
            self._enabled = False

    def __enter__(self) -> "HCIAdvertiser":
        return self

    def __exit__(self, *exc) -> None:
        self.stop()


def diagnose(dev_id: int = 0) -> bool:
    """Comprueba si se puede emitir por el adaptador indicado y lo explica."""
    print(f"Adaptadores vistos: {', '.join(adapters()) or 'ninguno'}")
    if not hasattr(socket, "AF_BLUETOOTH"):
        print("ERROR: este Python no tiene soporte de Bluetooth.")
        return False
    try:
        sock = socket.socket(AF_BLUETOOTH, socket.SOCK_RAW, BTPROTO_HCI)
    except PermissionError:
        print("ERROR: sin permisos. Prueba con sudo.")
        return False
    except OSError as exc:
        print(f"ERROR al abrir el socket HCI: {exc}")
        return False
    try:
        sock.bind((dev_id,))
        sock.setsockopt(SOL_HCI, HCI_FILTER, _filter_all())
        print(f"OK: hci{dev_id} accesible y filtro HCI aceptado ({len(_filter_all())} bytes).")
        return True
    except OSError as exc:
        print(f"ERROR al usar hci{dev_id}: {exc}")
        return False
    finally:
        sock.close()


if __name__ == "__main__":
    import sys
    dev = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    raise SystemExit(0 if diagnose(dev) else 1)
