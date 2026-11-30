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

## Alcance y vigencia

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

Cerrar requiere vigencias, acuerdo y porcentajes confirmados, reparto completo
y validación vigente de códigos. Con invitados pendientes o códigos por validar
se puede guardar abierto. La aprobación y las verificaciones finales siguen
en el servidor, incluso si cambia la evidencia después de abrir la ficha.

La fecha exacta del corte histórico de Gusty continúa pendiente de confirmación.
Abril de 2023 es una referencia aproximada, no una fecha de firma autorizada.
Esta implementación no fija el día, no clasifica masivamente temas reales,
no crea los modelos de Gusty en producción y no altera asociaciones.

## Verificación

`qa_contract_source_models` cubre alcances, superposiciones, ambos casos económicos,
invitados pendientes, ajustes, conservación de centavos, propuestas sin escritura,
identidad de obras migradas, filtros y versiones históricas. Las pruebas de
artista, distribución, asociados, Excel, liquidación y explorador existentes
deben continuar pasando.

La comparación de compatibilidad con la foto de 486 contratos del 17/11/2026,
usando 2.730 movimientos simulados, produjo exactamente la misma respuesta
completa que el código anterior. No es una liquidación nueva ni una auditoría
del estado vivo de hoy. El control visual intercepta todas las solicitudes
de API y guarda únicamente datos de prueba en memoria.
