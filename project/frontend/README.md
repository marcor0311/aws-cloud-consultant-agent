# Interfaces de la consultora

## Operación de agentes

### Presentación en vivo

Inicia `make backend` y `make workflow` en terminales separadas, con el
PostgreSQL y las credenciales privadas del proyecto. Para la generación
autorizada durante la presentación, inicia el worker con
`WORKFLOW_INFERENCE_ENABLED=1 make workflow`. Asegúrate de tener la sesión de
ChatGPT autorizada y el capturador de transcripción de Meet preparado.

Ejecuta `make dashboard-e2e` y abre
[Operación de agentes](http://127.0.0.1:8765/operacion-agentes/). Si el puerto está ocupado, usa
`make dashboard-e2e DASHBOARD_PORT=8766` y abre el dashboard en el 8766. Indica el código de un cliente ya registrado, confirma el
código recibido por Gmail y describe el horario en el chat. Ollama local
interpreta el día y la hora con el modelo de `DASHBOARD_OLLAMA_MODEL`
(`qwen3:1.7b-q4_K_M` por defecto). El MCP comprueba ese horario en Google
Calendar y el usuario confirma la cita. Inicia Ollama en localhost:11434 y
ten preparado el modelo local antes del recorrido. El dashboard
muestra el enlace a la reunión real de Google Meet. Al finalizar la reunión,
la transcripción capturada alimenta el worker. En el panel del expediente
puedes descargar los documentos y aprobar la revisión vigente.

Usa `make dashboard-e2e CASE=<id>` para retomar un expediente registrado. El
dashboard muestra los traspasos guardados en PostgreSQL. Continúa la apertura,
la junta de Slack, GitHub y las etapas siguientes con las herramientas
operativas de sus agentes.

### Ensayo sin proveedores externos

Desde la raíz, ejecuta `make dashboard-offline` y abre
[el dashboard 2D](http://127.0.0.1:8765/operacion-agentes/). Usa los entornos
de `make setup-backend` y `make setup-agent`. Si el servidor estático de la
oficina ya usa el puerto 8765, ciérralo antes de iniciar el ensayo.

1. Escribe y confirma el código de cliente visible en el chat. Copia el OTP de la
   **Bandeja de prueba**, pide el día y la hora de la reunión y pulsa **Confirmar cita**
   cuando el agente ofrezca el espacio. La hora es de Costa Rica. La invitación
   aparece en la bandeja después de confirmar.
2. Escribe una o dos necesidades del cliente para simular la reunión. El agente
   genera los insumos y abre su vista de revisión. Puedes escribir el resumen
   revisado o, al pasar a su revisión, el guion revisado. Pulsa **Aprobar presentación**
   y luego **Aprobar guion y entregar** para enviar la revisión a Dirección.
3. Registra cuatro votos **Sí** en la junta de prueba. Indica la posición en cola
   y el presupuesto en USD, selecciona un arquitecto disponible y confirma la
   apertura. El **Recibo de Arquitectura** muestra el repositorio de prueba y
   permite abrir el contenido completo del issue asignado.

El dashboard y LiveKit consumen las mismas herramientas MCP de agenda.
Para preparación y apertura, el dashboard invoca los servidores MCP existentes
sobre el expediente de prueba. La voz operativa sigue disponible con `make agent`
y su configuración autorizada. El ensayo visual ejecuta el recorrido por texto.

El ensayo usa LangGraph, archivos y SQLite locales. El código y la invitación
se muestran en la bandeja de prueba. La transcripción se genera a partir del
texto del chat. Las necesidades se citan literalmente. El presupuesto y el plazo
quedan por confirmar en los insumos. Calendar, correo, Meet, Slack y GitHub son
simulados. El repositorio, los documentos y el issue de prueba se materializan en
archivos locales. Cada arranque inicia un expediente nuevo. `make test-e2e` ejecuta este
recorrido con Chromium y el recorrido offline de LiveKit.

El mapa de escritorio abarca las seis etapas. Selecciona un nodo y pulsa
**Ver recorrido** para consultar sus pasos y responsables. Cuando el expediente
espera a una persona, el mapa resalta esa conexión y **Responder** abre el chat.
Los traspasos se iluminan al registrarse. El ensayo ejecuta Agenda y preparación
y Apertura hasta la asignación en Arquitectura.

## Oficina virtual 3D

La vista histórica muestra la consultora en 3D. La interfaz inicial muestra únicamente la oficina, el selector de espacios y los controles. Los rótulos están desactivados por defecto.

Seleccionar una oficina muestra un encuadre cercano de su interior, ajustándose al tamaño de la pantalla. La puerta, su marco y la pared de entrada permanecen visibles en todas las vistas. El monitor y el teclado permanecen centrados. La placa compacta de metal cepillado, con texto negro en negrita y base metálica fina, queda más adelante del monitor, con separación entre ambas piezas.

Desde la raíz del repositorio:

```sh
make frontend
```

Abrir `http://127.0.0.1:8765/office-dashboard.html` en la vista web del IDE. No requiere iniciar la API ni configurar credenciales. Three.js se carga desde jsDelivr y requiere conexión y WebGL.

## Distribución y circulación

La oficina ocupa una única planta con un pavimento continuo, cerramiento exterior, ventanas y divisiones interiores conectadas. La zona de café y la pizarra se integran en la pared posterior. Los ventanales exteriores son paños continuos, con apoyos en las esquinas. Las oficinas privadas tienen paredes opacas, estanterías y una selección de libros, láminas y objetos propios de cada área. La sala de juntas conserva su cerramiento de vidrio. No hay plataformas por área.

Se conserva el layout aprobado: árbol central de copa compacta y redondeada, bancos curvos alrededor y una mesa comunal longitudinal en orientación vertical. Las seis sillas tapizadas, el roble claro y la alimentación integrada se mantienen. No se añaden plataformas ni piezas que bloqueen los accesos.

Cada oficina tiene una planta de follaje lleno en la esquina interior junto a la entrada, separada de la estantería y de las hojas correderas, una credenza baja, una alfombra de trama fina y una silla de visita compacta frente al escritorio. La silla queda desplazada respecto al acceso. Durante cada visita, la nube se eleva antes de aproximarse a la silla, descansa sobre ella mirando al escritorio y vuelve al punto despejado antes de reanudar el circuito.

Las áreas laterales de concentración y conversación añadidas durante la exploración se han retirado, junto con sus controles y paradas. La fachada de acceso se alinea con el frente de las primeras oficinas; se elimina la franja residual y los tramos bajos junto a la entrada. Las oficinas privadas mantienen paredes, estanterías y personalidad, y la sala de juntas conserva el vidrio.

La cubierta y las partes superiores de las fachadas próximas a la cámara se omiten visualmente para ver el interior; la geometría completa sigue participando en la navegación. Las puertas correderas dobles y los pasillos laterales se mantienen despejados. El agente visita siete destinos sobre rutas A* calculadas desde las geometrías de la oficina. El radio de paso es de 0,8 unidades e incluye paredes, muebles y los paneles de las puertas tanto abiertos como en movimiento. Los segmentos suavizados vuelven a comprobarse con el mismo margen; el agente espera si una hoja todavía obstruye el paso.

El agente es una nube flotante de volumen continuo, con ojos discretos y una expresión suave. No tiene bolso, zapatos, extremidades, tablet ni otros accesorios. Mantiene un movimiento lento y parpadeo ocasional. Se detiene en zonas libres y ajusta su altura de flotación al suelo y las alfombras; no intenta ocupar sillas.

## Archivos

- `office-dashboard.html`: entrada de la oficina.
- `src/office-dashboard.css` y `src/office-dashboard.js`: interfaz, controles y errores.
- `src/office-scene.js`: distribución, iluminación, puertas y recorrido.
- `src/office-navigation.js`: planificación y comprobación de circulación.
- `src/office-assets.js`: materiales, mobiliario, vegetación y pantallas.
- `src/office-plant.js`: planta de interior con hojas curvas y follaje denso.
- `src/office-seat-motion.js`: aproximación, descanso y regreso de la nube desde las sillas de visita.
- `src/commons-space.js`: mesa comunal vertical y bancos alrededor del árbol central.
- `src/commons-seating.js`: modelos reutilizables de sillas y butacas tapizadas.
- `src/cloud-agent.js`: modelo y animación del agente.

Los controles permiten acercar, alejar, restablecer, mirar desde arriba, alternar rótulos, seguir al agente y pausar. Girar la cámara o seleccionar otra área sale del seguimiento. La ayuda se abre solo al solicitarla. La preferencia de movimiento reducido inicia el agente en pausa; la animación se suspende en pestañas ocultas.

## Verificación

La suite automatizada se concentra en agentes, persistencia y handoffs; se
eliminaron las pruebas aisladas de navegación y asientos. Los cambios de
distribución se revisan en navegador recorriendo el circuito completo, incluidas
las salidas de las oficinas y las visitas a las sillas.

Las referencias visuales seleccionadas se reúnen en [REFERENCIAS.md](REFERENCIAS.md). La búsqueda mantiene como base el árbol central, los asientos alrededor y la mesa vertical; las posibles incorporaciones se estudian en los márgenes del espacio común.

Los JS y CSS están en `src/`; `assets/cloud-agent.svg` es el icono estático.
La estructura no requiere compilación y conserva la URL de entrada existente.
