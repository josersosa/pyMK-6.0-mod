"""Utilidades de movimiento para robotica sobre el MK6.0.

Todo es logica pura, sin radio y sin dependencias, para poder probarla y
reutilizarla con cualquier transporte (HCI, ESP32, simulador).

Convenio de ejes: los valores de canal van de -1.0 (atras a tope) a +1.0
(adelante a tope), con 0.0 parado.
"""

from __future__ import annotations

from dataclasses import dataclass, field


def clamp(value: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return lo if value < lo else hi if value > hi else value


def apply_deadband(value: float, deadband: float = 0.0) -> float:
    """Anula los valores pequenos, util con joysticks que no vuelven a cero."""
    if deadband <= 0:
        return value
    return 0.0 if abs(value) < abs(deadband) else value


def apply_expo(value: float, expo: float = 0.0) -> float:
    """Curva de respuesta: expo 0 es lineal, 1 es muy suave cerca del centro."""
    expo = clamp(expo, 0.0, 1.0)
    if expo == 0.0:
        return value
    exponente = 1.0 + 2.0 * expo
    return (1.0 - expo) * value + expo * (abs(value) ** exponente) * (1.0 if value >= 0 else -1.0)


def mixer_skid(throttle: float, steer: float) -> tuple[float, float]:
    """Mezcla gas y direccion para un robot de orugas o de ruedas tipo tanque.

    (1, 0) avanza recto, (0, 1) gira sobre si mismo, (1, 1) avanza girando
    con la oruga derecha parada, y en general satura a -1..+1.
    """
    return clamp(throttle + steer), clamp(throttle - steer)


def mixer_ackermann(throttle: float, steer: float, giro_minimo: float = 0.35) -> tuple[float, float, float]:
    """Mezcla gas y direccion para un coche con rueda de direccion.

    Devuelve (motor, direccion, giro). El motor va siempre hacia delante
    segun el gas; la direccion se mueve entre -1 y +1 y el radio de giro
    minimo evita que la rueda interior se quede clavada.
    """
    motor = clamp(throttle)
    if abs(motor) < 1e-9:
        direccion = 0.0
    else:
        direccion = clamp(steer / max(abs(motor), giro_minimo), -1.0, 1.0)
    return motor, direccion, clamp(steer)


@dataclass
class Ramp:
    """Valor que persigue un objetivo con una velocidad maxima (unidades por segundo).

    Sirve para arrancar y frenar sin golpes, que es lo que rompe engranajes.
    """

    value: float = 0.0
    rate: float = 2.5          # por defecto, de 0 a tope en 0.4 s

    def update(self, target: float, dt: float) -> float:
        if dt <= 0:
            return self.value
        paso = abs(self.rate) * dt
        delta = clamp(target, -1.0, 1.0) - self.value
        if abs(delta) <= paso:
            self.value = clamp(target)
        else:
            self.value += paso if delta > 0 else -paso
        return self.value

    def snap(self, target: float) -> float:
        self.value = clamp(target)
        return self.value


def smooth_channels(current: list[float], targets: list[float], dt: float,
                    rate: float = 2.5) -> list[float]:
    """Aplica un limite de aceleracion a los seis canales a la vez."""
    if len(current) != len(targets):
        raise ValueError("las listas de canales deben tener la misma longitud")
    return [Ramp(value, rate).update(target, dt) for value, target in zip(current, targets)]


@dataclass
class Drive:
    """Estado de conduccion de un robot de dos motores (orugas o tanque).

    Uso con el MK6.0: los canales A y B son las dos orugas, los demas quedan
    para herramientas (brazo, pinza, luces).
    """

    throttle: Ramp = field(default_factory=Ramp)
    steer: Ramp = field(default_factory=Ramp)

    def step(self, throttle: float, steer: float, dt: float) -> tuple[float, float]:
        gas = self.throttle.update(clamp(throttle), dt)
        giro = self.steer.update(clamp(steer), dt)
        return mixer_skid(gas, giro)
