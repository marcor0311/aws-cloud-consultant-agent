Stuart: Buenas tardes, ¿cómo están? ¿Me escuchan bien? Muchas gracias por sacar el espacio. Tenemos treinta minutos reservados para entender todo lo relacionado con Lindora Run. La idea es salir de esta reunión con suficiente información para prepararles una propuesta completa de infraestructura y servicios en AWS.

Mariana Solano: Buenas tardes, Stuart. Sí, lo escuchamos perfectamente. Mucho gusto, yo soy Mariana Solano, gerente de Mercadeo y Experiencias Deportivas de Nike Costa Rica. Soy la responsable del proyecto Lindora Run, tanto de la parte comercial como del presupuesto y de la aprobación de las entregas.

Andrés Villalobos: Buenas, mucho gusto. Mi nombre es Andrés Villalobos, soy coordinador de Tecnología y Sistemas de Información. Yo tengo a cargo las integraciones, la seguridad de los sistemas y la coordinación técnica con nuestros proveedores. También voy a ser el contacto para todo lo relacionado con los accesos.

Stuart: Excelente. Yo soy Stuart, Engagement Manager de la consultora. Hoy primero de diciembre de 2026 vamos a levantar todos los requerimientos porque entiendo que, por temas de agenda, esta es la única reunión de descubrimiento que vamos a tener. Entonces, cuéntenme un poquito de qué trata Lindora Run.

Mariana Solano: Bueno, Lindora Run es una carrera recreativa y competitiva que vamos a organizar en asociación con Gatorade, acá en Costa Rica. Vamos a tener diferentes categorías de participación y necesitamos una plataforma web donde las personas puedan registrarse, pagar su inscripción, recibir su comprobante y consultar la información correspondiente a su participación.

Stuart: Perfecto. ¿La plataforma está dirigida únicamente a personas de Costa Rica o esperan recibir inscripciones de otros países? Y también quisiera entender qué problema están tratando de resolver con respecto a la manera en que actualmente organizan este tipo de actividades.

Mariana Solano: Principalmente Costa Rica, aunque también aceptaremos corredores extranjeros que quieran venir a participar. No vamos a operar comercialmente en otros países. El público son corredores aficionados y profesionales mayores de dieciocho años. La página estará en español y los cobros se realizarán en colones costarricenses, independientemente de la nacionalidad del participante.

Andrés Villalobos: Actualmente usamos formularios en línea, archivos de Excel y un sistema administrativo instalado en nuestras oficinas. Los pagos se verifican bastante manualmente y compartimos archivos con los socios comerciales. Eso funciona para actividades pequeñas, pero no para una carrera de este tamaño. El problema es la cantidad de trabajo manual y la posibilidad de duplicar registros.

Stuart: Entendido. Entonces estamos hablando de una plataforma centralizada para inscripciones, pagos, comprobantes y consultas, con operación comercial exclusivamente en Costa Rica. Ahora, para ustedes, ¿qué tendría que pasar para considerar que este proyecto fue exitoso? Me gustaría que definiéramos resultados que podamos medir objetivamente.

Mariana Solano: Lo principal es que podamos procesar por lo menos ocho mil inscripciones pagadas durante la campaña. También queremos eliminar prácticamente toda la conciliación manual. Nuestra meta es que el noventa y nueve por ciento de las inscripciones pagadas se concilien automáticamente, sin que alguien tenga que estar revisando los depósitos uno por uno.

Andrés Villalobos: Y desde el punto de vista técnico, necesitamos que el noventa y cinco por ciento de las solicitudes habituales de la página respondan en menos de dos segundos, incluso durante los picos definidos. Ahí excluiríamos el tiempo que una persona permanece en la pantalla del proveedor de pagos o digitando información.

Stuart: De acuerdo. Entonces tenemos tres indicadores de éxito: ocho mil inscripciones pagadas como mínimo, noventa y nueve por ciento de conciliación automática y un percentil noventa y cinco de tiempo de respuesta inferior a dos segundos. Entiendo que el primero es comercial y los otros dos tienen componentes técnicos.

Mariana Solano: Sí, correcto. No esperamos que la consultora sea responsable de conseguir los corredores. Eso nos corresponde a nosotros. Pero necesitamos que la infraestructura permita llegar a esos números sin convertirse en una limitante para el negocio, especialmente el último día de inscripciones.

Stuart: Buenísimo. Pasemos al alcance. Quisiera separar lo que ustedes necesitan que entregue nuestra consultora de lo que van a desarrollar internamente o mediante otros proveedores. ¿Están buscando solamente un diseño de arquitectura o también necesitan que nosotros implementemos la infraestructura y la dejemos funcionando?

Andrés Villalobos: Necesitamos las dos cosas. Ocupamos el diseño completo de arquitectura en AWS, una estimación de costos basada en los volúmenes que vamos a conversar, toda la infraestructura como código utilizando Terraform y la puesta en marcha de los ambientes. Queremos un ambiente de pruebas y uno de producción, configurados, documentados y operativos.

Mariana Solano: La programación de la página web la va a realizar un proveedor de desarrollo que contratamos por separado. Ellos también van a trabajar la experiencia de usuario, el formulario de inscripción y las funcionalidades comerciales. Nosotros aportamos los contenidos, las condiciones de participación, las categorías, los precios y todo el material gráfico de la carrera.

Andrés Villalobos: También necesitamos que la consultora configure las bases de datos en la nube, los mecanismos de respaldo, monitoreo, alertas, seguridad y escalamiento. La conectividad segura con los sistemas locales de Gatorade y los nuestros debe quedar implementada. El código que transforma los datos y realiza las integraciones será responsabilidad del proveedor de desarrollo.

Stuart: Para que no haya interpretaciones distintas, quedarían fuera de nuestro alcance la programación funcional de la página, el diseño gráfico, la administración comercial de la carrera, la atención a corredores, la modificación de los sistemas locales, la contratación de proveedores de pago y los trámites tributarios o legales. ¿Estamos de acuerdo?

Mariana Solano: Sí. También queda fuera la compra de computadoras, servidores físicos, equipos de red y dispositivos para el día del evento. Necesitamos que ustedes trabajen sobre la infraestructura de nube y nos acompañen en su operación, pero no que se encarguen de organizar la carrera físicamente.

Andrés Villalobos: Correcto. Como entregables esperamos los dos ambientes, los diagramas de arquitectura, la estimación de costos, el repositorio de Terraform, los procedimientos de recuperación y operación, las pruebas de infraestructura y una sesión de transferencia de conocimiento. Todo debe quedar bajo una cuenta de AWS propiedad de nosotros.

Stuart: Perfecto. Hablemos del presupuesto. Me interesa conocer el monto completo que tienen autorizado para el proyecto y cuánto corresponde específicamente a esta etapa de infraestructura, sin mezclarlo con la programación de la plataforma ni con los gastos que tendrán después de publicarla.

Mariana Solano: Tenemos cincuenta mil dólares estadounidenses para el desarrollo y la implementación del sistema completo. Adicionalmente, tenemos diez mil dólares para el consumo de nube y el mantenimiento durante los dos meses que estará funcionando públicamente. En total, el presupuesto tecnológico autorizado para Lindora Run es de sesenta mil dólares.

Stuart: De esos cincuenta mil dólares iniciales, ¿cuánto podemos considerar disponible para los servicios profesionales de nuestra consultora? Necesito un número concreto para poder dimensionar la propuesta y no presentarles algo que termine compitiendo con el presupuesto del equipo de programación.

Mariana Solano: Catorce mil dólares para el diseño y la implementación de infraestructura en AWS, y treinta y seis mil dólares para la programación del sistema. Todos esos montos son topes presupuestarios e incluyen los impuestos que correspondan. Yo tengo la autoridad para aprobarlos y autorizar los pagos correspondientes.

Stuart: Muy bien. Queda entonces un presupuesto total de sesenta mil dólares, con catorce mil asignados a nuestra implementación inicial. Respecto a la forma de pago de esos catorce mil, ¿ustedes tienen alguna política establecida para contratar servicios profesionales de este tipo?

Mariana Solano: Sí, normalmente trabajamos con tres tractos. El primero sería del treinta por ciento contra la firma del contrato, el segundo del cuarenta por ciento contra la entrega funcional del ambiente de pruebas y el tercero del treinta por ciento contra la aceptación definitiva de la infraestructura de producción.

Stuart: Perdón, Mariana, se entrecortó un poquito la señal. ¿Me puede repetir el porcentaje del segundo tracto? Escuché treinta, después no escuché bien el número y finalmente treinta.

Mariana Solano: Cuarenta por ciento el segundo. En montos serían cuatro mil doscientos dólares el primero, cinco mil seiscientos dólares el segundo y cuatro mil doscientos dólares el último. Las fechas de pago serían el cuatro de diciembre, el veintidós de diciembre y el quince de enero, respectivamente.

Stuart: Perfecto, cuatro mil doscientos, cinco mil seiscientos y cuatro mil doscientos dólares. Los pagos del segundo y tercer tracto están sujetos a que las entregas correspondientes hayan sido revisadas satisfactoriamente. Y esos tres pagos cubren únicamente los catorce mil dólares de implementación inicial.

Mariana Solano: Exactamente. Los gastos de consumo y mantenimiento se manejan aparte, de manera mensual. Yo autorizo los tres pagos de implementación y nuestro departamento financiero ejecuta las transferencias. No necesitamos ninguna aprobación adicional de la organización para contratar dentro de ese monto.

Stuart: Excelente. Ahora, en cuanto al cronograma, ¿cuándo necesitan ver los primeros avances? También necesito que me indiquen la fecha límite para entregarles la infraestructura, cuándo publican la plataforma y, obviamente, cuándo se realiza la carrera para trabajar hacia atrás desde esas fechas.

Andrés Villalobos: El once de diciembre de 2026 necesitamos tener el primer avance de arquitectura y la estimación preliminar de costos. El veintidós de diciembre necesitamos el ambiente de pruebas funcionando para empezar las integraciones. La entrega técnica definitiva de producción y toda la documentación debe quedar lista el quince de enero de 2027.

Mariana Solano: La publicación está programada para el dieciocho de enero de 2027 y la carrera será el domingo veintiuno de febrero de 2027. Esas dos fechas son inamovibles porque ya tenemos compromisos publicitarios, acuerdos con nuestro socio comercial y reservaciones relacionadas con la logística del evento.

Stuart: ¿Y hasta cuándo necesitan mantener la plataforma disponible? Entiendo que quieren recibir inscripciones incluso el propio día de la carrera, pero probablemente necesiten algunas funcionalidades después, como la consulta de comprobantes, la atención de reclamos o la descarga de información administrativa.

Mariana Solano: Sí, exactamente. Las inscripciones cierran a las nueve de la mañana del veintiuno de febrero. Después solamente quedan habilitadas las consultas y funciones administrativas. La plataforma estará publicada desde el dieciocho de enero hasta el diecisiete de marzo de 2027, inclusive. Son los dos meses que tenemos presupuestados.

Andrés Villalobos: Para nosotros también es inamovible la entrega del quince de enero porque necesitamos esos días antes de publicar para hacer las verificaciones finales con el desarrollador. Los avances del once y del veintidós de diciembre son compromisos de entrega que necesitamos respetar para no atrasar las integraciones.

Stuart: Bien. Primer avance el once de diciembre, ambiente de pruebas el veintidós, entrega definitiva el quince de enero, publicación el dieciocho de enero y carrera el veintiuno de febrero. Cierre de la plataforma el diecisiete de marzo. Ahora quisiera entender los volúmenes de utilización esperados durante un día normal.

Mariana Solano: En un día normal estamos estimando cinco mil visitas a la página web. Eso incluye gente que entra únicamente a consultar información, gente que regresa varias veces para revisar las categorías y personas que finalmente hacen una inscripción. Calculamos que esas cinco mil visitas equivalen aproximadamente a cuatro mil usuarios distintos por día.

Stuart: Perfecto, porque para dimensionar correctamente necesitamos distinguir visitas, usuarios únicos e inscripciones. Esas cinco mil visitas no son cinco mil transacciones de pago. ¿Tienen alguna proyección de crecimiento a tres, seis y doce meses, aunque la operación que estamos contratando inicialmente sea únicamente de dos meses?

Andrés Villalobos: Sí. La plataforma podría reutilizarse para futuras actividades deportivas. Proyectamos un crecimiento del quince por ciento a tres meses, treinta por ciento a seis meses y cincuenta por ciento a doce meses, siempre tomando como referencia los cuatro mil usuarios diarios iniciales y suponiendo que se habilite nuevamente para otras campañas.

Stuart: Eso nos daría cuatro mil seiscientos usuarios diarios a tres meses, cinco mil doscientos a seis meses y seis mil a doce meses. Entiendo que son capacidades futuras para considerar en el diseño y no una autorización para mantener encendidos los recursos después del diecisiete de marzo.

Mariana Solano: Sí, correcto. No tenemos presupuesto aprobado para operar durante todo el año. Queremos que la plataforma sea reutilizable, pero cualquier campaña posterior deberá tener su propio presupuesto. No queremos pagar infraestructura ociosa durante los meses en que no tengamos ninguna actividad.

Stuart: De acuerdo. Hablemos ahora de los picos de demanda. Me gustaría que diferenciemos tres momentos: el lanzamiento de la plataforma, el día anterior a la carrera y el propio día de la carrera. ¿Cuántas visitas y usuarios esperan en cada uno de esos escenarios?

Mariana Solano: El dieciocho de enero, cuando publiquemos la página, esperamos ocho mil visitas y aproximadamente seis mil quinientos usuarios distintos. El veinte de febrero, que es el día anterior a la carrera, esperamos veinte mil visitas durante todo el día. Ese sería nuestro día con mayor cantidad acumulada de visitas.

Andrés Villalobos: Para ese veinte de febrero estimamos dieciséis mil usuarios distintos. El pico más fuerte estaría entre las cinco y las nueve de la noche, con alrededor de seiscientos cincuenta usuarios simultáneos. La demanda estará bastante distribuida porque las personas van a estar revisando información y completando inscripciones durante todo el día.

Mariana Solano: Y el propio día de la carrera esperamos un pico de quince mil visitas, principalmente en la mañana, porque vamos a mantener abiertas las inscripciones hasta las nueve. Mucha gente va a entrar desde el teléfono en un período muy corto, incluyendo personas que ya están cerca del lugar del evento.

Stuart: Perdón que la interrumpa, Mariana. Cuando hablamos de esas quince mil visitas, ¿son el total de todo el domingo o son quince mil concentradas en unas horas? Se lo pregunto porque anteriormente mencionaron veinte mil visitas el sábado y necesito entender cuál escenario representa la mayor exigencia técnica.

Mariana Solano: Son quince mil visitas concentradas entre las seis y las ocho de la mañana del domingo veintiuno de febrero. Para todo ese domingo calculamos dieciocho mil visitas y catorce mil usuarios distintos. Entonces el sábado tiene más visitas acumuladas, pero el domingo tiene el pico más fuerte.

Andrés Villalobos: Exactamente. Para esas dos horas del domingo necesitamos soportar hasta mil ochocientos usuarios simultáneos. El lanzamiento del dieciocho de enero tendría cuatrocientos simultáneos entre las doce del mediodía y las dos de la tarde. En condiciones normales esperamos aproximadamente ciento cincuenta usuarios conectados al mismo tiempo.

Stuart: Perfecto. Entonces dimensionaremos para cinco mil visitas habituales, veinte mil visitas acumuladas el día anterior y quince mil visitas concentradas en dos horas el día de la carrera, con un máximo de mil ochocientos usuarios concurrentes. Los horarios que mencionamos corresponden todos a la hora de Costa Rica.

Mariana Solano: Sí, esos son los números definitivos para presupuestar. La página tiene que permitir que las personas se inscriban durante ese pico, no solamente mostrarles información. Sería un problema bastante serio que tengamos una página informativa funcionando, pero que el proceso de inscripción esté caído.

Stuart: Clarísimo. Pasemos a disponibilidad. ¿La plataforma debe funcionar únicamente en horario comercial o necesitan que las personas puedan ingresar y realizar sus inscripciones durante las veinticuatro horas? ¿Existe algún compromiso formal de disponibilidad que hayan comunicado al negocio o que quieran asumir con los participantes?

Andrés Villalobos: Necesitamos operación veinticuatro horas al día, siete días a la semana, incluyendo feriados, desde la publicación hasta el cierre. El compromiso de disponibilidad será del noventa y nueve coma nueve por ciento mensual. No queremos ventanas de mantenimiento que impliquen interrupciones visibles durante las fechas de mayor demanda.

Stuart: Correcto. El noventa y nueve coma nueve por ciento permite aproximadamente cuarenta y tres minutos de indisponibilidad en un período de treinta días. ¿Ese indicador incluye la infraestructura y las funcionalidades propias de la plataforma? Porque también tendremos dependencias externas que podrían presentar interrupciones.

Mariana Solano: Sí. Ese compromiso aplica a la plataforma que administramos nosotros, incluyendo sus funciones propias. Las interrupciones atribuibles exclusivamente a proveedores externos se registrarán por separado. El usuario debe poder consultar la página y conocer el estado de su inscripción aunque una integración externa esté temporalmente fuera de servicio.

Stuart: Entendido. Ahora, supongamos que tenemos una falla importante, no solamente una página lenta, sino una pérdida de componentes de infraestructura. Necesito definir dos cosas por separado: cuánto tiempo pueden tolerar que el servicio esté interrumpido y cuánta información reciente podrían aceptar perder después de una recuperación.

Andrés Villalobos: Para el tiempo de recuperación, el RTO, necesitamos un máximo de sesenta minutos. Para el punto de recuperación, el RPO, aceptamos una pérdida máxima de cinco minutos de información no crítica, como registros de navegación, sesiones que todavía no se han completado o información temporal de un formulario.

Mariana Solano: Pero las inscripciones confirmadas no se pueden perder nunca. Tampoco los pagos aprobados, los comprobantes tributarios emitidos ni la relación entre un pago y la inscripción correspondiente. Si una persona recibió una confirmación de nosotros, tiene que existir un respaldo que permita recuperar esa operación completa.

Stuart: De acuerdo. Entonces el RPO general es de cinco minutos, pero para las operaciones comerciales confirmadas el requisito es pérdida cero. Eso implica que debemos coordinar con el desarrollador para que una confirmación solamente se emita después de persistir la operación de manera durable y verificable, ¿correcto?

Andrés Villalobos: Sí. Necesitamos redundancia entre zonas y una estrategia de recuperación regional. Para las operaciones confirmadas queremos un registro durable independiente de la base principal antes de confirmar al usuario, además de conciliación con el proveedor de pagos. Debemos probar esa recuperación. El RTO de sesenta minutos también aplica al escenario de falla regional.

Stuart: Perfecto. Ahora quiero entrar al tema de datos porque tenemos una asociación comercial y sistemas externos involucrados. ¿Qué información van a capturar de los corredores, qué información tiene que almacenarse en AWS y qué información, por políticas internas, no puede salir de sus sistemas locales?

Mariana Solano: Vamos a capturar nombre completo, identificación, correo electrónico, teléfono, nacionalidad, fecha de nacimiento, categoría de participación y contacto de emergencia. También tendremos estados de pago y datos necesarios para emitir los comprobantes electrónicos. No estamos solicitando expedientes médicos ni información clínica de los participantes en esta plataforma.

Andrés Villalobos: Esos datos de inscripción pueden almacenarse en AWS, debidamente cifrados. Los números completos de tarjetas, códigos de seguridad y credenciales bancarias nunca deben pasar por nuestra aplicación. Eso lo maneja el proveedor de pagos. Los registros contables generales, las planillas y los expedientes históricos de clientes permanecen exclusivamente en nuestros sistemas locales.

Stuart: Y con Gatorade, específicamente, ¿qué datos están autorizados a replicar? Entiendo que necesitan enviar información desde la base de datos en la nube hacia una base de datos instalada físicamente en sus oficinas, pero quisiera delimitar si hablamos de una copia completa o de un conjunto específico.

Mariana Solano: Es una copia del conjunto de datos operativos y de reporting fiscal de la carrera. Incluye identificador de inscripción, categoría, fecha, estado del pago, importe, impuestos, número y clave del comprobante electrónico y estado ante Hacienda. Gatorade no necesita recibir identificaciones personales, teléfonos, correos ni datos de contactos de emergencia.

Andrés Villalobos: Los terceros autorizados para recibir datos son Gatorade, con esa limitación, el proveedor de pagos para procesar las transacciones y Hacienda para la información tributaria legalmente requerida. AWS será nuestro proveedor de procesamiento y alojamiento. No autorizamos enviar las bases de datos a otras plataformas de análisis o publicidad.

Stuart: ¿Tienen alguna restricción geográfica sobre dónde debe residir la información? Lo pregunto porque necesitamos seleccionar la región principal de AWS y, considerando el requisito de recuperación regional, también tendríamos que contemplar una segunda región autorizada para almacenar respaldos y registros críticos.

Andrés Villalobos: Nuestra región preferida para producción es Virginia del Norte, us-east-1. Autorizamos Ohio, us-east-2, exclusivamente para recuperación ante desastres. Los datos alojados en la nube deben permanecer en Estados Unidos, dentro de esas dos regiones. Las copias autorizadas en sistemas locales de Nike y Gatorade permanecerán en Costa Rica.

Mariana Solano: Correcto. Los datos personales deben exportarse a nuestros sistemas antes del cierre de la plataforma. Conservaremos localmente la información durante los períodos legales que correspondan. Los recursos de nube y sus copias deberán eliminarse al finalizar el servicio, después de comprobar que los archivos de entrega estén completos.

Stuart: Excelente. Pasemos entonces a los costos recurrentes. Ustedes mencionaron diez mil dólares adicionales para los dos meses de operación. Necesitamos separar lo que corresponde al consumo directo de servicios de AWS de lo que corresponde al mantenimiento técnico y al acompañamiento de nuestra consultora.

Mariana Solano: Tenemos seis mil dólares para consumo de AWS durante los dos meses, o sea, tres mil dólares mensuales. Para mantenimiento y soporte tenemos cuatro mil dólares durante los dos meses, equivalentes a dos mil dólares mensuales. Entre ambos conceptos tenemos un máximo de cinco mil dólares por mes.

Andrés Villalobos: El consumo incluye procesamiento, almacenamiento, bases de datos, tráfico, conectividad, monitoreo, respaldos, seguridad y los componentes de recuperación regional. El mantenimiento incluye atención de incidentes, actualizaciones de infraestructura, revisión de alertas, optimización de costos y acompañamiento operativo. El consumo previo a la publicación debe estar contemplado en los catorce mil dólares iniciales.

Stuart: Perfecto. Los períodos mensuales serán del dieciocho de enero al diecisiete de febrero y del dieciocho de febrero al diecisiete de marzo. Los dos mil dólares de soporte de cada período se facturan al inicio y el consumo de AWS se paga directamente según la facturación correspondiente.

Mariana Solano: Sí. Las comisiones del proveedor de pagos y otros gastos comerciales no forman parte de esos diez mil dólares. Necesitamos alertas de presupuesto al alcanzar el setenta y cinco por ciento y el noventa por ciento del límite mensual de consumo de AWS. Cualquier aumento requiere mi autorización previa.

Stuart: Muy bien. Sobre el soporte posterior a la publicación, ¿qué horario de atención requieren? También necesitamos definir tiempos máximos de primera respuesta para incidentes críticos y menores, porque eso es diferente del tiempo máximo de recuperación que acordamos anteriormente.

Andrés Villalobos: El soporte ordinario será de lunes a viernes, de ocho de la mañana a cinco de la tarde, hora de Costa Rica. Para incidentes críticos necesitamos disponibilidad veinticuatro siete y una primera respuesta en un máximo de quince minutos. Para incidentes menores aceptamos cuatro horas hábiles como máximo.

Mariana Solano: Adicionalmente, necesitamos acompañamiento técnico activo durante el lanzamiento, el veinte de febrero entre las cinco y las nueve de la noche y el veintiuno de febrero entre las cinco y las diez de la mañana. Ese acompañamiento debe estar incluido dentro de los dos mil dólares mensuales de soporte.

Stuart: De acuerdo. Quince minutos para incidentes críticos, cuatro horas hábiles para menores y cobertura especial en los horarios indicados. Consideraremos crítico cualquier incidente que impida inscripciones, pagos o acceso general a la plataforma. Ahora revisemos las integraciones una por una, comenzando por el proveedor de pagos.

Andrés Villalobos: El proveedor de pagos tiene una API REST sobre HTTPS y utiliza notificaciones mediante webhooks para confirmar las transacciones. Si el servicio se cae, la inscripción queda pendiente de pago y se permite reintentar sin generar cobros duplicados. Yo entrego la documentación, credenciales y acceso al ambiente de pruebas el siete de diciembre.

Stuart: Perfecto. La siguiente integración es Hacienda. Ustedes mencionaron que necesitan consumir su API para reporting. ¿Estamos hablando del envío y la consulta de comprobantes electrónicos, además de recuperar sus estados para construir los reportes de las inscripciones y los impuestos correspondientes a la carrera?

Andrés Villalobos: Sí, exactamente. El sistema debe consumir directamente la API de comprobantes electrónicos de Hacienda mediante HTTPS y los mecanismos de autenticación establecidos por Hacienda. Necesitamos enviar comprobantes, consultar su aceptación o rechazo y generar reportes diarios de montos, impuestos y estados tributarios. Si Hacienda está indisponible, conservamos las operaciones pendientes y reintentamos automáticamente, respetando los plazos legales. Yo entrego la documentación, certificados, credenciales y accesos de pruebas el nueve de diciembre.

Mariana Solano: También necesitamos que esos resultados lleguen a nuestro sistema administrativo y contable, que tenemos instalado localmente. No queremos descargar archivos manualmente todos los días. La información que necesitamos ahí son las inscripciones pagadas, los ingresos, los impuestos, las facturas y los estados de conciliación. El cierre contable sigue siendo responsabilidad nuestra.

Andrés Villalobos: Ese sistema interno tiene una API REST que solamente está disponible dentro de nuestra red. Necesitamos conectividad privada mediante una VPN entre AWS y nuestras oficinas. Si el sistema interno se cae, la información permanece en una cola y se sincroniza cuando vuelva a estar disponible. Yo entrego accesos, documentación y ambiente de pruebas el diez de diciembre.

Stuart: Perfecto. Nos queda la integración con la base de datos local de Gatorade. ¿Qué tecnología utilizan y cómo esperan recibir la copia de información? También quisiera confirmar cada cuánto debe actualizarse esa copia y si una falla de conectividad con Gatorade puede detener las inscripciones.

Andrés Villalobos: Ellos utilizan SQL Server on premise. Necesitamos una VPN de sitio a sitio desde AWS y un proceso de replicación unidireccional de los datos autorizados, incluyendo la información de reporting que obtenemos de Hacienda. La sincronización debe realizarse como máximo cada cinco minutos cuando exista conectividad. Si Gatorade está fuera de línea, almacenamos los cambios pendientes y los enviamos posteriormente sin duplicarlos. Las inscripciones no deben detenerse por esa dependencia.

Stuart: Bien. Entonces tendremos cuatro integraciones: pagos, Hacienda, sistema administrativo interno y base de datos de Gatorade. Nuestra consultora configura la conectividad, seguridad, infraestructura y recursos necesarios para las colas; el desarrollador programa los conectores. ¿Usted también será el responsable de conseguir los accesos, documentación y ambiente de pruebas de Gatorade?

Andrés Villalobos: Sí, yo entrego todo eso el diez de diciembre. El usuario de base de datos tendrá permisos limitados sobre las tablas destinadas a Lindora Run. Gatorade no podrá modificar nuestra base de datos en AWS. Todas las integraciones deberán probarse con datos ficticios, incluyendo interrupciones, reintentos y recuperación de información pendiente.

Stuart: Excelente. Para cerrar, necesitamos establecer la aceptación de los entregables, los riesgos y cualquier información que todavía esté pendiente. ¿Quién revisará los avances y qué condiciones debemos cumplir para que ustedes autoricen formalmente la recepción de nuestra infraestructura el quince de enero?

Mariana Solano: Andrés revisa técnicamente los avances y yo doy la aceptación formal por escrito. Necesitamos los ambientes funcionando, los diagramas, Terraform reproducible, la documentación, la transferencia de conocimiento, las cuatro integraciones verificadas conjuntamente con el desarrollador y una estimación de consumo que no supere los tres mil dólares mensuales. Las ocho mil inscripciones son una meta comercial, no una condición de aceptación de infraestructura.

Andrés Villalobos: También vamos a exigir una prueba de carga con mil ochocientos usuarios simultáneos durante dos horas, verificando el objetivo de respuesta inferior a dos segundos para el noventa y cinco por ciento de las solicitudes. Debemos demostrar el RTO y el RPO acordados, recuperar las operaciones confirmadas y verificar los controles de seguridad sin vulnerabilidades críticas o altas pendientes. Los riesgos principales son la saturación, las dependencias externas y los atrasos del desarrollador. Me queda una pregunta abierta: ¿cuál será la dirección IP pública definitiva del extremo VPN de Gatorade? Yo respondo por correo el ocho de diciembre.

Mariana Solano: De negocio vemos riesgos por atrasos de proveedores, disponibilidad limitada de nuestro equipo en diciembre y cumplimiento de la normativa de protección de datos. La segunda y última pregunta abierta es cuál será la redacción definitiva del consentimiento y del aviso de privacidad relacionado con el intercambio de información con Gatorade. Yo soy responsable de obtener esa aprobación y enviarle el texto definitivo el nueve de diciembre. Mientras tanto, mantenemos las restricciones de datos acordadas hoy.

Stuart: Perfecto. Para confirmar antes de despedirnos: sesenta mil dólares totales, cincuenta mil de implementación, divididos en treinta y seis mil de programación y catorce mil de infraestructura. Diez mil adicionales para dos meses, con tres mil mensuales de AWS y dos mil de soporte. Avances el once y veintidós de diciembre, entrega el quince de enero, publicación el dieciocho, carrera el veintiuno de febrero y cierre el diecisiete de marzo. Cinco mil visitas normales, veinte mil el día anterior y quince mil en el pico de la carrera, con mil ochocientos usuarios simultáneos. Disponibilidad del noventa y nueve coma nueve por ciento, RTO de sesenta minutos, RPO de cinco minutos y pérdida cero de operaciones confirmadas. Virginia como región principal y Ohio para recuperación. Les envío la propuesta y el alcance documentado el tres de diciembre, para firma el cuatro. ¿Me confirman?

Mariana Solano: Sí, confirmo todas las cifras, fechas, condiciones comerciales y responsabilidades. Revisaré la propuesta por correo para proceder con la contratación. No necesitamos otra reunión de descubrimiento. Las dos respuestas pendientes se las haremos llegar en las fechas acordadas. Muchas gracias, Stuart, por el espacio. Que tenga una buena tarde.

Andrés Villalobos: De mi parte también confirmo todos los requerimientos técnicos, las regiones, las integraciones y los compromisos de entrega de accesos. Con eso estamos completos. Muchas gracias, Stuart, quedamos en contacto por correo para la ejecución. Hasta luego, que estén muy bien.