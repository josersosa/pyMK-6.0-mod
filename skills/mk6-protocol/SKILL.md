---
name: mk6-protocol
description: "Use when modifying mk6_protocol.py, motion.py or their tests, especially MK6.0 frames, CRC, whitening, channel bytes, app_id, slots or the 31-byte advertising data. Protects byte-exact vectors and stdlib-only style."
---

# Protocolo MK6.0 y pruebas unitarias

## Cuando usar

Usa esta skill al tocar el codec (`mk6_protocol.py`), la logica de movimiento
(`motion.py`) o los tests. No la uses para cambiar el transporte HCI; para eso
esta `mk6-live-test`.

## Comandos

Siempre desde `codigo/`:

```bash
python3 -m unittest discover -p "test_*.py" -v

# Una prueba concreta
python3 -m unittest test_mk6_protocol.TestTramas.test_conversion_de_canales -v
python3 -m unittest test_motion.TestRamp.test_limite_de_aceleracion -v
```

No hay lint, typecheck ni build. No instales `pytest`, `bleak` ni ninguna otra
dependencia: el proyecto es Python puro con la biblioteca estandar.

## Invariantes que no se tocan

- El receptor **no usa GATT ni emparejamiento**. Se emiten anuncios BLE no
  conectables con datos de fabricante `0xFFF0`.
- `encode_payload()` devuelve 24 bytes; `ad_structure()` devuelve 31 bytes.
  El anuncio completo nunca puede pasar de 31.
- La primera trama tras encender el receptor es la de conexion:
  `MK6Hub.connect_packet()`.
- El receptor aprende el `app_id` en la primera conexion. El valor por defecto
  es `(0x7B, 0xA7)`.
- La trama de mando es de 10 bytes: `61|62|63 app0 app1 A B C D E F 9E|9D|9C`.
  El primer byte elige el slot 1..3 y el ultimo es su complemento a 1.
- Cada canal va de `0x00` (atras a tope) a `0x80` (parado) y `0xFF` (adelante a
  tope). La conversion desde `-1.0..+1.0` es lineal con truncamiento.
- No hay acuse, telemetria ni canal de vuelta. El failsafe del receptor es de
  unos 2 s.
- El CRC, el scrambler XN297L y el whitening BLE se verifican contra vectores
  byte a byte. No cambies los hexadecimales ni los CRC esperados para que pase
  el codigo.

## Flujo de cambio

1. Lee la seccion 3 de `DOCUMENTACION_TECNICA.md` y el test que cubre el caso.
2. Identifica el vector de verdad: `MK6.0.md` o la captura real de Android. No
   inventes un valor esperado a partir de la implementacion.
3. Modifica el codec o la logica.
4. Ejecuta la suite completa. Si un vector historico falla, el cambio esta mal.
5. Si cambia el comportamiento visible, actualiza `codigo/README.md` y
   `DOCUMENTACION_TECNICA.md`. Regenera `codigo/mk6-control.zip` solo si hace
   falta un paquete nuevo.

## Donde esta cada cosa

- `mk6_protocol.py`: constantes, `crc16`, `whitening`, `encode_payload`,
  `decode_payload`, `ad_structure`, tramas y `MK6Hub`.
- `motion.py`: `clamp`, curvas, `mixer_skid`, `mixer_ackermann`, `Ramp`,
  `smooth_channels` y `Drive`. Todo es logica pura sin radio.
- `test_mk6_protocol.py`: vectores del protocolo y captura real.
- `test_hci.py`: troceado de comandos HCI, sin adaptador.
- `test_motion.py`: rampas y mezclas.

## Estilo

- Python puro, sin dependencias externas.
- Nombres, comentarios y docstrings en espanol sin acentos, como el resto del
  repositorio.
- Manten las funciones pequenas y puras cuando sea posible; la radio va aparte,
  en `linux_hci.py`.
