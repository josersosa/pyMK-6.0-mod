"""Vectores de prueba del protocolo MK6.0.

Fuentes:
  * MK6.0.md (J0EK3R/bluetooth-protocols), seccion 7: tramas codificadas
    para AppId 7B A7 y sus CRC.
  * Captura real `real_android.pcapng` (J0EK3R/brickcontroller2-dissector):
    trama MK4.0/5.0 con AppId 78 5F y CRC correctos.

Ejecutar:  python3 test_mk6_protocol.py
"""

import unittest

import mk6_protocol as mk

APP = (0x7B, 0xA7)

# Captura real, datos de fabricante de una trama de conexion MK4.0/MK5.0
CAPTURE = bytes.fromhex(
    "6d b6 43 cf 7e 8f 47 11 48 65 a1 38 d1 7a 65 e6 a1 36 13 14 15 16 17 18"
)


class TestCrypto(unittest.TestCase):
    def test_crc_vectores_oficiales(self):
        self.assertEqual(mk.crc16(mk.SEED, bytes.fromhex("6d 7b a7 80 80 80 80 92")), 0x8AAE)
        self.assertEqual(mk.crc16(mk.SEED, bytes.fromhex("61 7b a7 80 80 80 80 80 80 9e")), 0x0959)
        self.assertEqual(mk.crc16(mk.SEED, bytes.fromhex("62 7b a7 80 80 80 80 80 80 9d")), 0x4FAB)
        self.assertEqual(mk.crc16(mk.SEED, bytes.fromhex("63 7b a7 80 80 80 80 80 80 9c")), 0x7205)

    def test_trama_conexion(self):
        got = mk.encode_payload(mk.connect_telegram(APP))
        want = bytes.fromhex(
            "6d b6 43 cf 7e 8f 47 11 88 66 59 38 d1 7a aa 26 49 5e 13 14 15 16 17 18"
        )
        self.assertEqual(got, want)

    def test_trama_mando_neutral_los_tres_slots(self):
        want = {
            1: "6d b6 43 cf 7e 8f 47 11 84 66 59 38 d1 7a aa 34 67 4a 55 bf 15 16 17 18",
            2: "6d b6 43 cf 7e 8f 47 11 87 66 59 38 d1 7a aa 34 67 49 a7 f9 15 16 17 18",
            3: "6d b6 43 cf 7e 8f 47 11 86 66 59 38 d1 7a aa 34 67 48 09 c4 15 16 17 18",
        }
        for device, hexstr in want.items():
            with self.subTest(device=device):
                got = mk.encode_payload(mk.command_telegram(APP, device, [0.0] * 6))
                self.assertEqual(got, bytes.fromhex(hexstr))

    def test_ida_y_vuelta_captura_real(self):
        header, telegram = mk.decode_payload(CAPTURE)
        # el preambulo viaja invertido bit a bit en la trama
        self.assertEqual(header, bytes(mk.rev8(b) for b in mk.HEADER))
        self.assertEqual(telegram, bytes.fromhex("ad 78 5f 80 80 80 4f 52"))
        # recodificar produce exactamente lo capturado, CRC incluido
        rebuilt = mk.ad_structure(telegram)[7:]  # quita flags + company id
        self.assertEqual(rebuilt, CAPTURE)


class TestTramas(unittest.TestCase):
    def test_conversion_de_canales(self):
        casos = {1.0: 0xFF, 0.5: 0xC0, 0.25: 0xA0, 0.0: 0x80, -0.5: 0x40, -1.0: 0x00}
        for valor, byte in casos.items():
            with self.subTest(valor=valor):
                self.assertEqual(mk.channel_byte(valor), byte)

    def test_mapa_ejemplos_documentados(self):
        # 61 7B A7 FF 80 80 80 80 80 9E  ->  A a tope, resto parado
        telegram = mk.command_telegram(APP, 1, [1.0, 0, 0, 0, 0, 0])
        self.assertEqual(telegram.hex(" "), "61 7b a7 ff 80 80 80 80 80 9e")
        # 63 7B A7 00 00 00 00 00 00 9C  ->  todas al reves a tope
        telegram = mk.command_telegram(APP, 3, [-1.0] * 6)
        self.assertEqual(telegram.hex(" "), "63 7b a7 00 00 00 00 00 00 9c")

    def test_estructura_ad_completa(self):
        ad = mk.ad_structure(mk.connect_telegram(APP))
        self.assertEqual(len(ad), 31)
        self.assertEqual(ad[:7].hex(" "), "02 01 06 1b ff f0 ff")
        self.assertEqual(ad[7:].hex(" "),
                         "6d b6 43 cf 7e 8f 47 11 88 66 59 38 d1 7a aa 26 49 5e 13 14 15 16 17 18")
        self.assertLessEqual(len(ad), 31, "el anuncio no puede pasar de 31 bytes")

    def test_hub_estado(self):
        hub = mk.MK6Hub(app_id=APP, device=2)
        hub.set_channel("A", 0.5)
        hub.set_channel(5, -0.5)
        self.assertEqual(hub.bytes_out(), [0xC0, 0x80, 0x80, 0x80, 0x80, 0x40])
        self.assertEqual(hub.command_packet(), mk.ad_structure(
            mk.command_telegram(APP, 2, [0.5, 0, 0, 0, 0, -0.5])))
        hub.stop()
        self.assertEqual(hub.bytes_out(), [0x80] * 6)


if __name__ == "__main__":
    unittest.main(verbosity=2)
