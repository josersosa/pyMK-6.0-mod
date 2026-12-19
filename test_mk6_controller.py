"""Pruebas del controlador MK6.0 con emisor simulado (sin radio)."""

import threading
import time
import unittest

import mk6_controller as ctrl
import mk6_protocol as mk


class FakeAdvertiser:
    def __init__(self):
        self.events = []
        self.active = False
        self.fail_on_update = None
        self.lock = threading.Lock()

    def start(self, ad, hard_reset=False):
        with self.lock:
            self.events.append(("start", bytes(ad), hard_reset))
            self.active = True

    def update(self, ad):
        if self.fail_on_update:
            raise RuntimeError(self.fail_on_update)
        with self.lock:
            if not self.active:
                raise RuntimeError("el anuncio no esta activo")
            self.events.append(("update", bytes(ad)))

    def stop(self):
        with self.lock:
            self.events.append(("stop",))
            self.active = False

    def updates(self):
        with self.lock:
            return [event[1] for event in self.events if event[0] == "update"]


def channel_bytes(ad):
    _, telegram = mk.decode_payload(ad[7:])
    return list(telegram[3:9])


class ControllerBase(unittest.TestCase):
    def make(self, **kwargs):
        fake = FakeAdvertiser()
        params = {
            "app_id": (0x7B, 0xA7),
            "idle_release_s": 0,
            "update_hz": 50,
            "advertiser_factory": lambda: fake,
        }
        params.update(kwargs)
        controller = ctrl.MK6Controller(**params)
        self.addCleanup(controller.close)
        return controller, fake


class TestEstado(ControllerBase):
    def test_inicial_desarmado(self):
        controller, _ = self.make()
        state = controller.status()
        self.assertFalse(state["armed"])
        self.assertFalse(state["connected"])
        self.assertFalse(state["advertising"])
        self.assertEqual(state["slot"], 1)
        self.assertEqual(state["bytes"], [0x80] * 6)
        self.assertEqual(state["app_id"], "7ba7")

    def test_arm_y_disarm(self):
        controller, _ = self.make()
        self.assertTrue(controller.arm(slot=2)["armed"])
        self.assertEqual(controller.status()["slot"], 2)
        state = controller.disarm()
        self.assertFalse(state["armed"])
        self.assertFalse(state["advertising"])

    def test_auto_release_por_inactividad(self):
        controller, _ = self.make(idle_release_s=0.06)
        controller.arm()
        limite = time.monotonic() + 1.5
        while time.monotonic() < limite:
            if not controller.status()["armed"]:
                break
            time.sleep(0.02)
        state = controller.status()
        self.assertFalse(state["armed"])
        self.assertIn("inactividad", state["reason"])

    def test_arm_rechaza_slot_invalido(self):
        controller, _ = self.make()
        with self.assertRaises(ctrl.ControllerError):
            controller.arm(slot=4)


class TestConexion(ControllerBase):
    def test_connect_requiere_arm(self):
        controller, _ = self.make()
        with self.assertRaises(ctrl.ControllerError):
            controller.connect()

    def test_connect_emite_conexion_y_luego_neutral(self):
        controller, fake = self.make()
        controller.arm(slot=2)
        state = controller.connect(wait_s=0)
        self.assertTrue(state["connected"])
        self.assertTrue(state["advertising"])
        self.assertEqual(fake.events[0][0], "start")
        self.assertEqual(fake.events[0][1], controller._hub.connect_packet())
        last = fake.updates()[-1]
        self.assertEqual(channel_bytes(last), [0x80] * 6)
        _, telegram = mk.decode_payload(last[7:])
        self.assertEqual(telegram[0], 0x62)

    def test_no_se_puede_cambiar_slot_conectado(self):
        controller, _ = self.make()
        controller.arm(slot=1)
        controller.connect()
        with self.assertRaises(ctrl.ControllerError):
            controller.connect(slot=2)
        controller.disarm()
        self.assertEqual(controller.arm(slot=2)["slot"], 2)

    def test_disarm_actualiza_neutral_y_para_anuncio(self):
        controller, fake = self.make()
        controller.arm()
        controller.connect()
        controller.disarm()
        self.assertEqual(fake.events[-2][0], "update")
        self.assertEqual(channel_bytes(fake.events[-2][1]), [0x80] * 6)
        self.assertEqual(fake.events[-1][0], "stop")
        self.assertFalse(fake.active)


class TestMovimiento(ControllerBase):
    def test_move_requiere_armado_y_conexion(self):
        controller, _ = self.make()
        with self.assertRaises(ctrl.ControllerError):
            controller.move({"A": 0.5}, duration_ms=100)
        controller.arm()
        with self.assertRaises(ctrl.ControllerError):
            controller.move({"A": 0.5}, duration_ms=100)

    def test_move_con_rampa_termina_neutral(self):
        controller, fake = self.make()
        controller.arm()
        controller.connect()
        antes = len(fake.updates())
        state = controller.move({"A": 1.0, "C": -0.5}, duration_ms=220, ramp=True)
        updates = fake.updates()[antes:]
        self.assertTrue(updates)
        self.assertEqual(channel_bytes(updates[-1]), [0x80] * 6)
        self.assertTrue(any(channel_bytes(ad)[0] > 0x80 for ad in updates))
        self.assertEqual(state["bytes"], [0x80] * 6)
        self.assertFalse(state["busy"])
        self.assertFalse(state["interrupted"])

    def test_move_sin_rampa_aplica_valor(self):
        controller, fake = self.make()
        controller.arm()
        controller.connect()
        antes = len(fake.updates())
        controller.move({"B": -0.5}, duration_ms=100, ramp=False)
        updates = fake.updates()[antes:]
        self.assertTrue(any(channel_bytes(ad)[1] == 0x40 for ad in updates))
        self.assertEqual(channel_bytes(updates[-1]), [0x80] * 6)

    def test_move_validaciones(self):
        controller, _ = self.make(max_duration_ms=1000)
        controller.arm()
        controller.connect()
        for kwargs in (
            {"duration_ms": 40},
            {"duration_ms": 1001},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ctrl.ControllerError):
                    controller.move({"A": 0.5}, **kwargs)
        with self.assertRaises(ctrl.ControllerError):
            controller.move({}, duration_ms=100)
        with self.assertRaises(ctrl.ControllerError):
            controller.move({"G": 0.5}, duration_ms=100)
        with self.assertRaises(ctrl.ControllerError):
            controller.move({"A": 1.5}, duration_ms=100)
        self.assertFalse(controller.status()["busy"])

    def test_drive_mezcla_orugas_en_a_y_b(self):
        controller, fake = self.make()
        controller.arm()
        controller.connect()
        antes = len(fake.updates())
        state = controller.drive(1.0, 0.0, duration_ms=100, ramp=False)
        updates = fake.updates()[antes:]
        self.assertTrue(any(channel_bytes(ad)[:2] == [0xFF, 0xFF] for ad in updates))
        self.assertEqual(state["throttle"], 1.0)
        self.assertEqual(state["bytes"], [0x80] * 6)

    def test_busy_y_stop_preempta(self):
        controller, fake = self.make()
        controller.arm()
        controller.connect()
        result = {}

        def ejecutar():
            try:
                result["state"] = controller.move({"A": 1.0}, duration_ms=3000, ramp=False)
            except Exception as exc:
                result["error"] = exc

        hilo = threading.Thread(target=ejecutar)
        hilo.start()
        limite = time.monotonic() + 1.0
        while not controller.status()["busy"] and time.monotonic() < limite:
            time.sleep(0.01)
        self.assertTrue(controller.status()["busy"])
        with self.assertRaises(ctrl.ControllerError):
            controller.move({"B": 1.0}, duration_ms=100)
        inicio = time.monotonic()
        state = controller.stop()
        transcurrido = time.monotonic() - inicio
        hilo.join(timeout=1.0)
        self.assertLess(transcurrido, 1.0)
        self.assertFalse(hilo.is_alive())
        self.assertEqual(channel_bytes(fake.updates()[-1]), [0x80] * 6)
        self.assertEqual(state["bytes"], [0x80] * 6)
        self.assertTrue(result["state"]["interrupted"])
        self.assertFalse(controller.status()["busy"])

    def test_error_de_radio_libera_busy(self):
        controller, fake = self.make()
        controller.arm()
        controller.connect()
        fake.fail_on_update = "fallo simulado"
        with self.assertRaises(ctrl.ControllerError):
            controller.move({"A": 0.5}, duration_ms=100)
        self.assertFalse(controller.status()["busy"])
        self.assertIn("fallo simulado", controller.status()["last_error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
