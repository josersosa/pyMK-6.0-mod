"""Pruebas del troceado de comandos HCI (no necesita adaptador Bluetooth)."""

import unittest

import linux_hci as hci

AD = bytes(range(31))


class TestComandos(unittest.TestCase):
    def test_set_adv_params(self):
        cmd = hci.set_adv_params()
        # tipo de paquete, opcode 0x2006, longitud 15
        self.assertEqual(cmd[:4], bytes([0x01, 0x06, 0x20, 0x0F]))
        min_i, max_i = int.from_bytes(cmd[4:6], "little"), int.from_bytes(cmd[6:8], "little")
        self.assertEqual((min_i, max_i), (0x20, 0x30))
        self.assertEqual(cmd[8], hci.ADV_NONCONN_IND)   # no conectable
        self.assertEqual(cmd[9], 0x00)                  # direccion publica
        self.assertEqual(cmd[10], 0x00)                 # tipo de direccion del peer
        self.assertEqual(cmd[17], 0x07)                 # los 3 canales
        self.assertEqual(cmd[18], 0x00)                 # sin filtro
        self.assertEqual(len(cmd), 4 + 15)

    def test_set_adv_data(self):
        cmd = hci.set_adv_data(AD)
        self.assertEqual(cmd[:4], bytes([0x01, 0x08, 0x20, 0x20]))
        self.assertEqual(cmd[4], 31)
        self.assertEqual(cmd[5:], AD)
        self.assertEqual(len(cmd), 36)

    def test_set_adv_data_limite(self):
        with self.assertRaises(ValueError):
            hci.set_adv_data(bytes(32))

    def test_set_adv_enable(self):
        self.assertEqual(hci.set_adv_enable(True), bytes([0x01, 0x0A, 0x20, 0x01, 0x01]))
        self.assertEqual(hci.set_adv_enable(False), bytes([0x01, 0x0A, 0x20, 0x01, 0x00]))

    def test_reset(self):
        self.assertEqual(hci.reset(), bytes([0x01, 0x03, 0x0C, 0x00]))

    def test_filtro_hci_tiene_el_tamano_de_la_estructura(self):
        flt = hci._filter_all()
        # struct hci_ufilter mide 16 bytes: mascaras a 0xff y opcode a cero.
        self.assertEqual(len(flt), 16)
        self.assertEqual(flt[:12], b"\xff" * 12)
        self.assertEqual(flt[12:14], b"\x00\x00")
        self.assertEqual(flt[14:], b"\x00\x00")

    def test_intervalos_invalidos(self):
        with self.assertRaises(ValueError):
            hci.set_adv_params(0x10, 0x20)


class TestEventos(unittest.TestCase):
    def test_command_complete(self):
        ev = bytes.fromhex("04 0e 04 01 0a 20 00")
        self.assertEqual(hci._event_opcode_status(ev), (0x200A, 0))

    def test_command_status(self):
        ev = bytes.fromhex("04 0f 04 00 01 0a 20")
        self.assertEqual(hci._event_opcode_status(ev), (0x200A, 0))

    def test_command_status_con_error(self):
        ev = bytes.fromhex("04 0f 04 0c 01 0a 20")
        self.assertEqual(hci._event_opcode_status(ev), (0x200A, 0x0C))

    def test_evento_irrelevante(self):
        self.assertEqual(hci._event_opcode_status(bytes.fromhex("04 3e 0c 00")),
                         (None, None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
