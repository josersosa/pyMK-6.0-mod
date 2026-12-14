"""Protocolo del receptor Mould King MK6.0 (6 canales, compatible Power Functions).

El receptor NO usa GATT: se controla emitiendo anuncios BLE (advertising)
no conectables con datos de fabricante 0xFFF0. Dentro de los datos de
fabricante viaja una trama compatible con el chip XN297L, con preambulo
0x71 0x0F 0x55, direccion RF C1..C5, CRC16 y dos pasadas de "whitening".

Todo lo de este modulo es Python puro (solo stdlib), sin dependencias.
La capa de radio (quien emite los anuncios) esta en otro modulo.

Referencias:
  - https://github.com/J0EK3R/bluetooth-protocols  (MouldKing/MK6.0.md)
  - https://github.com/J0EK3R/brickcontroller2-dissector
  - https://github.com/imurvai/brickcontroller2 (app original, MIT)

Verificado contra la captura real `real_android.pcapng` del repositorio
brickcontroller2-dissector y contra los vectores de MK6.0.md seccion 7.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# ---------------------------------------------------------------- constantes

MANUFACTURER_ID = 0xFFF0            # company ID del fabricante en el anuncio
SEED = bytes([0xC1, 0xC2, 0xC3, 0xC4, 0xC5])   # direccion RF del XN297L
HEADER = bytes([0x71, 0x0F, 0x55])             # preambulo XN297L
CTX1 = 0x3F                          # semilla del scrambler XN297L
CTX2 = 0x25                          # semilla del whitening BLE (canal 37)
HEADER_OFFSET = 15                   # bytes BLE que hay delante de la trama
PAYLOAD_LEN = 24                     # longitud del bloque de datos de fabricante

NEUTRAL = 0x80                       # canal parado
CONNECT_CMD = 0x6D                   # inicio de la trama de conexion
CONNECT_END = 0x92                   # fin de la trama de conexion
COMMAND_BASE = 0x61                  # inicio de trama del dispositivo 1
COMMAND_END_BASE = 0x9E              # fin de trama del dispositivo 1

CHANNELS = 6                         # puertos A..F
CHANNEL_NAMES = "ABCDEF"

# Estructura AD completa: flags + fabricante 0xFFF0. 31 bytes, el maximo legal.
ADV_FLAGS = bytes([0x02, 0x01, 0x06])
ADV_AD_HEADER = bytes([0x1B, 0xFF, 0xF0, 0xFF])   # longitud, tipo, company ID


# ---------------------------------------------------------------- utilidades

def rev8(b: int) -> int:
    """Invierte el orden de los bits de un byte (0b00000001 -> 0b10000000)."""
    return int(f"{b & 0xFF:08b}"[::-1], 2)


def rev16(w: int) -> int:
    """Invierte el orden de los bits de una palabra de 16 bits."""
    return int(f"{w & 0xFFFF:016b}"[::-1], 2)


def crc16(seed: bytes, data: bytes) -> int:
    """CRC-16/CCITT (polinomio 0x1021, inicio 0xFFFF) tal como lo usa el MK.

    La semilla (direccion RF) se procesa al reves y tal cual; los datos hacia
    adelante con cada byte invertido; el resultado se invierte y se niega.
    """
    crc = 0xFFFF
    for b in reversed(seed):
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    for b in data:
        crc ^= rev8(b) << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return rev16(crc) ^ 0xFFFF


def _lfsr_init(value: int) -> list[int]:
    return [1] + [(value >> s) & 1 for s in (5, 4, 3, 2, 1, 0)]


def _lfsr_next(ctx: list[int]) -> int:
    v3, v6 = ctx[3], ctx[6]
    ctx[3], ctx[2], ctx[1], ctx[0] = ctx[2], ctx[1], ctx[0], ctx[6]
    ctx[6], ctx[5] = ctx[5], ctx[4]
    ctx[4] = v3 ^ v6
    return ctx[0]


def whitening(buf: bytearray, start: int, length: int, value: int) -> None:
    """XORea buf[start:start+length] con el flujo del LFSR (bit menos significativo primero)."""
    ctx = _lfsr_init(value)
    for i in range(start, start + length):
        out = 0
        for bit in range(8):
            out |= (_lfsr_next(ctx) ^ ((buf[i] >> bit) & 1)) << bit
        buf[i] = out


# ---------------------------------------------------------------- codificacion

def encode_payload(telegram: bytes, padding: bytes | None = None) -> bytes:
    """Convierte una trama en claro (8 o 10 bytes) en los 24 bytes de fabricante.

    El resultado ya es lo que hay que poner detras del company ID 0xFFF0.
    """
    if len(telegram) not in (8, 10):
        raise ValueError("la trama debe tener 8 (conexion) o 10 (mando) bytes")

    buf = bytearray(HEADER_OFFSET)
    buf += bytes(rev8(b) for b in HEADER + SEED[::-1])
    buf += telegram
    crc = crc16(SEED, telegram)
    buf += bytes([crc & 0xFF, crc >> 8])

    # pasada 1: scrambler XN297L sobre direccion + trama + CRC (no el preambulo)
    whitening(buf, HEADER_OFFSET + len(HEADER), len(SEED) + len(telegram) + 2, CTX1)
    # pasada 2: whitening BLE del canal 37, precompensado sobre toda la PDU
    whitening(buf, 0, len(buf), CTX2)

    out = bytes(buf[HEADER_OFFSET:])
    if padding is not None:
        if len(padding) != PAYLOAD_LEN - len(out):
            raise ValueError("padding de longitud incorrecta")
        return out + padding
    return out + bytes(range(len(out) + 1, PAYLOAD_LEN + 1))


def decode_payload(payload: bytes) -> tuple[bytes, bytes]:
    """Inversa de encode_payload: devuelve (preambulo, trama en claro).

    Necesita saber si la trama es de 8 o 10 bytes; como la longitud del CRC
    depende de ello, se prueban las dos y se acepta la que cuadra el CRC.
    """
    raw = bytes(payload)
    for dlen in (10, 8):
        total = HEADER_OFFSET + len(HEADER) + len(SEED) + dlen + 2
        buf = bytearray(total)
        buf[HEADER_OFFSET:HEADER_OFFSET + min(len(raw), total - HEADER_OFFSET)] = raw[: total - HEADER_OFFSET]
        whitening(buf, 0, total, CTX2)
        whitening(buf, HEADER_OFFSET + len(HEADER), len(SEED) + dlen + 2, CTX1)
        telegram = bytes(buf[HEADER_OFFSET + len(HEADER) + len(SEED):HEADER_OFFSET + len(HEADER) + len(SEED) + dlen])
        got = int.from_bytes(buf[-2:], "little")
        if len(telegram) == dlen and crc16(SEED, telegram) == got:
            return bytes(buf[HEADER_OFFSET:HEADER_OFFSET + len(HEADER)]), telegram
    raise ValueError("el payload no es una trama Mould King valida")


def ad_structure(telegram: bytes) -> bytes:
    """Estructura AD completa (31 bytes) para el anuncio BLE.

    Se compone de flags + datos de fabricante 0xFFF0 con la trama codificada.
    Es exactamente lo que se le pasa al stack BLE como "advertising data".
    """
    return ADV_FLAGS + ADV_AD_HEADER + encode_payload(telegram)


# ---------------------------------------------------------------- tramas

def channel_byte(value: float) -> int:
    """Convierte -1.0 .. +1.0 al byte de canal (0x00 atras, 0x80 parado, 0xFF alante)."""
    value = max(-1.0, min(1.0, float(value)))
    if value < 0:
        return int(max(0x00, 0x80 - min(0x80, -value * 0x80)))
    if value > 0:
        return int(min(0xFF, 0x80 + min(0x80, value * 0x80)))
    return NEUTRAL


def connect_telegram(app_id: tuple[int, int]) -> bytes:
    """Trama de conexion: pasa el receptor a modo Bluetooth. Igual para los 3 slots."""
    return bytes([CONNECT_CMD, app_id[0], app_id[1], NEUTRAL, NEUTRAL, NEUTRAL, NEUTRAL, CONNECT_END])


def command_telegram(app_id: tuple[int, int], device: int, channels: list[float]) -> bytes:
    """Trama de mando de UN dispositivo (1..3) con los 6 canales A..F."""
    if device not in (1, 2, 3):
        raise ValueError("device debe ser 1, 2 o 3")
    if len(channels) != CHANNELS:
        raise ValueError("se esperan 6 valores de canal")
    start = COMMAND_BASE + (device - 1)
    end = 0xFF - start
    return bytes([start, app_id[0], app_id[1]] + [channel_byte(v) for v in channels] + [end])


# ---------------------------------------------------------------- estado

@dataclass
class MK6Hub:
    """Estado de un receptor MK6.0 y construccion de sus tramas.

    app_id:    identificador de 2 bytes que el receptor "aprende" en la
               primera trama de conexion que recibe. Usa siempre el mismo
               mientras el receptor este encendido (si no, hay que apagarlo
               y volver a encenderlo para que acepte uno nuevo).
    device:    slot del receptor, 1..3. Se elige con el boton del receptor
               (1 parpadeo = 1, 2 parpadeos = 2, 3 parpadeos = 3).
    """

    app_id: tuple[int, int] = (0x7B, 0xA7)
    device: int = 1
    values: list[float] = field(default_factory=lambda: [0.0] * CHANNELS)

    def __post_init__(self) -> None:
        if self.device not in (1, 2, 3):
            raise ValueError("device debe ser 1, 2 o 3")
        if len(self.values) != CHANNELS:
            raise ValueError("se esperan 6 valores de canal")

    # -- canales
    def set_channel(self, channel: int | str, value: float) -> None:
        """Fija un canal por indice (0..5) o letra ('A'..'F'), valor -1.0 .. +1.0."""
        idx = CHANNEL_NAMES.index(channel.upper()) if isinstance(channel, str) else int(channel)
        if not 0 <= idx < CHANNELS:
            raise ValueError("canal fuera de rango")
        self.values[idx] = max(-1.0, min(1.0, float(value)))

    def stop(self) -> None:
        self.values = [0.0] * CHANNELS

    # -- paquetes listos para emitir
    def connect_packet(self) -> bytes:
        """31 bytes de advertising data con la trama de conexion."""
        return ad_structure(connect_telegram(self.app_id))

    def command_packet(self) -> bytes:
        """31 bytes de advertising data con la trama de mando actual."""
        return ad_structure(command_telegram(self.app_id, self.device, self.values))

    def bytes_out(self) -> list[int]:
        return [channel_byte(v) for v in self.values]


# ---------------------------------------------------------------- autoprueba

if __name__ == "__main__":
    app = (0x7B, 0xA7)
    print("conexion :", encode_payload(connect_telegram(app)).hex(" "))
    print("dev1 neut:", encode_payload(command_telegram(app, 1, [0] * 6)).hex(" "))
    print("AD       :", ad_structure(connect_telegram(app)).hex(" "))
