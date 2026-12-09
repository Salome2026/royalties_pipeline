# Cambio gradual del dashboard a BigQuery

## Objetivo

Mover solamente `/royalties-dashboard` desde los Parquet publicados hacia
BigQuery, sin cambiar el contrato que consume la pantalla. La ruta sombra se
mantiene para diagnostico y el resto del sistema conserva sus lectores
actuales.

## Controles

Desde la conservacion de contexto de video de noviembre de 2026, los rankings
base y la tabla actualizada por catalogo incluyen `video_id`, `channel_id` y
`video_id_source`. Son identificadores nativos validados. Las claves anteriores
de admision y las dimensiones que muestra la pantalla permanecen iguales.
Los agregados por tema conservan ademas `statement_month`, DSP, monetizacion,
origen y estado de clasificacion, separados del mes de consumo.
La ampliacion del schema es aditiva; los historiales se preparan desde los
objetos publicados e inmutables y solo se activan despues de conciliar dinero,
unidades y filas economicas por fuente, cuenta, fecha y origen. El catalogo y las
asociaciones humanas se mantienen. Las clasificaciones existentes no se vuelven
a inferir como parte de esta reparacion de columnas.

- `VPO_ROYALTIES_DASHBOARD_BACKEND=parquet|bigquery` elige el motor.
- `VPO_ROYALTIES_DASHBOARD_BIGQUERY_FALLBACK=1` vuelve automaticamente a
  Parquet si BigQuery falla.
- `VPO_BIGQUERY_MAX_BYTES_BILLED=5000000000` bloquea consultas que excedan el
  presupuesto tecnico esperado.
- `X-VPO-Dashboard-Backend` identifica `bigquery`, `parquet` o
  `parquet-fallback` en cada respuesta.
- `/health/ready` expone la configuracion activa del dashboard.
- Los logs `royalties_dashboard_backend` registran resultado, latencia y tipo
  de error sin guardar filtros ni datos del usuario.
- Cada versión conciliada del catálogo publica también su tabla física
  `royalty_catalog_snapshot_<identidad>`, particionada por statement. El puntero
  `catalog_dashboard_ready.json` identifica esa tabla junto con la generación
  inmutable de su Parquet. El dashboard consulta esa versión completa; la tabla
  histórica y los reportes congelados se conservan. Así las copias anteriores
  no inflan el presupuesto estimado de una búsqueda actual.
- El Job de catálogo carga la tabla desde el mismo Parquet preparado y verifica
  filas, importes, unidades y filas económicas antes de publicar el puntero.
  Una versión existente puede materializarse con `python -m app.catalog_refresh
  --ensure-dashboard-snapshot`: lee exclusivamente el Parquet ya publicado con
  su generación fija, compara todas las columnas mediante conteos y dos huellas
  por partición, y actualiza el puntero con control de concurrencia. Esa tarea
  no abre Contratos ni vuelve a procesar crudos o asociaciones.
- El publicador `vpo-marts-publisher` necesita, además de sus permisos de lectura
  y ejecución de consultas, el rol personalizado `vpoDashboardSnapshotPublisher`
  sobre el dataset `royalties_analytics`. Ese rol contiene exclusivamente
  `bigquery.tables.create`, `bigquery.tables.update` y
  `bigquery.tables.updateData`, necesarios para cargar la tabla física y evitar
  su vencimiento. No concede borrado ni administración de accesos. El rol se
  vincula al dataset conservando sus entradas anteriores; no se asigna al
  proyecto completo ni al Job de reportes. La ejecución de mantenimiento debe
  finalizar correctamente antes de verificar el dashboard publicado.
- Si una consulta alcanza el límite de bytes, se descubren primero los meses
  exactos que corresponden a sus filtros. BigQuery lee las particiones de esos
  statements en bloques anuales y, si hace falta, mensuales. Los resultados
  filtrados se reúnen temporalmente y se agregan una sola vez: totales, unidades,
  ajustes, rankings y paginación conservan el mismo cálculo y denominador.
  El límite de 5 GB continúa vigente; no se trasladan estos errores al cálculo
  Parquet pesado del servicio. Tampoco se usa ese respaldo ante un límite de
  tiempo o recursos. Las consultas sin palabras clave evitan leer el texto de
  búsqueda que no necesitan.
- La selección de meses también respeta ese límite. Primero se leen las opciones
  y particiones candidatas sin texto de búsqueda; luego se encuentran los meses
  coincidentes por año y, si hace falta, en bloques menores hasta el statement.
  Los bloques se dividen por mitades para evitar una consulta por cada mes
  cuando caben varios juntos. Para últimos 6/12 meses
  de statement se detiene al completar los meses coincidentes; por consumo se
  revisan todas las particiones candidatas, incluidos statements sin fecha.
  Cuando se necesita todo el historial o se filtra por consumo, los inventarios
  de meses de hasta tres años se consultan en paralelo, con los mismos límites.
  El cálculo final agrega todas las filas seleccionadas juntas. Un mes que no
  se puede leer produce error, nunca una respuesta con ingresos incompletos.
  La selección y el cálculo comparten un plazo de 50 segundos, dentro del
  límite web de 60. Cada consulta conserva su máximo de 45 segundos; se cancela
  la consulta pendiente al agotar el plazo común. Si la selección necesitó
  bloques menores, el materializado financiero usa statements individuales
  para conservar margen dentro del presupuesto compartido del script.
- La consulta analítica tiene un límite de ejecución de 45 segundos. La ruta web
  corta la espera a los 60 segundos y la pantalla a los 65, mostrando un error
  reintentable en lugar de conservar indefinidamente «Calculando».
- Cada consulta resuelve primero la version `ready` de `current_release` y
  pasa ese identificador como parametro a `royalty_dashboard_rankings`. Las
  opciones y los importes leen la misma version. El filtro explicito permite
  omitir bloques de versiones historicas sin borrar respaldos ni aumentar el
  limite de bytes. Si no existe una version conciliada, se usa el retorno
  operativo existente; nunca se consulta una version pendiente de validacion.

## Secuencia de activacion

1. Desplegar el codigo con `parquet` y comprobar salud y alineacion.
2. Crear una revision sin trafico con `bigquery`, fallback activo y tag
   `dashboard-bigquery-canary`.
3. Comparar los casos A-H contra la revision publica y guardar la evidencia.
4. Verificar que todas las respuestas canarias indiquen `bigquery`, sin usar
   el fallback.
5. Asignar 10% del trafico a la candidata y observar errores y latencia.
6. Subir a 50% y luego a 100% si no aparecen diferencias ni fallas.
7. Fijar `bigquery` en `cloudbuild.yaml` para que el siguiente despliegue no
   cambie accidentalmente el motor.

## Vista general y detalle del dashboard

El buscador y los filtros guardan el borrador en el formulario. Solo al aplicar
se vuelve a consultar el dashboard. El histórico mantiene los totales del período
y presenta la tabla en ventanas de 12 meses, con un gráfico por año que permite
abrir sus meses. Los formatos monetarios se reutilizan.

Con `paged_rankings=true`, el resumen devuelve hasta 50 artistas y 50 temas. Cada
recuadro conserva su scroll y solicita por separado el siguiente bloque, con su
categoría, desplazamiento y versión de los datos. Los bloques comparten los
filtros, permisos y denominador del período. Un cambio de versión requiere
actualizar el resumen antes de seguir. Las demás categorías y los consumidores
que usan el modo anterior conservan sus límites.

Las listas dibujan solo las filas visibles y un margen adicional, tanto al abrir
como después de incorporar más resultados. Las pruebas verifican apertura,
escritura, scroll general y navegación histórica con 64 meses y miles de temas.

## Retorno inmediato

El retorno operativo consiste en asignar nuevamente 100% del trafico a la
ultima revision Parquet verificada. Si BigQuery presenta una falla aislada,
el fallback ya evita que la pantalla deje de responder. Luego del retorno se
restaura `VPO_ROYALTIES_DASHBOARD_BACKEND=parquet` en la plantilla del servicio
antes del siguiente despliegue automatico.
