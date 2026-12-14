# Control de un receptor Mould King 6.0 desde Python

Receptor de 6 canales (puertos A a F) compatible con motores Power Functions, con mando de 2.4 GHz y modo Bluetooth.

Lo importante: **el receptor no usa GATT ni emparejamiento**. Se controla emitiendo anuncios BLE no conectables con datos de fabricante `0xFFF0`. El anuncio lleva dentro una trama del chip XN297L (preambulo `71 0F 55`, direccion RF `C1..C5`, CRC16 y dos pasadas de whitening). Por eso no hay que conectarse a nada: hay que **emitir**, y el receptor obedece. El receptor registra al emisor cuando enciende, a partir de ahí no acepta señales de otros emisores, para hacerlo debe apagarse y encenders de nuevo

## Contenido

| Archivo | Contenido |
|---|---|
| `mk6_protocol.py` | Codificacion y tramas. Python puro, sin dependencias |
| `motion.py` | Rampas, mezclas de orugas y de direccion, zonas muertas |
| `linux_hci.py` | Emisor de anuncios en Linux con sockets HCI en crudo |
| `demo.py` | Ejemplo de uso, con vista previa sin radio y modo real |
| `robot_demo.py` | Bucle de control a 20 Hz con rampas |
| `prueba_conexion.py` | Prueba guiada de conexion y motores A..F, uno por uno y en ambos sentidos, con espera para encender el receptor |
| `instalar_nopasswd.sh` | Instala reglas sudoers para estos scripts |
| `DOCUMENTACION_TECNICA.md` | Documentacion completa, plan de pruebas, motores, direccion y sensores |
| `test_mk6_protocol.py`, `test_hci.py`, `test_motion.py` | 29 pruebas |
| `LICENSE` | GPL-3.0 |

Comprobacion rapida:

    python3 -m unittest discover -p "test_*.py" -v

Vista previa de los paquetes (no toca la radio):

    python3 demo.py

## Tramas

Conexion, 8 bytes, pasa el receptor a modo Bluetooth:

    6D <app0> <app1> 80 80 80 80 92

Mando, 10 bytes, un dispositivo por trama:

    61|62|63 <app0> <app1> <A> <B> <C> <D> <E> <F> 9E|9D|9C

Cada canal es un byte: `0x00` atras a tope, `0x80` parado, `0xFF` alante a
tope. El primer byte indica el slot del receptor (1, 2 o 3) y el ultimo es su
complemento a 1. Los dos bytes del `app_id` identifican al emisor.

## Puntos importantes

1. **El receptor aprende el app_id.** La primera trama de conexion que recibe
   tras encenderse fija ese identificador, y despues ignora tramas de otro.
   Si el receptor ya estuvo en modo Bluetooth con la app del movil, hay que
   apagarlo y volver a encenderlo para que acepte el nuestro.
2. **La conexion va primero.** Si el receptor arranca y su primera trama no es
   la de conexion, se queda en modo mando de 2.4 GHz.
3. **Hay que emitir sin parar.** El receptor se para solo si deja de recibir
   (unos 2 s en el MK4.0, se supone igual aqui). Basta con dejar el anuncio
   encendido a 20 o 30 ms de intervalo.
4. **El slot se elige con el boton.** Un parpadeo es el dispositivo 1, dos el 2,
   tres el 3. Solo tres receptores a la vez, y cada uno necesita su propio
   anuncio.

## Opciones para emitir

| Via | Ventaja | Inconveniente |
|---|---|---|
| Linux y BlueZ, sockets HCI | Sin dependencias, ya escrito aqui | Necesita root y un adaptador libre |
| ESP32 como puente | Funciona con cualquier PC por USB o WiFi | Hay que flashear una placa |
| micro:bit V2 | Ya existe firmware hecho | Poco practico para robotica en PC |
| Windows con WinRT | Sin hardware extra | Requiere el paquete `winsdk` o un ayudante en C# |

Proyectos que ya lo hacen (opensource):

* `J0EK3R/mkconnect-python` (MIT), la misma idea en Linux con socket de
  gestion de BlueZ.
* `pink0D/MouldKingino`, emisor para ESP32.
* `J0EK3R/pxt-bleadv-m0uld-k1ng-6-0`, firmware para micro:bit V2.
* `imurvai/brickcontroller2` y `J0EK3R/brickcontroller2-dissector`, la app
  original y el analizador de Wireshark con toda la documentacion.
* `J0EK3R/bluetooth-protocols`, el documento `MouldKing/MK6.0.md`, que es la
  referencia mas completa del protocolo.

## Estado de las pruebas

* La codificacion esta verificada contra los vectores publicados y contra una
  captura real de la app de Android, byte a byte, CRC incluido.
* El emisor HCI se ha probado en un adaptador USB Realtek `hci0` de una Radxa
  Rock 5T y el receptor MK6.0 del banco responde en los seis puertos. Prueba
  primero con `python3 demo.py --live` o con
  `sudo python3 prueba_conexion.py`.
* La unidad de receptor del banco tiene el canal C averiado en la polaridad
  negativa (`-0.6`, byte `0x33`). Se cambiaron motores de puerto y el fallo
  siguio en C, asi que el motor y el mando estan descartados. No se oculta en
  el codigo: `prueba_conexion.py` mostrara C solo en la polaridad positiva.
  Para validar P5 en ambos sentidos hace falta otro receptor.

## Licencia

GPL-3.0. Ver `LICENSE`.




