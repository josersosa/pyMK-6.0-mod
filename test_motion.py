"""Pruebas de las utilidades de movimiento (no necesitan radio)."""

import unittest

import motion


class TestCurvas(unittest.TestCase):
    def test_clamp(self):
        self.assertEqual(motion.clamp(1.5), 1.0)
        self.assertEqual(motion.clamp(-3.0), -1.0)
        self.assertEqual(motion.clamp(0.3), 0.3)

    def test_zona_muerta(self):
        self.assertEqual(motion.apply_deadband(0.04, 0.1), 0.0)
        self.assertEqual(motion.apply_deadband(-0.04, 0.1), 0.0)
        self.assertEqual(motion.apply_deadband(0.5, 0.1), 0.5)
        self.assertEqual(motion.apply_deadband(0.03, 0.0), 0.03)

    def test_expo(self):
        self.assertEqual(motion.apply_expo(0.0, 0.7), 0.0)
        self.assertAlmostEqual(motion.apply_expo(1.0, 0.7), 1.0)
        self.assertAlmostEqual(motion.apply_expo(-1.0, 0.7), -1.0)
        # con expo el centro se vuelve mas suave y la respuesta es simetrica
        self.assertLess(motion.apply_expo(0.3, 0.6), 0.3)
        self.assertAlmostEqual(motion.apply_expo(0.4, 0.6), -motion.apply_expo(-0.4, 0.6))

    def test_mezcla_orugas(self):
        self.assertEqual(motion.mixer_skid(1.0, 0.0), (1.0, 1.0))
        self.assertEqual(motion.mixer_skid(0.0, 1.0), (1.0, -1.0))
        self.assertEqual(motion.mixer_skid(1.0, 1.0), (1.0, 0.0))
        self.assertEqual(motion.mixer_skid(-1.0, 0.0), (-1.0, -1.0))
        izquierda, derecha = motion.mixer_skid(0.8, 0.5)
        self.assertEqual(izquierda, 1.0)             # satura
        self.assertAlmostEqual(derecha, 0.3)

    def test_mezcla_direccion(self):
        motor, direccion, giro = motion.mixer_ackermann(1.0, 0.5)
        self.assertEqual((motor, direccion, giro), (1.0, 0.5, 0.5))
        # a poca velocidad la direccion se exagera para poder girar
        _, direccion, _ = motion.mixer_ackermann(0.2, 0.2)
        self.assertGreater(direccion, 0.2)
        # parado, la rueda vuelve al centro
        self.assertEqual(motion.mixer_ackermann(0.0, 0.7)[1], 0.0)


class TestRamp(unittest.TestCase):
    def test_limite_de_aceleracion(self):
        r = motion.Ramp(rate=2.0)
        self.assertAlmostEqual(r.update(1.0, 0.1), 0.2)
        self.assertAlmostEqual(r.update(1.0, 0.1), 0.4)
        # llega y no se pasa
        ultimo = r.value
        for _ in range(10):
            ultimo = r.update(1.0, 0.1)
        self.assertAlmostEqual(ultimo, 1.0)

    def test_frenada_y_dt_cero(self):
        r = motion.Ramp(1.0, rate=4.0)
        self.assertAlmostEqual(r.update(0.0, 0.1), 0.6)
        self.assertAlmostEqual(r.update(0.0, 0.0), 0.6)

    def test_snap(self):
        r = motion.Ramp()
        self.assertEqual(r.snap(5.0), 1.0)
        self.assertEqual(r.value, 1.0)

    def test_suavizado_de_seis_canales(self):
        salida = motion.smooth_channels([0.0] * 6, [1.0] * 6, 0.1, rate=1.0)
        self.assertEqual(salida, [0.1] * 6)
        with self.assertRaises(ValueError):
            motion.smooth_channels([0.0] * 6, [1.0] * 5, 0.1)


class TestDrive(unittest.TestCase):
    def test_avance_progresivo(self):
        drive = motion.Drive(motion.Ramp(rate=5.0), motion.Ramp(rate=5.0))
        izquierda, derecha = drive.step(1.0, 0.0, 0.1)
        self.assertAlmostEqual(izquierda, 0.5)
        self.assertAlmostEqual(derecha, 0.5)
        # el giro tambien se suaviza: entra poco a poco, no de golpe
        izquierda, derecha = drive.step(1.0, 1.0, 0.1)
        self.assertAlmostEqual(izquierda, 1.0)
        self.assertAlmostEqual(derecha, 0.5)
        # y sigue subiendo hasta el giro completo
        for _ in range(10):
            izquierda, derecha = drive.step(1.0, 1.0, 0.1)
        self.assertAlmostEqual(izquierda, 1.0)
        self.assertAlmostEqual(derecha, 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
