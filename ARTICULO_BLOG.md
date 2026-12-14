# Articulo de blog: esquema y texto

**Estado:** borrador para revisar. Las medidas del banco de pruebas estan marcadas como pendientes de rellenar.
**Extension prevista:** entre 1200 y 1600 palabras, unos 8 minutos de lectura.
**Publico:** aficionado avanzado a LEGO tecnico y robotica, con nociones de Python.

---

## 1. Esquema

| Seccion | Contenido | Longitud |
|---|---|---|
| Titulo y entradilla | el hallazgo: no se conecta, se emite | 80 palabras |
| El problema | el modulo solo se lleva con la app y el mando; quiero Python | 150 |
| La sorpresa | no hay GATT, hay anuncios BLE que imitan un chip XN297L | 250 |
| La trama | conexion, mando, los seis canales, el byte neutral | 250 |
| El codigo | 29 pruebas, captura real, 31 bytes | 200 |
| Probarlo en casa | tres sistemas, cual sirve y cual no | 250 |
| Motores y direccion | el servo de PF no es un servo, el motor de paso no entra | 250 |
| Sensores | no hay vuelta, se pone aparte | 150 |
| Conclusion y siguiente capitulo | arquitectura con coprocesador | 120 |

Titulos alternativos:

1. Controlar un Mould King 6.0 desde Python: el modulo que no se conecta, se emite
2. Dentro del Mould King 6.0: como hablarle a un receptor de juguete sin su app
3. De la app del movil a Python: ingenieria inversa del Mould King 6.0

Elegido para el borrador: el primero.

## 2. Imagenes y capturas que conviene preparar

1. Foto del modulo abierto o cerrado, con los seis puertos etiquetados A a F.
2. Captura de Wireshark con el analizador del protocolo descodificando una trama.
3. Tabla de bytes del paquete de 31 con los campos coloreados.
4. Foto del banco: receptor, motor, adaptador y cronometro.
5. Grafico de la rampa de aceleracion y del byte de canal.
6. Captura del robot terminado, si llega.

### 2.1 Imagenes de producto

Las imagenes promocionales del fabricante no se incluyen en este repositorio.
Para publicar conviene usar fotos propias del modulo, sobre todo de la tapa
transparente y de los puertos, o citar la procedencia. Una foto propia da
mucha mas credibilidad en un articulo tecnico.

---

## 3. Borrador del texto

### Controlar un Mould King 6.0 desde Python: el modulo que no se conecta, se emite

Tenia un receptor Mould King de seis canales, un mando de 2.4 GHz y una idea
sencilla: mover los motores desde el ordenador. Lo normal es buscar una
libreria de Bluetooth, conectarse y escribir en una caracteristica. No
funciona. Y el motivo es mas interesante que el problema: el receptor no se
conecta a nada, hay que emitir.

#### El problema

El modulo se lleva con su mando y con la aplicacion del movil. Para un robot
de verdad eso es poco: quiero rampas, quiero lectura de sensores, quiero un
bucle de control en Python y quiero poder repetir una maniobra exactamente
igual mil veces.

El primer intento fue el de cualquiera. Un adaptador BLE, un escaneo y a ver
que aparece. El receptor no esta ahi. No se anuncia, no ofrece servicios, no
acepta conexiones. La aplicacion del movil tampoco parece conectarse a nada,
porque en realidad no lo hace.

#### La sorpresa

El receptor es un chip de radio de 2.4 GHz barato, de la familia XN297L,
montado detras de un microcontrolador. Su mando original no habla Bluetooth:
habla con ese chip. La aplicacion del movil hace un truco muy elegante,
construye los datos de un anuncio BLE de forma que, despues del aleatorizado
propio de Bluetooth, en el aire aparezca exactamente la trama que el chip
espera. El receptor no distingue una cosa de la otra.

Es decir, no hay que conectar nada. Hay que emitir anuncios no conectables con
el identificador de fabricante `0xFFF0`, y dentro, una trama con preambulo
`71 0F 55`, direccion de radio fija y su CRC. Es una emulacion de radio de
principio a fin.

La buena noticia es que existe documentacion abierta, y es excelente. El
trabajo de ingenieria inversa esta publicado, con capturas reales incluidas,
en los repositorios de J0EK3R sobre el protocolo del Mould King. Sin eso, este
articulo no existiria.

#### La trama

Son dos tramas y las dos caben en un folio.

La de conexion tiene ocho bytes y sirve para que el receptor pase de modo mando
a modo Bluetooth:

    6D 7B A7 80 80 80 80 92

La de mando tiene diez y lleva los seis canales:

    61 7B A7 80 80 80 80 80 80 9E

Ese primer byte elige el receptor, porque admite tres a la vez, y el ultimo es
su complemento a uno. Los dos bytes del medio son el identificador de la
aplicacion, un detalle que parece decorativo y no lo es: el receptor aprende el
identificador de la primera trama de conexion que recibe y despues ignora a
quien no lo lleve. Si el receptor ya estuvo con la app del movil, hay que
apagarlo y encenderlo.

Cada canal es un solo byte: `0x00` es atras a tope, `0x80` es parado y `0xFF`
es adelante a tope. Ciento veintiocho pasos por sentido, mas que suficiente
para que una rampa se note suave.

El paquete completo son 31 bytes, el maximo legal de un anuncio BLE:

    02 01 06 1b ff f0 ff  6d b6 43 cf 7e 8f 47 11  88 66 59 38 d1 7a aa 26  49 5e 13 14 15 16 17 18

Los ocho primeros bytes del bloque son siempre los mismos, porque son el
preambulo y la direccion ya codificados. Por eso sirven para reconocer el
protocolo de un vistazo en un analizador.

#### El codigo

Lo he escrito en Python puro, sin dependencias, porque el cifrado no es cifrado:
son dos pasadas de aleatorizado con un registro de desplazamiento y un CRC. No
hace falta ninguna libreria de criptografia ni de Bluetooth para construir el
paquete, solo para emitirlo.

Lo que si hace falta es comprobar que uno no se esta inventando la trama. Hay
dos formas de hacerlo y he usado las dos:

1. Los vectores publicados en la documentacion del protocolo, con sus CRC.
2. Una captura real de la aplicacion de Android, descodificarla y volver a
   codificarla.

La segunda es la que da tranquilidad. Si el paquete reconstruido sale identico
al capturado, byte a byte y CRC incluido, el codigo esta bien. Y sale.

Veinticinco pruebas cubren la codificacion, las rampas y el troceado de los
comandos HCI. Se ejecutan en cuatro centesimas de segundo.

    python3 -m unittest discover -p "test_*.py"

#### Probarlo en casa

Aqui viene la parte que casi nadie cuenta y que ahorra una tarde entera de
frustracion.

**WSL no vale.** Windows puede tener Bluetooth, pero el nucleo de WSL no trae
la pila. No hay adaptador, no hay `AF_BLUETOOTH` y no hay forma limpia de
anadirla. Se puede compilar un nucleo a medida y pasar un dongle con usbipd,
pero para un robot es complicarse la vida. Si desarrollas en WSL, emite desde
otro sitio.

**Una Raspberry Pi vale.** Es Linux de verdad, tiene Bluetooth, tiene GPIO y
consume poco. Es la opcion que recomiendo: el robot lleva la Raspberry y el
portatil solo se usa para editar codigo.

**Una Radxa Rock 5T con Debian tambien vale**, y ademas mueve vision por camara
sin ahogarse. Si el robot va a ver, tiene sentido.

En Linux se emite con un socket HCI en crudo, que es la via directa al
controlador:

    import mk6_protocol as mk
    from linux_hci import HCIAdvertiser

    hub = mk.MK6Hub(app_id=(0x7B, 0xA7), device=1)

    with HCIAdvertiser(0) as adv:
        adv.start(hub.connect_packet())
        hub.set_channel("A", 0.6)
        adv.update(hub.command_packet())

Conviene parar el servicio de Bluetooth mientras se emite, para que no
reescriba los parametros del anuncio por su cuenta.

#### Motores y direccion

Dos avisos que me habrian ahorrado tiempo.

El primero: **el servo motor de Power Functions no funciona como servo** con
este modulo. Necesita pulsos de uno a dos milisegundos y lo que hay en el
puerto es corriente continua con sentido. Se queda sin posicion. Para dirigir
un coche, un servo aparte, movido desde el GPIO.

El segundo: **un motor de paso no se puede conectar directamente**. Necesita
dos puentes en cuadratura o un driver con entradas de paso y direccion. Aqui
hay un puente por puerto, con sentido y ciclo de trabajo. La solucion sensata
es un driver de paso gobernado por el mismo microcontrolador que emite los
anuncios, y un final de carrera para buscar el origen al arrancar.

Para la traccion hay dos trucos que cambian el comportamiento. El motor no
arranca con cualquier valor, asi que hay que medir su umbral y sumarlo. Y hay
que meter rampas: pasar de parado a tope de golpe es la forma mas rapida de
romper un engranaje de plastico.

#### Sensores

El enlace va en un solo sentido. No hay tension de bateria, ni corriente, ni
posicion, ni acuse de recibo. Cualquier sensor se pone aparte: encoder en las
ruedas, un sensor magnetico angular en la direccion, una IMU para el rumbo y,
si me apuras, un sensor de corriente para detectar bloqueos antes de que el
motor sufra.

Con un bucle a 20 Hz y un anuncio cada 20 o 30 milisegundos, el retardo total
ronda los 50 a 80 milisegundos. Bien para un robot lento, insuficiente para un
pendulo invertido.

#### Lo que viene

El siguiente paso es quitar al PC de la ecuacion. Un ESP32 como coprocesador de
movimiento: el emite los anuncios, mueve la direccion, lee los sensores y
vigila que el enlace siga vivo. El PC, o la Raspberry, se queda con lo
divertido: vision, planificacion y registro.

Cuando lo tenga montado, volvere con las medidas del banco de pruebas: umbral
de arranque de cada motor, tiempo de parada cuando se corta la emision y
alcance real. [MEDIDA PENDIENTE: primer byte que mueve el motor]
[MEDIDA PENDIENTE: tiempo de parada] [MEDIDA PENDIENTE: alcance en metros]

Si estas jugando con el mismo modulo, el codigo y la documentacion tecnica
estan enlazados al final. Y si encuentras una revision del receptor que se
comporte distinto, escribeme: es justo el tipo de dato que falta.

---

## 4. Notas de publicacion

* Etiquetas: LEGO tecnico, Mould King, Bluetooth LE, Python, robotica, ingenieria inversa.
* Enlace interno: la documentacion tecnica y el repositorio de codigo.
* Las tres medidas pendientes se rellenan despues de las pruebas P4, P6 y P8.
* Si el articulo se publica antes de las pruebas, quitar la frase de las medidas y dejar solo la invitacion a escribir.
* Revisar que no queden guiones largos ni emoticonos al pegar en el gestor del blog.
