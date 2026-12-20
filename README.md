# Control de un receptor Mould King MK6.0 desde Python

Receptor de 6 canales (puertos A a F) compatible con motores Power Functions,
con mando de 2.4 GHz y modo Bluetooth.

Lo importante: **el receptor no usa GATT ni emparejamiento**. Se controla
emitiendo anuncios BLE no conectables con datos de fabricante `0xFFF0`. El
anuncio lleva dentro una trama del chip XN297L (preambulo `71 0F 55`,
direccion RF `C1..C5`, CRC16 y dos pasadas de whitening). Por eso no hay que
conectarse a nada: hay que **emitir**, y el receptor obedece.

## Que hay aqui

| Archivo | Contenido |
|---|---|
| `mk6_protocol.py` | Codificacion y tramas. Python puro, sin dependencias |
| `motion.py` | Rampas, mezclas de orugas y de direccion, zonas muertas |
| `linux_hci.py` | Emisor de anuncios en Linux con sockets HCI en crudo |
| `demo.py` | Ejemplo de uso, con vista previa sin radio y modo real |
| `robot_demo.py` | Bucle de control a 20 Hz con rampas |
| `prueba_conexion.py` | Prueba guiada de conexion y motores A..F, uno por uno y en ambos sentidos, con espera para encender el receptor |
| `mk6_controller.py` | Controlador con armado/desarmado, conexion, movimientos temporizados, rampas, lease y failsafe |
| `mcp_core.py` | Nucleo MCP (JSON-RPC 2.0) y catalogo de herramientas |
| `mk6_mcp.py` | Servidor MCP por Streamable HTTP o stdio; token, origen, TLS opcional |
| `mk6_mcp_stdio.py` | Puente stdio a HTTP para clientes MCP que solo hablan stdio |
| `mk6-mcp.service`, `instalar_mcp.sh` | Unidad systemd de ejemplo e instalador con firewall opcional |
| `instalar_nopasswd.sh` | Instala reglas sudoers para los scripts de emision directa |
| `DOCUMENTACION_TECNICA.md` | Documentacion completa, plan de pruebas, motores, direccion, sensores y MCP |
| `skills/mk6-mcp/SKILL.md`, `skills/mk6-live-test/SKILL.md`, `skills/mk6-protocol/SKILL.md` | Fuentes versionadas de las skills de opencode para control MCP, pruebas reales y protocolo |
| `test_mk6_protocol.py`, `test_hci.py`, `test_motion.py`, `test_mk6_controller.py`, `test_mcp_core.py`, `test_mcp_transport.py` | 70 pruebas |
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

## Cuatro detalles que hacen perder horas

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

Proyectos que ya lo hacen, todos abiertos:

* `J0EK3R/mkconnect-python` (MIT), la misma idea en Linux con socket de
  gestion de BlueZ.
* `pink0D/MouldKingino`, emisor para ESP32.
* `J0EK3R/pxt-bleadv-m0uld-k1ng-6-0`, firmware para micro:bit V2.
* `imurvai/brickcontroller2` y `J0EK3R/brickcontroller2-dissector`, la app
  original y el analizador de Wireshark con toda la documentacion.
* `J0EK3R/bluetooth-protocols`, el documento `MouldKing/MK6.0.md`, que es la
  referencia mas completa que existe del protocolo.

## Servicio MCP para agentes de IA

El proyecto incluye un servidor MCP (Model Context Protocol) para que agentes
de IA controlen los motores mediante herramientas. El proceso que corre en la
Radxa/Raspberry es el unico dueno de `hci0`; los clientes locales o de la LAN
hablan con el por Streamable HTTP en `/mcp`. No hay dependencias externas:
todo usa Python estandar.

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

El transporte recomendado es HTTP. `mk6_mcp.py --transport stdio` sirve para un
cliente local directo, y `mk6_mcp_stdio.py` permite reutilizar el mismo
servicio HTTP desde un cliente que solo habla stdio.

### Token y configuracion

El token Bearer se guarda en el `.env` del directorio padre del repositorio
(`../.env`, permisos 600; ver `.env.example`). El servidor lo busca en el
directorio actual, en `codigo/` y en el directorio padre; tambien se puede
indicar con `--env-file`. Ademas acepta variables `MK6_MCP_*` y argumentos de
linea de comandos; la prioridad es CLI > entorno > `.env` > valores por
defecto.

```bash
cd codigo

# Prueba local sin radio ni root: escucha en 127.0.0.1:8765/mcp
python3 mk6_mcp.py --sim

# Servicio real con la configuracion del .env (requiere root para HCI)
sudo python3 mk6_mcp.py --transport http --env-file ../.env

# Otro equipo de la LAN: poner MK6_MCP_HOST=0.0.0.0 en .env o pasar --host
sudo python3 mk6_mcp.py --host 0.0.0.0 --env-file ../.env

# stdio directo para un solo cliente local (sin HTTP)
python3 mk6_mcp.py --transport stdio --sim

# Puente stdio->HTTP para clientes que solo hablan stdio
python3 mk6_mcp_stdio.py --url http://192.168.1.43:8765/mcp --env-file ../.env

# Instalar como servicio systemd (y abrir ufw solo para la LAN si esta activo)
sudo bash instalar_mcp.sh
```

### Variables y opciones de arranque

La plantilla esta en `.env.example` y `python3 mk6_mcp.py --help` muestra todas
las opciones CLI. Prioridad: CLI > entorno > `.env` > valor por defecto. Los
booleanos aceptan `1`, `true`, `yes`, `si` u `on`.

| Variable | CLI | Defecto | Notas |
|---|---|---|---|
| `MK6_MCP_TOKEN` | - | sin valor | Token Bearer; obligatorio en HTTP salvo loopback sin auth |
| `MK6_MCP_TOKEN_FILE` | `--token-file` | - | Archivo con el token; alternativa a la variable |
| `MK6_MCP_TRANSPORT` | `--transport` | `http` | `http` o `stdio` |
| `MK6_MCP_HOST` | `--host` | `127.0.0.1` | `0.0.0.0` para escuchar en la LAN |
| `MK6_MCP_PORT` | `--port` | `8765` | Puerto HTTP |
| `MK6_MCP_PATH` | `--path` | `/mcp` | Ruta del endpoint HTTP |
| `MK6_MCP_INSECURE_NO_AUTH` | `--insecure-no-auth` | `0` | Solo se permite en loopback |
| `MK6_MCP_ALLOW_ORIGINS` | `--allow-origin` | vacio | Origenes de navegador separados por comas; CLI repetible |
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
| `MK6_MCP_LOG_LEVEL` | `--log-level` | `INFO` | Solo variable de entorno o CLI; no se lee del `.env` |

`--env-file` es solo CLI y permite indicar un `.env` concreto. Sin el, el
servidor busca en el directorio actual, en `codigo/` y en el directorio padre.

Ejemplo para subir el maximo a 30 segundos desde `.env`:

```bash
MK6_MCP_HOST=0.0.0.0
MK6_MCP_MAX_DURATION_MS=30000
MK6_MCP_DEFAULT_DURATION_MS=2000
```

O sin editar el `.env`:

```bash
sudo python3 mk6_mcp.py --host 0.0.0.0 --env-file ../.env --max-duration-ms 30000
```

Si un movimiento puede durar mas de 30 s, sube tambien el timeout del puente
stdio: `python3 mk6_mcp_stdio.py ... --timeout 60`.

Seguridad por defecto: bind solo en `127.0.0.1`, token obligatorio para HTTP
(salvo `--insecure-no-auth` en loopback), validacion de `Origin`, limite de
cuerpo, TLS opcional (`--tls-cert`/`--tls-key`). Para LAN, configura el host,
abre el puerto `8765/tcp` solo para tu subred y usa token; no lo expongas a
Internet.

### Herramientas MCP

| Herramienta | Uso |
|---|---|
| `mk6_status` | Estado del servicio, radio, armado, conexion, canales y ultimo error |
| `mk6_arm` | Arma la sesion (slot opcional 1..3). Sin armar no se mueve nada |
| `mk6_connect` | Emite la conexion y deja mando neutral; `wait_s` para encender el receptor |
| `mk6_move` | Mueve canales A..F con duracion acotada y rampa; termina siempre a cero |
| `mk6_drive` | Atajo gas/giro para orugas en A/B; tambien termina a cero |
| `mk6_stop` | Parada inmediata a cero, preempta un movimiento en curso |
| `mk6_disarm` | Para, deja neutral, desactiva el anuncio y libera la radio |

Los movimientos son **bloqueantes y temporizados**: la llamada dura
`duration_ms` (maximo 5000 por defecto) y el servidor garantiza el retorno a
punto muerto aunque el cliente desaparezca. Solo hay un movimiento activo a la
vez; otro devuelve `busy` y `mk6_stop` puede cortarlo. La sesion se desarma
sola tras `MK6_MCP_IDLE_RELEASE_S` segundos sin actividad (120 por defecto; 0
lo desactiva). v1 trabaja con un solo slot activo.

No hay acuse del receptor: el estado refleja lo comandado. El failsafe del
receptor es de unos 2 s y el interruptor fisico sigue siendo la unica parada
de emergencia real. Si el proceso muere con `SIGKILL` en mitad de un
movimiento, el adaptador puede seguir emitiendo el ultimo valor; un worker
watchdog queda para una fase posterior.

### Configurar opencode como cliente

Opcion recomendada (servidor remoto en la misma Radxa o en la LAN):

```jsonc
{
  "mcp": {
    "mk6": {
      "type": "remote",
      "url": "http://192.168.1.43:8765/mcp",
      "enabled": true,
      "oauth": false,
      "protocol": "legacy",
      "headers": { "Authorization": "Bearer {env:MK6_MCP_TOKEN}" }
    }
  }
}
```

En local usa `http://127.0.0.1:8765/mcp`. Si el cliente solo admite stdio,
configura como servidor local el comando `python3 mk6_mcp_stdio.py --url ...`
con `MK6_MCP_TOKEN` en el entorno o `--env-file`. La skill `mk6-mcp` describe
el flujo seguro para agentes; su fuente versionada esta en
`skills/mk6-mcp/SKILL.md` y la copia activa que carga opencode en
`.opencode/skills/mk6-mcp/SKILL.md`. Las skills `mk6-live-test` y
`mk6-protocol` tambien se respaldan en `skills/`.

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
