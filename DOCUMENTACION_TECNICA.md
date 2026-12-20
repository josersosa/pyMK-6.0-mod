# Modulo Mould King MK6.0: documentacion tecnica y plan de pruebas

**Version:** 1.0
**Fecha:** 13 de diciembre de 2026
**Estado:** protocolo verificado en software, emisor HCI pendiente de probar en hardware
**Ambito:** control del receptor de 6 canales desde Linux con Python, y arquitectura para robotica con motores, direccion y sensores

---

## 1. Resumen

El receptor Mould King MK6.0 tiene seis salidas (puertos A a F) compatibles con
motores Power Functions, un mando propio de 2.4 GHz y un modo Bluetooth que se
usa desde la aplicacion del movil.

La conclusion importante del estudio es que **el receptor no usa GATT ni
emparejamiento**: se controla emitiendo anuncios BLE no conectables que
contienen una trama del chip XN297L. Por eso no sirve ninguna libreria de
conexion BLE, y por eso mismo el control desde un PC es perfectamente posible:
hay que emitir, no conectar.

Con esa base se ha escrito un modulo en Python puro, sin dependencias, que
genera los paquetes exactos y que esta verificado contra los vectores
publicados y contra una captura real de la aplicacion de Android, byte a byte,
CRC incluido.

Lo que queda fuera del alcance de este documento es la medida sobre hardware
real: alcance, umbrales de arranque de los motores y tiempos de parada. Para
eso esta el plan de pruebas de la seccion 7.

## 2. Como funciona el enlace

| Capa | Detalle |
|---|---|
| Transporte | BLE advertising, anuncios no conectables, sin GATT y sin emparejamiento |
| Direccion | Solo del emisor al receptor, no hay canal de vuelta |
| Datos de fabricante | Company ID `0xFFF0` |
| Tamano util | 24 bytes por anuncio, dentro de los 31 bytes maximos de un anuncio BLE |
| Trama interna | Compatible XN297L: preambulo `71 0F 55`, direccion RF `C1 C2 C3 C4 C5`, CRC16 y dos pasadas de aleatorizado |
| Receptores | Tres como maximo, cada uno en su slot (1, 2 o 3), seis canales por receptor |

El truco del que depende todo: la aplicacion del movil construye los datos de
fabricante de forma que, despues del aleatorizado del propio BLE, en el aire
aparezca una trama XN297L. El receptor, que es un chip de 2.4 GHz del monton,
la recibe como si viniera de su mando. No hay protocolo de alto nivel ni
negociacion: es una emulacion de radio.

Consecuencias practicas:

* No hay confirmacion de entrega ni telemetria. Ni bateria, ni corriente, ni
  posicion.
* El receptor obedece el ultimo paquete valido que recibe y se para solo si
  deja de recibir, alrededor de dos segundos.
* Cualquier adaptador BLE que permita anuncios con datos de fabricante sirve
  como emisor: el integrado de una Raspberry Pi, un dongle USB, el de una
  Radxa, un ESP32.

## 3. Tramas

### 3.1 Conexion (8 bytes)

```
indice  0      1       2       3    4    5    6    7
valor   6D     app0    app1    80   80   80   80   92
```

Es la trama que pone al receptor en modo Bluetooth. Es identica para los tres
slots. El primer byte marca el inicio y el ultimo es su complemento a 1.

### 3.2 Mando (10 bytes)

```
indice  0           1       2       3    4    5    6    7    8    9
valor   61/62/63    app0    app1    A    B    C    D    E    F    9E/9D/9C
```

El primer byte identifica el slot: `0x61` es el dispositivo 1, `0x62` el 2 y
`0x63` el 3. El ultimo byte es siempre su complemento a 1. Cada dispositivo
tiene su propia trama, de modo que mover el dispositivo 2 no toca los valores
del 1 ni del 3.

### 3.3 Valor de canal

| Byte | Significado |
|---|---|
| `0x00` | atras a tope |
| `0x01` a `0x7F` | atras, de menos a mas |
| `0x80` | parado |
| `0x81` a `0xFE` | adelante, de menos a mas |
| `0xFF` | adelante a tope |

La conversion desde un valor de `-1.0` a `+1.0` es lineal con truncamiento:

```
valor > 0    byte = min(0xFF, 0x80 + valor * 0x80)
valor < 0    byte = max(0x00, 0x80 - (-valor) * 0x80)
valor = 0    byte = 0x80
```

Equivalencias utiles: `+0.5` es `0xC0`, `+0.25` es `0xA0`, `-0.5` es `0x40`.
Hay 128 pasos por sentido, algo mas que suficiente para rampas suaves.

### 3.4 Identificador de aplicacion (app_id)

Los bytes 1 y 2 de ambas tramas son un identificador de dos bytes. El receptor
lo aprende: la primera trama de conexion que recibe despues de encenderse fija
ese valor, y a partir de ahi solo atiende tramas de mando con ese mismo
identificador.

Esto tiene dos consecuencias:

1. Permite que varios receptores en el mismo aire trabajen sin pisarse, cada
   uno con su identificador.
2. Si el receptor ya estuvo emparejado con la aplicacion del movil, rechaza
   nuestro identificador hasta que se apague y se vuelva a encender.

En el codigo se usa `7B A7` por defecto, el mismo que emplean los ejemplos de
la documentacion del protocolo.

### 3.5 Paquete BLE completo

El anuncio son 31 bytes: tres de flags, cuatro de cabecera de datos de
fabricante y los 24 del bloque codificado.

```
02 01 06 1b ff f0 ff  6d b6 43 cf 7e 8f 47 11  88 66 59 38 d1 7a aa 26  49 5e 13 14 15 16 17 18
\_______/ \_________/ \______________________/ \______________________/ \__________________/
  flags    cabecera        preambulo y direccion           trama y CRC            relleno
```

Los ocho primeros bytes del bloque (`6d b6 43 cf 7e 8f 47 11`) son fijos para
todas las tramas de una misma plataforma, porque no dependen del contenido. Por
eso sirven de identificador en los analizadores.

El ejemplo de arriba es una captura real descodificada y vuelta a codificar con
este modulo, y coincide byte a byte.

## 4. Software entregado

| Archivo | Contenido | Estado |
|---|---|---|
| `mk6_protocol.py` | Codificacion, tramas, clase `MK6Hub` | Verificado con vectores y captura real |
| `motion.py` | Rampas, mezclas de orugas y de direccion, zonas muertas | Probado con pruebas unitarias |
| `linux_hci.py` | Emisor de anuncios por HCI en crudo | Comandos probados, radio sin probar |
| `demo.py` | Demostracion con vista previa y modo real | Vista previa probada |
| `robot_demo.py` | Bucle de control a 20 Hz con rampas | Vista previa probada |
| `prueba_conexion.py` | Prueba guiada de conexion y motores A..F | Uso en banco |
| `mk6_controller.py` | Armado, conexion, movimientos temporizados, rampas, lease y failsafe | Probado con emisor simulado |
| `mcp_core.py` | Nucleo MCP (JSON-RPC 2.0) y catalogo de herramientas | Probado con pruebas unitarias |
| `mk6_mcp.py` | Servidor MCP por Streamable HTTP o stdio; token, origen y TLS opcional | HTTP y stdio probados; radio pendiente de banco MCP |
| `mk6_mcp_stdio.py` | Puente stdio a HTTP para clientes solo-stdio | Probado contra servidor local |
| `mk6-mcp.service`, `instalar_mcp.sh` | Unidad systemd e instalador con firewall opcional | Plantilla y script listos para revisar |
| `skills/mk6-mcp/SKILL.md`, `skills/mk6-live-test/SKILL.md`, `skills/mk6-protocol/SKILL.md` | Fuentes versionadas de las skills de opencode para control MCP, pruebas reales y protocolo | Copiadas de `.opencode/skills/` |
| `test_mk6_protocol.py`, `test_hci.py`, `test_motion.py`, `test_mk6_controller.py`, `test_mcp_core.py`, `test_mcp_transport.py` | 70 pruebas | Todas en verde |

Las 70 pruebas se ejecutan con:

```
python3 -m unittest discover -p "test_*.py"
```

### 4.1 Uso minimo

```python
import mk6_protocol as mk
from linux_hci import HCIAdvertiser

hub = mk.MK6Hub(app_id=(0x7B, 0xA7), device=1)

with HCIAdvertiser(0) as adv:          # hci0
    adv.start(hub.connect_packet())    # primero la conexion
    hub.set_channel("A", 0.6)          # puerto A al 60 por ciento
    adv.update(hub.command_packet())
```

### 4.2 Bucle de robotica

```python
import motion

drive = motion.Drive(motion.Ramp(rate=2.0), motion.Ramp(rate=3.0))

while True:
    izquierda, derecha = drive.step(gas, giro, dt)   # suaviza y mezcla
    hub.values[0] = izquierda                        # oruga izquierda en A
    hub.values[1] = derecha                          # oruga derecha en B
    adv.update(hub.command_packet())
    time.sleep(dt)
```

Enviar diez veces por segundo es mas que suficiente. El controlador repite el
anuncio cada 20 o 30 ms por su cuenta, asi que el receptor nunca se queda sin
senal aunque el programa piense despacio.

### 4.3 Servicio MCP para agentes de IA

El proyecto incorpora un servidor MCP (Model Context Protocol) para que
agentes de IA como opencode, Hermes o cualquier cliente compatible puedan
controlar los motores. Todo esta implementado con la biblioteca estandar de
Python: no se instala el SDK de MCP ni ninguna otra dependencia.

Arquitectura:

```mermaid
flowchart LR
    subgraph Clientes [Clientes MCP]
        LOCAL["opencode local"]
        REMOTE["opencode / Hermes en LAN"]
        STDIO["Cliente solo stdio"]
    end

    subgraph Servicio [Radxa / Raspberry - un solo proceso dueno de hci0]
        HTTP["mk6_mcp.py<br/>HTTP /mcp<br/>token, Origin, TLS opcional"]
        BRIDGE["mk6_mcp_stdio.py<br/>puente stdio -> HTTP"]
        CORE["mcp_core.py<br/>JSON-RPC y herramientas"]
        CTRL["mk6_controller.py<br/>armado, slot, lease, movimiento"]
        CODEC["mk6_protocol.py<br/>tramas MK6.0 y estado"]
        MOTION["motion.py<br/>rampas y mezclas"]
        HCI["linux_hci.py<br/>HCI en crudo"]
    end

    subgraph Radio [Enlace BLE]
        ADV["hci0<br/>advertising no conectable"]
        RX["Receptor MK6.0<br/>canales A..F"]
    end

    LOCAL -->|"HTTP POST /mcp<br/>Bearer token"| HTTP
    REMOTE -->|"HTTP POST /mcp<br/>Bearer token"| HTTP
    STDIO -->|"stdio JSON-RPC"| BRIDGE
    BRIDGE -->|"HTTP POST /mcp<br/>Bearer token"| HTTP
    HTTP --> CORE
    CORE --> CTRL
    CTRL --> CODEC
    CTRL --> MOTION
    CTRL --> HCI
    HCI -->|"datos fabricante 0xFFF0"| ADV
    ADV -->|"sin GATT ni pairing"| RX
    CTRL -.->|"sin telemetria<br/>failsafe ~2 s"| RX
```

Un unico proceso en la maquina con Bluetooth (la Radxa o una Raspberry Pi) es
dueno de `hci0`. Los clientes de la LAN no abren la radio: se conectan al
servicio. Si un cliente solo habla stdio, `mk6_mcp_stdio.py` traduce las lineas
JSON-RPC a peticiones HTTP contra ese mismo servicio, de modo que nunca hay dos
procesos emitiendo a la vez.

#### Transportes y protocolo

- **Streamable HTTP** en `/mcp`, con respuestas JSON (sin SSE en v1; `GET`
  devuelve 405 y las notificaciones 202). Es el transporte recomendado para
  local y LAN.
- **stdio directo** (`--transport stdio`) para un unico cliente local o
  pruebas sin red.
- **Handshake clasico** `initialize` (versiones 2025-11-25, 2025-06-18 y
  2025-03-26). En opencode 1.19.6 se configura `"protocol": "legacy"` para
  evitar la sonda de la revision moderna.
- **Doble era (2026-07-28)**: la revision moderna elimina el `initialize` y
  lleva version, identidad y capacidades en `_meta` en cada peticion, ademas
  de exigir `server/discover`. Un servidor de doble era atiende clientes
  clasicos y modernos en el mismo endpoint. Implica implementar y probar dos
  caminos de protocolo y sus errores de version; en v1 no se hace: se usa el
  camino clasico y se deja la doble era como mejora posterior.

#### Herramientas

| Herramienta | Argumentos | Efecto |
|---|---|---|
| `mk6_status` | ninguno | Estado de radio, armado, conexion, canales, busy, limites y ultimo error |
| `mk6_arm` | `slot` 1..3 opcional | Arma la sesion y reinicia el temporizador de inactividad |
| `mk6_connect` | `slot` opcional, `wait_s` 0..10 | Emite la trama de conexion, espera para encender el receptor y deja mando neutral |
| `mk6_move` | `channels` A..F (-1..1), `duration_ms`, `ramp` | Mueve de forma bloqueante y termina siempre con los canales a cero |
| `mk6_drive` | `throttle`, `steer`, `duration_ms`, `ramp` | Mezcla gas/giro en A/B y termina a cero |
| `mk6_stop` | ninguno | Parada inmediata sin rampa; preempta un movimiento y mantiene el anuncio neutral |
| `mk6_disarm` | ninguno | Para, deja neutral, desactiva el anuncio, desarma y libera la radio |

Los canales omitidos en `mk6_move` quedan a cero. `duration_ms` esta limitado
entre 50 y `MK6_MCP_MAX_DURATION_MS` (5000 por defecto). v1 trabaja con un
solo slot activo; para cambiar de slot hay que desarmar. La sesion arranca
desarmada y se desarma sola tras `MK6_MCP_IDLE_RELEASE_S` segundos sin
actividad (120 por defecto; 0 desactiva el auto-release). Sin acuse del
receptor, el estado refleja lo comandado.

#### Movimientos bloqueantes frente a asincronos

En v1 cada movimiento es una llamada **bloqueante y temporizada**: el servidor
ejecuta el bucle a `MK6_MCP_UPDATE_HZ` (20 Hz), aplica la rampa, mantiene el
valor durante `duration_ms` y vuelve a punto muerto antes de responder. La
duracion maxima acota el peor caso y el cliente no necesita mantener el turno
para que el robot se pare. Si otro cliente llama a `mk6_stop`, se activa un
evento que despierta el bucle, se escribe neutral y se espera la parada; si
llega otro movimiento mientras hay uno activo, devuelve error `busy`.

La alternativa asincrona seria `start_motion` + `update_motion` +
`stop_motion` con un lease: la primera llamada arranca un hilo de fondo y
responde al instante; el agente envia refrescos periodicos y si dejan de
llegar, el servidor para. Permite trayectorias continuas y control a mas
frecuencia desde el cliente, pero deja un estado de movimiento vivo entre
llamadas, anade carreras entre refrescos y parada, y es mas facil que un
agente se olvide de refrescar o de parar. Para un agente conversacional que
ejecuta maniobras cortas, la version bloqueante es mas segura y predecible;
si mas adelante se necesita control continuo (joystick, vision, trayectoria),
se puede anadir la API asincrona como herramientas separadas manteniendo
`mk6_stop` y el lease de inactividad.

#### Token, LAN, TLS y firewall

El token HTTP se guarda en el `.env` del directorio padre del repositorio
(`../.env`, permisos 0600) o en un archivo indicado con `--token-file`; hay
una plantilla en `.env.example`. El servidor busca `.env` en el directorio
actual, en `codigo/` y en el padre, y admite variables `MK6_MCP_*` y opciones
CLI. Prioridad: CLI > entorno > `.env` > valores por defecto.

#### Variables de configuracion

La plantilla es `.env.example`; `python3 mk6_mcp.py --help` muestra las
opciones CLI. Los booleanos aceptan `1`, `true`, `yes`, `si` u `on`.

| Variable | CLI | Defecto | Notas |
|---|---|---|---|
| `MK6_MCP_TOKEN` | - | sin valor | Token Bearer; obligatorio en HTTP salvo loopback sin auth |
| `MK6_MCP_TOKEN_FILE` | `--token-file` | - | Archivo con el token; alternativa a la variable |
| `MK6_MCP_TRANSPORT` | `--transport` | `http` | `http` o `stdio` |
| `MK6_MCP_HOST` | `--host` | `127.0.0.1` | `0.0.0.0` para escuchar en la LAN |
| `MK6_MCP_PORT` | `--port` | `8765` | Puerto HTTP |
| `MK6_MCP_PATH` | `--path` | `/mcp` | Ruta del endpoint HTTP |
| `MK6_MCP_INSECURE_NO_AUTH` | `--insecure-no-auth` | `0` | Solo se permite en loopback |
| `MK6_MCP_ALLOW_ORIGINS` | `--allow-origin` | vacio | Origenes separados por comas; CLI repetible |
| `MK6_MCP_TLS_CERT` | `--tls-cert` | - | Certificado PEM; debe ir con la clave |
| `MK6_MCP_TLS_KEY` | `--tls-key` | - | Clave PEM; debe ir con el certificado |
| `MK6_MCP_MAX_BODY_BYTES` | `--max-body-bytes` | `65536` | Limite del cuerpo HTTP |
| `MK6_MCP_HCI` | `--hci` | `0` | Indice del adaptador `hciN` |
| `MK6_MCP_SLOT` | `--device` | `1` | Slot del receptor, 1..3 |
| `MK6_MCP_APP_ID` | `--app-id` | `7BA7` | `app_id` de 2 bytes en hexadecimal |
| `MK6_MCP_SIM` | `--sim` | `0` | Emisor simulado, sin radio |
| `MK6_MCP_HARD_RESET` | `--hard-reset` | `0` | Reset HCI al conectar |
| `MK6_MCP_MAX_DURATION_MS` | `--max-duration-ms` | `5000` | Maximo de `duration_ms` por movimiento |
| `MK6_MCP_DEFAULT_DURATION_MS` | `--default-duration-ms` | `500` | Debe ser menor o igual que el maximo |
| `MK6_MCP_IDLE_RELEASE_S` | `--idle-release-s` | `120` | Segundos sin actividad; `0` desactiva |
| `MK6_MCP_UPDATE_HZ` | `--update-hz` | `20` | Frecuencia del bucle de movimiento |
| `MK6_MCP_LOG_LEVEL` | `--log-level` | `INFO` | Solo entorno o CLI; no se lee del `.env` |

`--env-file` es solo CLI. Sin el, se busca `.env` en el directorio actual, en
`codigo/` y en el padre.

Ejemplo para subir el maximo a 30 segundos:

```bash
MK6_MCP_MAX_DURATION_MS=30000
MK6_MCP_DEFAULT_DURATION_MS=2000
```

```bash
sudo python3 mk6_mcp.py --host 0.0.0.0 --env-file ../.env --max-duration-ms 30000
```

Si el movimiento puede durar mas de 30 s, sube tambien el timeout del puente:
`python3 mk6_mcp_stdio.py ... --timeout 60`.

- Por defecto escucha en `127.0.0.1:8765` y exige token (`Authorization:
  Bearer`). `--insecure-no-auth` solo se acepta en loopback y es para pruebas.
- `--host 0.0.0.0` o `MK6_MCP_HOST=0.0.0.0` habilita la LAN. Conviene reservar
  IP o usar nombre en el DHCP.
- Se valida `Origin` (sin `Origin` se admite para clientes no navegador; un
  origen de navegador debe estar en `--allow-origin`/`MK6_MCP_ALLOW_ORIGINS`),
  se limita el cuerpo (`MK6_MCP_MAX_BODY_BYTES`) y se rechazan versiones de
  protocolo no soportadas.
- TLS es opcional con `--tls-cert`/`--tls-key` (contexto `ssl` de la
  biblioteca estandar). Sin TLS, el token viaja en claro: usalo solo en una
  LAN confiable o pon un proxy inverso TLS.
- `instalar_mcp.sh` instala `/etc/systemd/system/mk6-mcp.service`; si detecta
  `ufw` activo y el host no es loopback, abre el puerto solo para la subred
  local (`/24` detectada). Sin `ufw`, imprime el aviso para configurar el
  firewall a mano.
- No exponer el servicio a Internet. El anuncio vive en el controlador: si el
  proceso muere con `SIGKILL` en mitad de un movimiento, el adaptador puede
  seguir emitiendo hasta que el receptor pierda la senal. El worker watchdog
  con pipe queda para una fase posterior.

Logs siempre a `stderr` (o `journalctl -u mk6-mcp -f`); el token no se
registra. El servidor envia instrucciones de seguridad en `initialize` y la
skill `mk6-mcp` guia el uso desde opencode. Su fuente versionada esta en
`skills/mk6-mcp/SKILL.md` (copia activa en
`.opencode/skills/mk6-mcp/SKILL.md`); las skills `mk6-live-test` y
`mk6-protocol` tambien se respaldan en `skills/`.

## 5. Puesta en marcha segun el sistema

Las tres opciones que se barajan son Windows 11 con WSL, Raspberry Pi con
Raspberry Pi OS (basado en Debian) y Radxa Rock 5T con Debian 12. No valen lo
mismo para la radio.

### 5.1 Windows 11 con WSL

**WSL no sirve para emitir.** El nucleo de WSL2 no trae la pila Bluetooth, no
existe `/sys/class/bluetooth` y Python no tiene `AF_BLUETOOTH`, aunque el
portatil tenga Bluetooth y Windows lo use sin problema. Se puede compilar un
nucleo propio con soporte de Bluetooth y pasar un dongle USB con usbipd, pero
es fragil y no lo recomiendo para un robot.

Salidas razonables:

1. Emitir desde Windows nativo con la API `BluetoothLEAdvertisementPublisher`
   de WinRT, y dejar la logica en Python. Requiere el paquete `winsdk` o un
   pequeno ayudante en C#.
2. Usar un ESP32 como puente por USB serie. usbipd-win puede pasar el puerto
   serie a WSL sin tocar el nucleo, y desde Python se habla con `pyserial` con
   total normalidad. Es la opcion que menos guerra da.
3. Desarrollar en WSL y ejecutar en la Raspberry o en la Radxa.

### 5.2 Raspberry Pi con Raspberry Pi OS (Debian)

La mejor opcion para el robot. Linux nativo, Bluetooth propio o por dongle,
acceso a GPIO para sensores y motores de paso, y consume poco. Pasos:

```
sudo apt update
sudo apt install bluez rfkill
/usr/sbin/rfkill unblock bluetooth
hciconfig -a                      # ver adaptadores
sudo python3 linux_hci.py 0       # diagnostico del adaptador hci0
sudo systemctl stop bluetooth     # opcional, evita que BlueZ toque el anuncio
sudo hciconfig hci0 up
sudo python3 demo.py --live
```

Detalle: en la Raspberry Pi el Bluetooth y el WiFi comparten antena. Si vas a
usar los dos a la vez, un dongle USB para el Bluetooth suele dar mejor alcance.

### 5.3 Radxa Rock 5T con Debian 12

Esta es la plataforma de referencia del repositorio: Radxa Rock 5T con Debian
12 bookworm, Python 3.11.2, BlueZ 5.66 y un adaptador USB Realtek Bluetooth 5.2
que aparece como `hci0`. Viene bien si ademas quieres vision por camara o ROS 2
en la misma maquina. No hay que instalar dependencias Python: todo usa la
biblioteca estandar.

Comprueba primero que el nucleo expone el adaptador y que BlueZ no lo tiene
ocupado:

```
sudo apt update
sudo apt install bluez rfkill
/usr/sbin/rfkill unblock bluetooth
dmesg | grep -i blue
hciconfig -a
sudo python3 linux_hci.py 0
```

Secuencia de emision:

```
sudo systemctl stop bluetooth     # opcional, evita que BlueZ toque el anuncio
sudo hciconfig hci0 up
sudo python3 demo.py --live
```

En el equipo verificado, `hci0` es un adaptador USB Realtek en estado
`UP RUNNING`. Si el adaptador no aparece, revisa `dmesg` y que el kernel tenga
el driver correspondiente; con otro dongle BLE que soporte advertising el
procedimiento es el mismo.

### 5.4 Problemas tipicos

| Sintoma | Causa probable | Solucion |
|---|---|---|
| `Permission denied` al abrir el socket | falta root | ejecutar con `sudo` |
| `no se puede usar hci0` y la lista sale vacia | adaptador no visible | revisar `dmesg`, `rfkill`, driver |
| El comando devuelve `status 0x0c` | comando no permitido en ese estado | hacer `start(..., hard_reset=True)` |
| Timeout en `0x200a` y ningun evento HCI | filtro HCI de 32 bytes en aarch64 | usar `struct hci_ufilter` de 16 bytes |
| El anuncio se corta solo | BlueZ reescribio los parametros | parar `bluetooth` o usar dongle propio |
| El receptor no obedece | ya estaba en modo Bluetooth con otro app_id | apagar y encender el receptor |
| El receptor no obedece | la primera trama no fue la de conexion | enviar conexion antes de cualquier mando |
| Se mueve pero a tirones | el programa envia muy espaciado | enviar cada 100 ms o menos |

## 6. Arquitectura recomendada

Para robotica de verdad, el PC no deberia ser el unico que emite. La
arquitectura que propongo separa responsabilidades:

```
   PC o Raspberry                          ESP32 (coprocesador de movimiento)
   ------------------                      --------------------------------
   vision, planificacion       USB serie   emite los anuncios del MK6.0
   interfaz, registro          -------->   mueve el motor de paso de direccion
   logica de alto nivel        20 Hz       lee encoders, IMU, finales de carrera
                                           vigila el watchdog
```

Ventajas: la radio va en un sitio fijo y siempre alimentado, la latencia no
depende del sistema operativo del PC, y el mismo firmware puede emitir los
anuncios del MK6.0 y controlar la direccion y los sensores. Existe firmware
libre de partida para esta parte (`pink0D/MouldKingino`).

Protocolo serie propuesto, texto plano y una linea por orden:

| Orden | Respuesta | Significado |
|---|---|---|
| `T <gas> <giro>` | `OK` | gas y giro de -1000 a 1000 |
| `A <angulo>` | `OK` | angulo de direccion en grados |
| `E` | `E <ticks>` | lectura del encoder |
| `S` | `OK` | parada inmediata de todo |
| `V` | `V <version>` | version del firmware |

## 7. Propuestas de pruebas con el modulo real

El objetivo es pasar de "el paquete esta bien construido" a "el robot obedece y
se puede medir". Las pruebas van en orden: cada una supone que la anterior paso.

### 7.1 Preparacion

* Receptor cargado y a la vista, con un motor Power Functions y un LED.
* Receptor recien encendido antes de cada prueba que toque el app_id.
* Adaptador BLE libre y el programa de vista previa funcionando.
* Un cronometro y, si puede ser, video a 60 fotogramas por segundo para medir
  tiempos de parada.
* Una cinta metrica para el alcance.

### 7.2 Pruebas

| Id | Prueba | Procedimiento | Criterio de aceptacion |
|---|---|---|---|
| P0 | Vista previa | `python3 demo.py` | los paquetes coinciden con los vectores del documento |
| P1 | Diagnostico de radio | `python3 linux_hci.py 0` | responde OK y el filtro HCI se acepta |
| P2 | Conexion | encender receptor, `adv.start(connect)`, luego un mando con A al 50 por ciento | el motor gira en menos de 1 s y el mando de 2.4 GHz deja de mandar |
| P3 | Canal unico | rampa de 0 a 1 en 2 s por cada puerto A..F | gira suave, sin tirones, y el sentido coincide con el signo |
| P4 | Umbral de arranque | subir el byte de 0x80 en adelante de uno en uno | se anota el primer valor que mueve el motor |
| P5 | Los seis puertos | repetir P3 en A, B, C, D, E y F, en ambos sentidos | el mapeo es correcto, ambos sentidos giran y no hay canales cruzados |
| P6 | Failsafe | motor a tope, cortar el anuncio | el motor se para y se mide el tiempo (referencia: 2 s) |
| P7 | Freno o rueda libre | con el motor parado en 0x80, girarlo a mano | se anota si frena o gira libre |
| P8 | Alcance | alejarse hasta que se pare | se anota la distancia en metros |
| P9 | Tres receptores | tres receptores, slots 1, 2 y 3, app_id distintos | cada uno obedece solo a su trama |
| P10 | App_id ajeno | encender con la app del movil y luego lanzar el script | no obedece hasta apagar y encender el receptor |
| P11 | Latencia | teclado o mando, observar el retardo | por debajo de 100 ms se siente inmediato |
| P12 | Consumo | medir corriente por canal en vacio y en bloqueo | se anota y se compara con el limite del driver |

### 7.2.1 Unidad de banco con el canal C averiado

La unidad de receptor usada en el banco tiene un fallo de hardware confirmado:
el puerto C no conmuta en la polaridad negativa (`-0.6`, byte `0x33`). Se
cambiaron los motores de puerto y el fallo siguio en C, mientras que el motor C
funciono en otros canales. Por tanto, el motor y el mando quedan descartados:
el problema esta en la etapa de potencia del receptor.

Consecuencias:

* `prueba_conexion.py` mostrara el canal C solo en la polaridad positiva.
* No se ha modificado el codigo para ocultar el fallo. La codificacion, los
  vectores y las pruebas de protocolo siguen siendo validos.
* Para completar P5 en ambos sentidos hace falta otro receptor o reparar esta
  unidad. No se debe usar esta unidad como referencia para validar el canal C.

### 7.3 Registro de resultados

| Id | Fecha | Version | Medida | Resultado |
|---|---|---|---|---|
| P4 | | | primer byte que mueve el motor | |
| P6 | | | tiempo de parada | |
| P7 | | | frena o rueda libre | |
| P8 | | | alcance en metros | |
| P11 | | | latencia percibida | |
| P12 | | | corriente en vacio y en bloqueo | |

### 7.4 Prueba de seguridad que no conviene saltarse

Si el programa muere de golpe, el socket se cierra pero **el controlador puede
seguir emitiendo el ultimo anuncio**, porque el anuncio vive en el hardware y
no en el proceso. Resultado: el robot continua hasta que el receptor pierde la
senal. Por eso:

* cerrar siempre con `try/finally` y un `adv.update(parada)` antes de `stop()`;
* ejecutar como servicio con reinicio automatico y parada limpia;
* y para el taller, un interruptor fisico en la alimentacion del receptor.

## 8. Motores

### 8.1 Que se puede conectar

Cualquier motor o luz de tipo Power Functions o compatible: motores M, L y XL,
terceros equivalentes, tiras de LED. Cada puerto entrega una tension continua
con puente en H y sentido segun el byte del canal.

Dos avisos:

* **El servo motor de Power Functions no funciona como servo.** Necesita una
  senal de pulsos de 1 a 2 ms y el modulo entrega corriente continua con
  sentido. Se quedara sin posicion. Para direccion, usa un servo aparte
  (seccion 9).
* **No se conoce la corriente maxima por canal.** El driver es un `SA8321` y el
  fabricante no publica el dato. Los motores Power Functions tipicos consumen
  pocas centenas de miliamperios en vacio y bastante mas en bloqueo. Mide antes
  de poner dos motores en paralelo en un mismo puerto.

### 8.2 Control de velocidad

El byte da 128 pasos por sentido, pero el motor no arranca con cualquier valor:
por debajo de un umbral solo zumba. Hay dos tecnicas que se complementan:

1. **Offset de arranque.** Medir el primer byte que mueve el motor (prueba P4)
   y sumarlo al valor pedido. En el codigo:

   ```python
   def con_offset(valor, umbral=0.22):
       if valor == 0:
           return 0.0
       return valor + umbral if valor > 0 else valor - umbral
   ```

2. **Rampas.** Nunca pasar de parado a tope de golpe: los engranajes de plastico
   lo pagan. `motion.Ramp` limita la aceleracion a un valor por segundo; con
   `rate=2.0` se tarda medio segundo de 0 a tope.

### 8.3 Cambio de sentido

Para invertir, pasa siempre por cero con rampa. Un cambio de giro a plena
velocidad genera una corriente de frenado que puede disparar la proteccion del
driver o romper un engranaje. En un robot de orugas, ademas, conviene girar
sobre si mismo en vez de invertir un motor en marcha.

### 8.4 Frenado

No esta documentado si `0x80` deja el motor en rueda libre o lo frena. La
prueba P7 lo resuelve en un minuto y conviene hacerla: cambia por completo como
se comporta el robot en una pendiente.

## 9. Direccion: motores de paso y alternativas

### 9.1 Por que un motor de paso no se puede conectar al MK6.0

Un motor de paso bipolar necesita dos puentes en H gobernados en cuadratura, o
un driver con entradas de paso y direccion. Un unipolar como el 28BYJ-48
necesita cuatro fases en secuencia. El MK6.0 ofrece, por puerto, un solo puente
con sentido y ciclo de trabajo. No hay fase, no hay micropasos y no hay
realimentacion de posicion. Conectarlo directamente solo consigue que vibre o
que gire a trompicones sin control de angulo.

### 9.2 Alternativas, de menos a mas precision

| Opcion | Como se hace | Precision | Coste |
|---|---|---|---|
| Motor DC con tope mecanico | tiempo de giro calibrado | baja, se desajusta | minimo |
| Motor DC con encoder y PID | encoder magnetico tipo AS5600 y lazo cerrado en el microcontrolador | buena | bajo |
| Servo de hobby o servo de bus | se mueve desde el GPIO del ESP32 o la Raspberry, no desde el MK6.0 | buena | bajo |
| Motor de paso con driver step/dir | A4988, DRV8825 o TMC2209 desde el ESP32, con final de carrera para el origen | muy buena | medio |

Para un coche de direccion, la opcion sensata es **servo**. Para un mecanismo
que deba girar un angulo exacto y aguantar par, **motor de paso con driver**.

### 9.3 Como encaja en la arquitectura

El motor de paso no pasa por el MK6.0. Va a un driver propio, gobernado por el
mismo microcontrolador que emite los anuncios. Asi la direccion y el gas se
actualizan en el mismo bucle, sin depender del PC.

```python
# en el ESP32, dentro del bucle de 20 Hz
angulo = limitar(angulo, -35, 35)
driver.set_angle(angulo)          # pasos = (angulo - origen) * pasos_por_grado
mk6.enviar(gas, 0.0)              # la traccion sigue en el modulo
```

Detalle que ahorra sufrimiento: pon un final de carrera o un sensor de origen y
haz que el robot busque el cero al arrancar. Sin origen, el angulo se pierde
cada vez que se corte la alimentacion.

## 10. Sensores

### 10.1 Lo que el modulo no da

Nada. El enlace es de una sola direccion: no hay tension de bateria, ni
corriente, ni posicion, ni confirmacion. La aplicacion del movil tampoco los
muestra. Cualquier sensor hay que ponerlo aparte.

### 10.2 Sensores utiles y como se conectan

| Sensor | Para que | Conexion | Nota |
|---|---|---|---|
| Encoder de cuadratura | odometria, velocidad real | GPIO del ESP32 o de la Raspberry | dos canales por rueda |
| AS5600 | angulo absoluto de direccion | I2C | ideal para cerrar el lazo del volante |
| IMU, por ejemplo BNO085 | rumbo, cabeceo, derrapes | I2C o SPI | corrige la deriva de la odometria |
| Sensor de corriente INA226 | detectar bloqueo y proteger engranajes | I2C en serie con la alimentacion | muy recomendable y barato |
| Ultrasonidos o tiempo de vuelo | obstaculos | GPIO o I2C | dos o tres delante |
| Camara | vision, seguimiento de linea | CSI o USB | pide una Raspberry 5 o la Radxa |

### 10.3 Como se cierra el lazo

El bucle tipico es: sensor, controlador, canales del MK6.0.

```python
error = objetivo - medido
salida = kp * error + kd * (error - error_anterior)
hub.set_channel("A", limitar(salida))
```

Con un bucle a 20 Hz y un anuncio cada 20 o 30 ms, el retardo total ronda los
50 a 80 ms. Es suficiente para un robot lento o una direccion, y no lo es para
un pendulo invertido.

Sobre odometria: sin encoder en las ruedas, la posicion se estima contando
tiempo y multiplicando por una velocidad media, y se desvia enseguida. Con
encoder y una IMU la estimacion aguanta bastante mejor.

## 11. Limitaciones y riesgos

1. **Sin acuse de recibo.** El programa no sabe si el receptor obedecio.
2. **Tres receptores como maximo** y seis canales por receptor.
3. **Failsafe de unos dos segundos.** Si se corta la emision, el robot sigue
   hasta que el receptor deja de oir. No es una parada de emergencia.
4. **El anuncio vive en el adaptador, no en el proceso.** Si el programa muere,
   el adaptador puede seguir emitiendo el ultimo valor.
5. **Banda compartida.** Los anuncios imitan una radio de 2.4 GHz, asi que
   comparten espectro con WiFi y con otros mandos. El alcance depende del
   adaptador y del entorno.
6. **Es una emulacion, no un protocolo documentado por el fabricante.** Todo lo
   que hay aqui procede de ingenieria inversa abierta y puede cambiar entre
   revisiones del modulo.
7. **El MCP no anade telemetria ni parada de emergencia.** Los movimientos
   bloqueantes y el auto-release reducen el riesgo, pero el failsafe del
   receptor sigue siendo de ~2 s y un `SIGKILL` en mitad de una maniobra puede
   dejar el ultimo anuncio en el controlador. En LAN, el token viaja en claro
   si no se activa TLS; el servicio no debe exponerse a Internet.

## 12. Siguientes pasos

1. Ejecutar P0 y P1 en la maquina elegida.
2. Ejecutar P2 a P7 con un motor y anotar los resultados en las tablas.
3. Elegir la direccion: servo o motor de paso, y montar el coprocesador.
4. Solo despues, meter vision o planificacion.
5. Validar el servicio MCP en banco (P2, P6 y parada/release), configurar
   opencode local y desde la LAN, y dejar para despues el worker watchdog, la
   doble era MCP 2026-07-28, TLS gestionado y el soporte de varios slots.

## 13. Creditos y licencias

El conocimiento del protocolo viene de proyectos abiertos, todos con licencia
MIT:

* `J0EK3R/bluetooth-protocols`, documento `MouldKing/MK6.0.md`, la referencia
  mas completa que existe.
* `J0EK3R/brickcontroller2-dissector`, analizador de Wireshark y capturas
  reales usadas para verificar este codigo.
* `imurvai/brickcontroller2`, la aplicacion original.
* `J0EK3R/mkconnect-python`, la misma idea en Linux.
* `pink0D/MouldKingino`, emisor para ESP32.

El codigo de este repositorio es propio, escrito a partir de esa documentacion
y verificado contra las capturas.
