# Contratos por tema, modelos de artista y alcance de ingresos

La ficha de **Contratos** por ISRC sigue siendo el registro operativo principal.
Permite completar toda la ficha individualmente, aplicar un contrato de
distribución o aplicar un contrato de artista. Los contratos reutilizables son
ayudas para completar esa ficha. Se copia su número, versión y condiciones;
el reparto guardado en el tema es la decisión que consumen los reportes.

Los contratos de artista existentes conservan su aplicación al principal,
al master y a las participaciones, con los mismos beneficiarios y tratamientos.
La modalidad adicional de master y participaciones guarda las dos bolsas y
sus titulares. Reutiliza la numeración, historial y control de versiones
de los contratos numerados. No se migran ni reescriben contratos existentes.
Los nombres físicos históricos de las tablas se conservan; `template_type`
ausente significa distribución y `artist` identifica un modelo con dos bolsas.

## Organización de la ficha (02/12/2026)

La ficha abre el primer acuerdo para permitir la carga manual directa. Cada
acuerdo contiene su comercialización, referencia contractual, vigencias, alcance,
reparto, participantes y vista del reparto final. Los encabezados muestran las
cuentas alcanzadas, número y vigencia; son etiquetas de presentación y no
reescriben los nombres guardados ni establecen prioridades entre acuerdos.

Contrato aplicado muestra el número y versión guardados o Carga manual.
Cambiar contrato aplicado / Usar contrato guardado despliega las ayudas de
distribución o artista. Aplicar conserva la lógica existente de cada ayuda y
prepara el borrador del acuerdo seleccionado; Guardar sigue siendo la escritura
explícita. Las condiciones de lanzamiento se comprueban como antes.
Los contratos internos de cada participación permanecen junto a esa participación.

Los códigos conservan un resumen compacto y su revisión desplegable, con las
mismas decisiones y reglas de validación. Confirmación, notas y guardado son de
la ficha completa y permanecen accesibles aunque se cierren los desplegables.
La reorganización inicial no modificó cálculos, payloads, tablas ni contratos
guardados. El flujo integral siguiente amplía la carga explícita de acuerdos.

## Carga integral y conservación de fichas cerradas (02/12/2026)

La ficha permite cargar manualmente un acuerdo, usar un contrato guardado o
crear uno sin salir del tema. Crear contrato de distribución / artista abre
el mismo formulario de la biblioteca dentro de la ficha; Guardar contrato y
usar en el tema crea la definición numerada y completa el acuerdo elegido.
La ficha y sus notas se conservan en memoria; su guardado sigue siendo explícito.
Crear un modelo no aplica cambios a otras fichas. Los contratos internos de
participaciones conservan la biblioteca y selección existentes.

Agregar otro acuerdo pide su propósito y una fecha. Para otra distribuidora
o cuenta conserva intacto el acuerdo anterior y exige elegir un alcance.
Para cambiar condiciones desde una fecha conserva las mismas cuentas y limita
el acuerdo anterior al día previo, salvo que ya hubiera terminado antes.
La fecha por statement sigue siendo mensual. Copiar reparto y referencia
contractual es una elección explícita, inicialmente desmarcada; sin ella se
preparan porcentajes pendientes para completar a mano o con otro contrato.
Las superposiciones continúan bloqueadas por las mismas validaciones.

Una ficha cerrada abre su versión aprobada en lectura. Preparar cambio conserva
esa versión y permite guardar una propuesta aparte. Las tablas Postgres
`master_contract_change_drafts` e `master_contract_change_history` guardan esa
propuesta, versión de origen, estado, autor e historial. No escriben el reparto
aprobado, los controles de asociados ni la biblioteca. Reportes y liquidaciones
siguen leyendo exclusivamente `master_contract_splits`.

Confirmar y aplicar cambio requiere permiso de aprobación, reparto completo,
vigencias válidas y códigos validados. Usa el mismo endpoint y validaciones
de aprobación existentes; reemplaza la ficha cerrada y finaliza la propuesta
en una sola transacción. Ante fallo, ambas operaciones se revierten. Descartar
un cambio conserva su historial y deja intacta la ficha aprobada. Cada guardado
comprueba la versión aprobada y la revisión de la propuesta: un cambio
concurrente impide sobrescribir una decisión posterior. Los clientes anteriores
conservan su guardado habitual; si actualizan la ficha, una propuesta anterior
queda bloqueada por su versión de origen.

Retirar aprobación conserva la opción deliberada de reabrir una ficha, con
explicación y confirmación. Preparar cambios no la utiliza. WML conserva su
flujo anterior y no habilita este almacén. No existe fallback SQLite.

La auditoría previa leyó 552 fichas, 469 cerradas y 83 abiertas. Las 469 cerradas
(446 con bolsas y 23 con reparto directo; 147 distribución y 322 master)
pasaron validación contractual, referencias y cálculo del 100% sin modificar
sus payloads. No requieren conversión, numeración nueva ni reapertura.
`qa_contract_changes` verifica el ciclo y la transacción contra tablas temporales
de PostgreSQL; exige `VPO_QA_POSTGRES_CONTRACT_CHANGES=1` y las variables de
conexión habituales. Las pruebas no escriben tablas operativas públicas.
`qa_agreement_changes.mjs` comprueba acuerdos por cuenta y por fecha.
La prueba visual aislada está en `web/qa/ContractIntegralFixture.tsx`; se monta
en una ruta temporal de desarrollo y nunca debe publicarse esa ruta.

## Biblioteca única de artistas

Contratos de artistas muestra en un mismo listado los contratos por beneficiarios
y los contratos con bolsas y titulares, con búsqueda por artista o número.
Seleccionar un contrato abre su formulario en la misma pantalla. No hay un
submenú separado de master y participaciones. Al crear un contrato se elige
su reparto dentro del formulario.

Los contratos por beneficiarios conservan sus registros e historial originales.
Su número se asigna en la numeración común mediante una referencia de identidad
`artist_beneficiaries` a `artist_key`: no contiene una copia de sus porcentajes,
vigencias ni beneficiarios. La numeración es explícita, transaccional, requiere
permiso de edición y es idempotente; una lectura nunca crea números.
Los contratos nuevos reciben su número al guardar, dentro de la misma transacción.
Una participación numerada consulta la versión original del historial del artista.

El filtro de reportes reconoce también las referencias anteriores que ya guardan
artista y versión. Resuelve el número solo en la selección congelada del reporte,
sin escribir ni cambiar el reparto de las fichas. Una coincidencia de nombre sin
referencia contractual no vincula una obra a un contrato.

El mismo contrato numerado de artista se puede elegir en el master del tema
o como contrato interno de una participación en otra ficha. Para esa participación
se calculan los beneficiarios con el reparto completo de la versión elegida.
Se guardan su número, versión y copia económica para reproducir la liquidación;
no se crea otra definición en la biblioteca anterior de artistas. Por ejemplo,
el modelo 35% Indyana / 65% Gusty aplicado a una participación de 30 puntos
asigna 10,5 puntos a Indyana y 19,5 a Gusty. Los demás términos del tema se conservan.
El contrato ya aplicado al master del mismo tema no vuelve a descontarse de
su propia participación. La suma por beneficiario mantiene su tratamiento directo.

La biblioteca y la ficha conservan versiones independientes. Editar el modelo
no actualiza porcentajes en fichas guardadas. Al guardar una nueva referencia,
el servidor verifica artista, versión histórica, beneficiarios y alcance de cuenta.
El filtro de reportes por número también reconoce los contratos aplicados dentro
de participaciones, sin duplicar el ingreso del tema. Las nuevas opciones de la
pantalla requieren que el servidor anuncie soporte, evitando referencias incompletas
durante la publicación.

## Alcance y vigencia

Desde el 03/12/2026, el inicio de cada acuerdo permite elegir explícitamente
**Desde el comienzo del historial** (`effective_from_history=true`, sin
`effective_from`) o una fecha concreta. La primera opción cubre el historial
completo de las cuentas elegidas; no inventa una fecha de firma ni usa el primer
ISRC observado como límite. Mantiene el fin de vigencia, el alcance y la
validación de superposiciones. Sin fecha y sin esta elección el inicio sigue
pendiente. Los registros anteriores conservan exactamente su comportamiento.
El corte de lanzamiento de una obra clasifica el contrato que le corresponde;
no es el comienzo del historial de ingresos cubierto por ese contrato.
Las fichas nuevas dejan esa elección pendiente: el primer statement sigue
visible como evidencia, pero ya no se copia como inicio contractual propuesto.
El aviso de cierre distingue un inicio pendiente de un reparto incompleto e
identifica los porcentajes vacíos y la cuenta correspondiente. Un porcentaje
vacío no equivale a cero; un acuerdo desde el comienzo del historial no necesita
otra fecha para cerrar. Este aviso conserva las validaciones de cierre existentes.

La lectura de códigos y la comprobación de cierre fijan explícitamente el
catálogo y la asignación de productos de la misma publicación. La identidad de
un UPC no depende del entorno preparado por una consulta anterior. Se calcula
una sola resolución de códigos por comprobación y se usa el identificador de
publicación correspondiente a esos archivos, aunque otra publicación pase a
ser activa mientras se trabaja. Una publicación antigua sin asignación de
productos no hereda la de otra publicación. Si no se puede leer o validar la
evidencia fijada, la comprobación falla sin guardar.
Ante un rechazo del cierre o de una revisión de asociados, la pantalla vuelve
a consultar la evidencia, conservando el borrador y las decisiones del operador.
Un cambio real de evidencia continúa requiriendo su validación; no se confirma
ni descarta ningún código automáticamente para superar el rechazo.

Cada acuerdo puede alcanzar todas las distribuidoras/cuentas, como antes,
o pares explícitos `source`/`account`. La ausencia de `source_accounts`
mantiene el alcance general. Un alcance explícito vacío es inválido.
Dos acuerdos del mismo tema pueden coincidir en fechas si sus alcances son
disjuntos. Una superposición para la misma cuenta impide cerrar o guardar
el acuerdo ambiguo. Un acuerdo general también se superpone con uno particular.

La vigencia se evalúa por fecha de statement, conservando la convención
mensual del sistema. Los reportes mantienen separadas distribuidora y cuenta
hasta resolver el acuerdo aplicable. Excel, Google Sheets, PDF contractual,
liquidación individual y explorador contractual usan esa misma condición.
Los ingresos sin cobertura permanecen visibles con asignaciones vacías o
pendientes. La identidad, unidades y detalle del catálogo no se reescriben.

## Aplicación de un modelo de artista

Se conservan la identidad del tema, períodos no seleccionados, vigencia del
período elegido, notas y decisiones de asociados. Se copia la referencia al
modelo numerado y su versión. Un cambio posterior en la biblioteca no cambia
los repartos ya guardados ni los reportes congelados.

Los invitados adicionales informados por el catálogo o la ficha se conservan.
La parte del principal queda pendiente para confirmar la bolsa restante.
Las exclusiones manuales existentes se respetan. La aplicación masiva de
este modelo admite invitados distintos y muestra qué fichas pueden cerrarse
y cuáles deben quedar abiertas. Copiar una ficha completa conserva los
controles previos de coincidencia de participantes.

Un modelo marcado habitual puede proponerse en una ficha todavía sin guardar.
Leer la ficha no escribe ni cierra ningún contrato. La propuesta requiere un
principal identificado y condiciones no ambiguas. Si hay límites por fecha de
lanzamiento se exige una fecha de lanzamiento publicada que los cumpla.
No se sustituye por la fecha del primer ingreso ni por la aparición en FUGA.
Sin esa evidencia se conserva la propuesta anterior y la elección queda manual.
Los temas ya guardados conservan sus decisiones, aunque aparezca un nuevo modelo.

La aplicación manual muestra las condiciones de lanzamiento y pide comprobarlas.
Las condiciones orientan la selección del modelo; no convierten una migración
de distribuidora en una obra nueva ni cambian la vigencia económica del tema.

## Caso Gusty

Para el catálogo histórico pueden cargarse dos acuerdos simultáneos en la ficha.
ONErpm / gusty_dj conserva distribución 0% Indyana y 100% Gusty.
FUGA / indyana_records aplica distribución 20% Indyana y 80% Gusty.
Ese 80% es la bolsa de participaciones; puede repartirse entre Gusty e invitados
según lo confirmado en la ficha. Por ejemplo, comercialización 20%, Gusty 60%
e invitado 20% conservan el ingreso completo, sin titulares de master.
Si un tema genera USD 100 en ONErpm y USD 50 en FUGA, el resultado es
USD 10 para Indyana y USD 140 para Gusty. La permanencia en ONErpm después
de la firma no cambia el acuerdo de ese ingreso histórico.

El contrato de artista de las obras nuevas tiene bolsa master 70%, repartida
en partes iguales entre Indyana y Gusty, y bolsa participaciones 30% para Gusty
si no hay invitados. La suma por beneficiario ya existía y se conserva.
Con USD 100 resulta Indyana 35 y Gusty 65. No se introduce otro tratamiento
financiero para esa suma. Si se confirma Gusty 20 y un invitado 10 dentro
de la bolsa restante, resulta Indyana 35, Gusty 55 e invitado 10.
El invitado conserva la opción existente de aplicar su propio contrato.
Con Gusty 10% e invitado 20% en la bolsa de participaciones, el resultado
consolidado es Indyana 35%, Gusty 45% e invitado 20%.

Cerrar requiere vigencias, acuerdo y porcentajes confirmados, reparto completo
y validación vigente de códigos. Con invitados pendientes o códigos por validar
se puede guardar abierto. La aprobación y las verificaciones finales siguen
en el servidor, incluso si cambia la evidencia después de abrir la ficha.

El 30/11/2026 el usuario indicó usar el lanzamiento de El Motorcito como referencia
operativa de inicio. La fecha de lanzamiento es 06/04/2023 y ya estaba acreditada
en catálogo por consulta exacta del ISRC QZGLS2314303, guardada el 22/05/2026.
El VideoId TekNmPDc6sA y Apple Music coinciden. Esta fecha es un corte operativo
por lanzamiento; no acredita el día de firma. Los statements de ONErpm muestran
consumo desde abril de 2023 y liquidación desde junio de 2023.

Las condiciones propuestas para la biblioteca son catálogo histórico hasta
05/04/2023 y contrato de artista desde 06/04/2023 inclusive. No se reescribe
la regla mensual de los reportes personalizados ni se asignan temas masivamente.
Las referencias sin fecha suficiente conservan revisión manual. La aparición
posterior en FUGA no acredita por sí sola que una obra sea nueva.

Fuentes públicas de lanzamiento:
- https://www.youtube.com/watch?v=TekNmPDc6sA
- https://music.apple.com/us/album/el-motorcito-remix-single/6772334208

## Verificación

Al abrir otro acuerdo dentro de una ficha, su encabezado queda visible arriba
del formulario, con un pequeño margen. La posición se ajusta después de cerrar
el acuerdo anterior para evitar que el navegador deje los primeros campos fuera
de vista. Cambiar de acuerdo sólo modifica la navegación de la pantalla.

`qa_contract_source_models` cubre alcances, superposiciones, ambos casos económicos,
invitados pendientes, ajustes, conservación de centavos, propuestas sin escritura,
identidad de obras migradas, filtros y versiones históricas. Las pruebas de
artista, distribución, asociados, Excel, liquidación y explorador existentes
deben continuar pasando.

La comparación de compatibilidad con la foto de 488 contratos del 30/11/2026,
usando 2.742 movimientos simulados, produjo exactamente la misma respuesta
completa que el código anterior. No es una liquidación nueva ni una auditoría
de ingresos reales. La conservación de las fichas y asociaciones se verifica
además con una comparación completa de las tablas operativas. El control visual intercepta todas las solicitudes
de API y guarda únicamente datos de prueba en memoria.
