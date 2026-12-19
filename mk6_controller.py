"""Controlador de estado y movimiento para el receptor Mould King MK6.0.

Envuelve mk6_protocol, motion y el emisor HCI. Un unico controlador es dueno
de la radio: serializa los anuncios, aplica rampas y plazos maximos, y
garantiza que cada movimiento termina con los seis canales a cero.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Callable, Protocol

import mk6_protocol as mk
import motion


class Advertiser(Protocol):
    def start(self, ad: bytes, hard_reset: bool = False) -> None: ...
    def update(self, ad: bytes) -> None: ...
    def stop(self) -> None: ...


class SimulatedAdvertiser:
    """Emisor falso para --sim y pruebas: guarda paquetes sin tocar la radio."""

    def __init__(self) -> None:
        self.active = False
        self.packets: list[bytes] = []

    def start(self, ad: bytes, hard_reset: bool = False) -> None:
        self.active = True
        self.packets.append(bytes(ad))

    def update(self, ad: bytes) -> None:
        if not self.active:
            raise RuntimeError("el anuncio no esta activo")
        self.packets.append(bytes(ad))

    def stop(self) -> None:
        self.active = False


class ControllerError(Exception):
    """Error de estado o de parametros que el servidor MCP devuelve al cliente."""


def _parse_app_id(app_id: tuple[int, int] | str) -> tuple[int, int]:
    if isinstance(app_id, str):
        raw = bytes.fromhex(app_id.replace(" ", "").replace(":", ""))
        if len(raw) != 2:
            raise ValueError("el app id debe tener 2 bytes, por ejemplo 7BA7")
        return raw[0], raw[1]
    values = tuple(int(b) for b in app_id)
    if len(values) != 2 or not all(0 <= b <= 0xFF for b in values):
        raise ValueError("el app id debe tener 2 bytes, por ejemplo 7BA7")
    return values[0], values[1]


class MK6Controller:
    """Estado y operaciones de un receptor MK6.0 sobre un adaptador HCI.

    La sesion empieza desarmada. mk6_arm habilita el control, mk6_connect
    emite la trama de conexion, y cualquier movimiento se ejecuta con un plazo
    acotado que termina siempre en punto muerto. Si no hay actividad durante
    idle_release_s segundos, se para el anuncio y se desarma automaticamente.
    """

    def __init__(
        self,
        *,
        hci: int = 0,
        device: int = 1,
        app_id: tuple[int, int] | str = (0x7B, 0xA7),
        max_duration_ms: int = 5000,
        default_duration_ms: int = 500,
        idle_release_s: float = 120.0,
        update_hz: float = 20.0,
        hard_reset: bool = False,
        simulated: bool = False,
        advertiser_factory: Callable[[], Advertiser] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if device not in (1, 2, 3):
            raise ValueError("device debe ser 1, 2 o 3")
        if max_duration_ms <= 0:
            raise ValueError("max_duration_ms debe ser positivo")
        if not 0 < default_duration_ms <= max_duration_ms:
            raise ValueError("default_duration_ms debe estar entre 1 y max_duration_ms")
        if idle_release_s < 0:
            raise ValueError("idle_release_s no puede ser negativo")
        if update_hz <= 0:
            raise ValueError("update_hz debe ser positivo")

        self.hci = int(hci)
        self.max_duration_ms = int(max_duration_ms)
        self.default_duration_ms = int(default_duration_ms)
        self.idle_release_s = float(idle_release_s)
        self.update_hz = float(update_hz)
        self.hard_reset = bool(hard_reset)
        self.simulated = bool(simulated)
        self._app_id = _parse_app_id(app_id)
        self._clock = clock
        self._hub = mk.MK6Hub(app_id=self._app_id, device=int(device))

        if advertiser_factory is None:
            if self.simulated:
                advertiser_factory = SimulatedAdvertiser
            else:
                from linux_hci import HCIAdvertiser

                advertiser_factory = lambda: HCIAdvertiser(self.hci)
        self._advertiser_factory = advertiser_factory
        self._advertiser: Advertiser | None = None

        self._lock = threading.RLock()
        self._radio_lock = threading.RLock()
        self._armed = False
        self._connected = False
        self._advertising = False
        self._busy = False
        self._cancel = threading.Event()
        self._last_activity = self._clock()
        self._last_error: str | None = None
        self._reason = "desarmado"
        self._move_thread: threading.Thread | None = None
        self._closing = threading.Event()
        self._lease_stop = threading.Event()
        self._lease_thread = threading.Thread(
            target=self._lease_loop, name="mk6-proteccion-inactividad", daemon=True
        )
        self._lease_thread.start()

    # -- utilidades internas -------------------------------------------------

    def _touch(self) -> None:
        self._last_activity = self._clock()

    def _fail(self, message: str) -> ControllerError:
        with self._lock:
            self._last_error = message
        return ControllerError(message)

    @staticmethod
    def _check_slot(slot: int) -> int:
        if isinstance(slot, bool) or not isinstance(slot, int) or slot not in (1, 2, 3):
            raise ControllerError("el slot debe ser 1, 2 o 3")
        return slot

    @staticmethod
    def _check_number(value: float, name: str, lo: float, hi: float) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ControllerError(f"{name} debe ser un numero") from exc
        if not math.isfinite(number) or not lo <= number <= hi:
            raise ControllerError(f"{name} debe estar entre {lo:g} y {hi:g}")
        return number

    def _check_duration(self, duration_ms: int | float | None) -> int:
        if duration_ms is None:
            duration = self.default_duration_ms
        else:
            try:
                duration = int(duration_ms)
            except (TypeError, ValueError) as exc:
                raise ControllerError("duration_ms debe ser un entero") from exc
        if duration < 50 or duration > self.max_duration_ms:
            raise ControllerError(
                f"duration_ms debe estar entre 50 y {self.max_duration_ms}"
            )
        return duration

    def _parse_channels(self, channels: dict) -> list[float]:
        if not isinstance(channels, dict) or not channels:
            raise ControllerError("channels debe ser un objeto con al menos un canal A..F")
        targets = [0.0] * mk.CHANNELS
        for key, value in channels.items():
            name = str(key).strip().upper()
            if name not in mk.CHANNEL_NAMES:
                raise ControllerError(f"canal desconocido: {key!r}; usa A..F")
            idx = mk.CHANNEL_NAMES.index(name)
            targets[idx] = self._check_number(value, f"canal {name}", -1.0, 1.0)
        return targets

    def _status_locked(self) -> dict:
        now = self._clock()
        idle_remaining = None
        if self._armed and self.idle_release_s > 0:
            idle_remaining = max(0.0, self.idle_release_s - (now - self._last_activity))
        try:
            from linux_hci import adapters

            seen_adapters = adapters()
        except Exception:
            seen_adapters = []
        return {
            "ok": True,
            "simulated": self.simulated,
            "armed": self._armed,
            "connected": self._connected,
            "advertising": self._advertising,
            "busy": self._busy,
            "hci": self.hci,
            "adapters": seen_adapters,
            "slot": self._hub.device,
            "app_id": f"{self._app_id[0]:02x}{self._app_id[1]:02x}",
            "channels": {
                name: round(value, 4)
                for name, value in zip(mk.CHANNEL_NAMES, self._hub.values)
            },
            "bytes": [mk.channel_byte(value) for value in self._hub.values],
            "raw": " ".join(f"{mk.channel_byte(v):02x}" for v in self._hub.values),
            "max_duration_ms": self.max_duration_ms,
            "default_duration_ms": self.default_duration_ms,
            "idle_release_s": self.idle_release_s,
            "idle_remaining_s": None if idle_remaining is None else round(idle_remaining, 2),
            "update_hz": self.update_hz,
            "reason": self._reason,
            "last_error": self._last_error,
        }

    def _join_move(self) -> None:
        thread = self._move_thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=3.0)

    def _lease_loop(self) -> None:
        while not self._lease_stop.wait(0.05):
            if self._closing.is_set():
                break
            self.auto_release_if_idle()

    def auto_release_if_idle(self) -> bool:
        should_release = False
        with self._lock:
            if (
                self._armed
                and not self._busy
                and self.idle_release_s > 0
                and self._clock() - self._last_activity >= self.idle_release_s
            ):
                should_release = True
        if should_release:
            try:
                self.disarm(reason="liberado por inactividad")
            except Exception as exc:
                with self._lock:
                    self._last_error = str(exc)
        return should_release

    def _update_advertising(self, packet: bytes) -> None:
        with self._lock:
            adv = self._advertiser
            active = self._advertising
        if adv is None or not active:
            raise ControllerError("el anuncio no esta activo; llama antes a mk6_connect")
        with self._radio_lock:
            try:
                adv.update(packet)
            except Exception as exc:
                raise ControllerError(f"no se pudo actualizar el anuncio: {exc}") from exc

    # -- API publica ---------------------------------------------------------

    def status(self) -> dict:
        with self._lock:
            return self._status_locked()

    def arm(self, slot: int | None = None) -> dict:
        with self._lock:
            if self._closing.is_set():
                raise ControllerError("el controlador se esta cerrando")
            if slot is not None:
                slot = self._check_slot(slot)
                if self._advertising and slot != self._hub.device:
                    raise ControllerError(
                        "hay una conexion activa; usa mk6_disarm antes de cambiar de slot"
                    )
                self._hub.device = slot
            self._armed = True
            self._touch()
            self._reason = "armado"
            return self._status_locked()

    def disarm(self, reason: str = "desarmado por el usuario") -> dict:
        self._cancel.set()
        self._join_move()
        with self._radio_lock:
            with self._lock:
                self._hub.stop()
                packet = self._hub.command_packet()
                adv = self._advertiser
                was_advertising = self._advertising
                self._advertising = False
                self._connected = False
                self._armed = False
                self._busy = False
                self._reason = reason
            if adv is not None and was_advertising:
                try:
                    adv.update(packet)
                    time.sleep(0.2)
                except Exception as exc:
                    with self._lock:
                        self._last_error = str(exc)
                try:
                    adv.stop()
                except Exception as exc:
                    with self._lock:
                        self._last_error = str(exc)
        with self._lock:
            return self._status_locked()

    def connect(self, slot: int | None = None, wait_s: float = 0.0) -> dict:
        wait = self._check_number(wait_s, "wait_s", 0.0, 10.0)
        with self._lock:
            if not self._armed:
                raise ControllerError("el servicio no esta armado; llama antes a mk6_arm")
            if self._busy:
                raise ControllerError("hay un movimiento en curso; usa mk6_stop primero")
            if slot is not None:
                slot = self._check_slot(slot)
                if self._advertising and slot != self._hub.device:
                    raise ControllerError(
                        "hay una conexion activa; usa mk6_disarm antes de cambiar de slot"
                    )
                self._hub.device = slot
            adv = self._advertiser
            if adv is None:
                try:
                    adv = self._advertiser_factory()
                except Exception as exc:
                    raise self._fail(f"no se pudo preparar el emisor: {exc}") from exc
                self._advertiser = adv
            cancel = self._cancel
            self._touch()
            self._reason = "conectando"
            self._connected = False
            connect_packet = self._hub.connect_packet()
            self._hub.stop()

        with self._radio_lock:
            try:
                adv.start(connect_packet, hard_reset=self.hard_reset)
            except Exception as exc:
                with self._lock:
                    self._last_error = str(exc)
                    self._reason = "error de radio"
                raise ControllerError(f"no se pudo iniciar el anuncio: {exc}") from exc
            with self._lock:
                self._advertising = True

        if wait > 0:
            cancel.wait(wait)

        with self._lock:
            self._hub.stop()
            packet = self._hub.command_packet()
            still_active = self._advertising and self._armed
            self._last_activity = self._clock()
        if still_active:
            try:
                self._update_advertising(packet)
            except ControllerError:
                raise
        with self._lock:
            if self._advertising and self._armed:
                self._connected = True
                self._reason = "conectado"
            else:
                self._reason = "desarmado"
            self._touch()
            return self._status_locked()

    def stop(self) -> dict:
        with self._lock:
            self._cancel.set()
            self._hub.stop()
            packet = self._hub.command_packet()
            adv = self._advertiser
            active = self._advertising
            self._touch()
        if adv is not None and active:
            with self._radio_lock:
                try:
                    adv.update(packet)
                except Exception as exc:
                    with self._lock:
                        self._last_error = str(exc)
        self._join_move()
        with self._lock:
            self._hub.stop()
            packet = self._hub.command_packet()
            adv = self._advertiser
            active = self._advertising
        if adv is not None and active:
            with self._radio_lock:
                try:
                    adv.update(packet)
                except Exception as exc:
                    with self._lock:
                        self._last_error = str(exc)
        with self._lock:
            if not self._busy:
                self._reason = "parado" if self._armed else "desarmado"
            self._touch()
            return self._status_locked()

    def move(self, channels: dict, duration_ms: int | None = None, ramp: bool = True) -> dict:
        with self._lock:
            if not self._armed:
                raise ControllerError("el servicio no esta armado; llama antes a mk6_arm")
            if not self._connected or not self._advertising:
                raise ControllerError("no hay conexion activa; llama antes a mk6_connect")
            if self._busy:
                raise ControllerError("ya hay un movimiento en curso; espera o usa mk6_stop")
            duration = self._check_duration(duration_ms)
            targets = self._parse_channels(channels)
            self._touch()
            self._busy = True
            self._reason = "moviendo"
            self._cancel = threading.Event()
            cancel = self._cancel
            outcome: dict[str, str] = {}
            thread = threading.Thread(
                target=self._run_motion,
                args=(targets, duration / 1000.0, bool(ramp), cancel, outcome),
                name="mk6-movimiento",
                daemon=True,
            )
            self._move_thread = thread
            thread.start()
        thread.join()
        if "error" in outcome:
            raise ControllerError(outcome["error"])
        with self._lock:
            result = self._status_locked()
            result["interrupted"] = cancel.is_set()
            result["duration_ms"] = duration
            return result

    def drive(
        self,
        throttle: float,
        steer: float,
        duration_ms: int | None = None,
        ramp: bool = True,
    ) -> dict:
        gas = self._check_number(throttle, "throttle", -1.0, 1.0)
        giro = self._check_number(steer, "steer", -1.0, 1.0)
        izquierda, derecha = motion.mixer_skid(gas, giro)
        result = self.move(
            {"A": izquierda, "B": derecha}, duration_ms=duration_ms, ramp=ramp
        )
        result["throttle"] = gas
        result["steer"] = giro
        return result

    def _run_motion(
        self,
        targets: list[float],
        duration_s: float,
        ramp: bool,
        cancel: threading.Event,
        outcome: dict[str, str],
    ) -> None:
        start = self._clock()
        period = 1.0 / self.update_hz
        ramp_s = min(0.2, duration_s / 3.0) if ramp else 0.0
        try:
            while not cancel.is_set():
                elapsed = self._clock() - start
                if elapsed >= duration_s:
                    break
                factor = 1.0
                if ramp_s > 0:
                    if elapsed < ramp_s:
                        factor = elapsed / ramp_s
                    remaining = duration_s - elapsed
                    if remaining < ramp_s:
                        factor = min(factor, remaining / ramp_s)
                values = [motion.clamp(target * factor) for target in targets]
                with self._lock:
                    if cancel.is_set():
                        break
                    self._hub.values = list(values)
                    packet = self._hub.command_packet()
                self._update_advertising(packet)
                wait = min(period, max(0.0, duration_s - (self._clock() - start)))
                if cancel.wait(wait):
                    break
        except Exception as exc:
            outcome["error"] = str(exc)
            with self._lock:
                self._last_error = str(exc)
        finally:
            with self._lock:
                self._hub.stop()
                packet = self._hub.command_packet()
                adv = self._advertiser
                active = self._advertising
            if adv is not None and active:
                try:
                    with self._radio_lock:
                        adv.update(packet)
                except Exception as exc:
                    with self._lock:
                        self._last_error = str(exc)
            with self._lock:
                self._busy = False
                self._reason = (
                    "parado"
                    if self._armed and not cancel.is_set()
                    else "interrumpido"
                    if self._armed
                    else "desarmado"
                )
                self._touch()

    def close(self) -> None:
        self._closing.set()
        try:
            self.disarm(reason="servicio detenido")
        except Exception:
            pass
        self._lease_stop.set()
        if self._lease_thread is not threading.current_thread():
            self._lease_thread.join(timeout=1.0)
