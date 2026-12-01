# Búsqueda del reporte por contrato

Debajo de Palabras clave, el reporte acepta hasta 100 números de contrato separados
por comas. Buscar contratos permite filtrar por número, sello o subsello y agregar
o quitar selecciones sin cerrar la lista. Solo los números viajan en el pedido.

`distribution_contract_numbers` selecciona la unión de los ISRC que tienen esos
números aplicados en sus acuerdos guardados. Las palabras clave, distribuidora,
cuenta y período son filtros adicionales dentro de esa unión. No se amplía la
búsqueda por coincidencia de artista. No se modifica el reparto ni el estado de
los contratos. Un contrato desconocido o una selección sin temas falla sin
generar un reporte general. Sin números, el comportamiento anterior se conserva.

La selección y las asociaciones se congelan en el manifiesto del trabajo con la
misma versión de datos del catálogo. Los resúmenes, detalle, conteo de filas,
Excel, Google Sheet y PDF de ingresos usan ese alcance. Los PDF contractuales
también intersectan su selección de artistas con los ISRC de esos contratos.
Los contratos numerados de artista también están disponibles en el selector.
La pertenencia incluye su uso en el acuerdo del master o en el contrato interno
de una participación. Seleccionar ambos usos conserva una sola copia del ingreso.
El nombre histórico `distribution_contract_numbers` se conserva para reproducir
pedidos anteriores. Los trabajos previos con selección v1 mantienen su alcance.
Las selecciones nuevas con condiciones por distribuidora/cuenta o contratos de
artista fijan los acuerdos aplicables en el manifiesto v2. Seleccionar varios
contratos toma la unión de sus ingresos por tema, alcance y vigencia, sin duplicar
filas. Una vigencia incompleta permite seleccionar el ingreso; el cálculo
contractual lo conserva pendiente. Sin números, las palabras clave conservan
su búsqueda amplia e incluyen también ingresos sin contrato.

El modelo operativo se explica en [Contratos por tema y alcances](contracts_artists_and_sources.md).

Los ISRC nativos tienen prioridad sobre UPC o videos compartidos. Los ingresos
sin ISRC solo entran si las asociaciones publicadas resuelven un único ISRC,
respetando exclusiones y productos pendientes. La selección requiere acceso de
backoffice a reportes y contratos y no está habilitada para WML.

La selección congelada también limita los candidatos leídos desde BigQuery,
antes de exportar o descargar filas. Incluye ISRC seleccionados, alias nativos
publicados, referencias positivas y productos validados que puedan aportar
ingresos a esos temas. Si todos los acuerdos tienen cuenta explícita, se limita
además a la unión de esas cuentas. Campos de extensión no conocidos amplían la
preselección; nunca se descarta ingreso por falta de una columna promovida.
Las palabras clave y el período mantienen su intersección con el contrato.
El trabajador conserva el filtro exacto final de cuentas, vigencias, asociaciones,
exclusiones y prioridad del ISRC nativo; esta optimización no redefine el reparto.
El orden original se conserva ordenando los candidatos, sin ordenar primero el
histórico completo. Aplica a detalle, resúmenes, conteo, Excel, Sheets y PDF.

Verificación: `scripts.qa.qa_report_contract_filter` cubre selección múltiple,
intersección con palabras, ambos ejes temporales, detalle completo, conteo,
asociaciones ambiguas y excluidas, conservación del importe y snapshots obsoletos.
`web/scripts/qa_report_contract_filter.cjs` recorre el buscador, ingreso manual,
selección, eliminación, deduplicación, generación sin palabras y vista móvil con
respuestas de prueba aisladas.
