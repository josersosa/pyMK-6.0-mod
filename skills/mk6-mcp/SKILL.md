---
name: mk6-mcp
description: "Use when controlling Mould King MK6.0 motors through the mk6 MCP service (tools mk6_status, mk6_arm, mk6_connect, mk6_move, mk6_drive, mk6_stop, mk6_disarm), locally or over LAN. Covers safe arming, timed blocking moves, idle release and troubleshooting."
---

# Control del MK6.0 por MCP

## Cuando usar

Usa esta skill cuando quieras mover los motores de un receptor Mould King
MK6.0 mediante las herramientas MCP `mk6_*`, tanto si el servidor corre en la
misma maquina (Radxa/Raspberry) como si esta en otro equipo de la LAN.

No la uses para cambiar el codec ni las tramas: para eso esta `mk6-protocol`.
No lances `demo.py --live`, `robot_demo.py --live` ni `prueba_conexion.py`
mientras el servicio MCP tenga la radio, porque solo un proceso puede emitir
por `hci0`.

## Flujo seguro

1. `mk6_status`: comprueba `armed`, `connected`, `busy`, `slot`, `hci`,
   `adapters` y `idle_release_s`. Si `simulated` es true, no hay radio real.
2. Prepara el receptor: enciendelo en el slot elegido con su boton (1, 2 o 3
   parpadeos) y dejalo a la vista. Si ya estuvo con la app del movil, apagalo
   y vuelve a encenderlo para que aprenda nuestro `app_id`.
3. `mk6_arm` (opcionalmente `{"slot": 1}`): arma la sesion. Sin armar,
   `mk6_connect` y los movimientos fallan.
4. `mk6_connect` con `wait_s` (por ejemplo 5) si vas a encender el receptor
   ahora: emite la trama de conexion, espera y deja un mando neutral activo.
5. Prueba con valores bajos y duraciones cortas:
   `mk6_move {"channels": {"A": 0.25}, "duration_ms": 500}`.
   Para orugas: `mk6_drive {"throttle": 0.25, "steer": 0.0, "duration_ms": 500}`.
6. `mk6_stop` ante cualquier duda o si otra tarea necesita el robot quieto.
   Preempta un movimiento en curso y deja los seis canales en `0x80`.
7. `mk6_disarm` al terminar: para canales, deja un instante el mando neutral,
   desactiva el anuncio y libera la radio.

La sesion se desarma sola tras `MK6_MCP_IDLE_RELEASE_S` segundos sin actividad
(por defecto 120). Aun asi, no confies en ese plazo: llama a `mk6_disarm`.

## Herramientas

| Herramienta | Argumentos | Efecto |
|---|---|---|
| `mk6_status` | ninguno | Estado de solo lectura, limites y ultimo error |
| `mk6_arm` | `slot` 1..3 opcional | Arma y reinicia el temporizador de inactividad |
| `mk6_connect` | `slot` opcional, `wait_s` 0..10 | Emite conexion, espera y deja mando neutral |
| `mk6_move` | `channels` {A..F: -1..1}, `duration_ms`, `ramp` | Mueve de forma bloqueante y termina en cero |
| `mk6_drive` | `throttle`, `steer`, `duration_ms`, `ramp` | Mezcla orugas en A/B y termina en cero |
| `mk6_stop` | ninguno | Cero inmediato; mantiene armado y anuncio neutral |
| `mk6_disarm` | ninguno | Cero, anuncio neutral, anuncio detenido y desarmado |

Detalles:

- `duration_ms` debe estar entre 50 y `max_duration_ms` (por defecto 5000).
  Los canales omitidos quedan a 0. El valor por defecto es 500 ms.
- `ramp=true` (por defecto) suaviza subida y bajada. En banco o con motores
  fragiles, empieza con `ramp=true` y valores <= 0.3.
- v1 trabaja con un solo slot activo. Para cambiar de slot usa
  `mk6_disarm` y vuelve a `mk6_arm`/`mk6_connect` con el nuevo slot.
- No hay acuse del receptor: `status` refleja lo comandado, no la posicion
  real. El failsafe del receptor es de unos 2 s sin recibir.

## Reglas de seguridad

- Primeras pruebas con las ruedas en el aire o la traccion desconectada.
- Ten siempre a mano el interruptor fisico de alimentacion del receptor: es la
  unica parada de emergencia real.
- No encadenes movimientos largos sin mirar: cada llamada bloquea hasta que
  termina y deja los canales a cero.
- Si `mk6_move` devuelve `isError` por `busy`, usa `mk6_stop` antes de reintentar.
- Si el servidor muere con `SIGKILL` en mitad de un movimiento, el adaptador
  puede seguir emitiendo el ultimo valor hasta que el receptor pierda la senal.
  El worker watchdog esta previsto para una fase posterior.
- No expongas el servidor a Internet. En LAN usa token, firewall por puerto y,
  si el medio no es confiable, TLS.

## Conexion al servidor MCP

Local en la Radxa (opencode, entrada `mk6` dentro de `mcp`):

```jsonc
{
  "mcp": {
    "mk6": {
      "type": "remote",
      "url": "http://127.0.0.1:8765/mcp",
      "enabled": true,
      "oauth": false,
      "protocol": "legacy",
      "headers": { "Authorization": "Bearer {env:MK6_MCP_TOKEN}" }
    }
  }
}
```

Desde otro equipo de la LAN: mismo bloque cambiando la URL a
`http://192.168.1.43:8765/mcp`, con `MK6_MCP_HOST=0.0.0.0` en el `.env` de la
Radxa, firewall abierto solo para la LAN y el token copiado en el entorno del
cliente. Para clientes que solo hablan stdio, lanzar como servidor local:

```sh
python3 mk6_mcp_stdio.py --url http://192.168.1.43:8765/mcp --env-file .env
```

## Diagnostico

| Sintoma | Causa probable | Accion |
|---|---|---|
| HTTP 401 | token ausente o incorrecto | revisar `Authorization: Bearer` y `MK6_MCP_TOKEN` |
| `connection refused` | servicio parado o host/puerto mal | `mk6_status` local, `journalctl -u mk6-mcp -f` |
| error `no esta armado` | falta `mk6_arm` o se libero por inactividad | llamar `mk6_arm` y `mk6_connect` |
| error `no hay conexion activa` | falta `mk6_connect` o se desarmo | encender receptor, `mk6_arm`, `mk6_connect` |
| no se mueve nada | primera trama no fue conexion o app_id ajeno | apagar/encender receptor y `mk6_connect` |
| se mueve y se para | BlueZ reescribio el anuncio | parar `bluetooth.service`, subir `hci0` |
| `status` no cambia el motor | no hay telemetria ni acuse | comprobar alimentacion, slot y receptor a la vista |

En el servidor los logs van a stderr (o `journalctl -u mk6-mcp -f`), nunca al
stdout del protocolo. El token no aparece en los logs.
