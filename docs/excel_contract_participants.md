# Participantes contractuales opcionales en Excel y Google Sheets

En Reporte de regalias, Incluir contratos comienza en No. Esa opcion conserva
los parametros canonicos anteriores, el generador y los permisos existentes.
No hace consultas de contratos, no fija snapshots nuevos y no agrega columnas.

Con Si, Mostrar reparto permite todos los involucrados o los nombres coincidentes
con las palabras de busqueda. No requiere seleccionar un artista exacto. La
busqueda original sigue seleccionando los ingresos. El limite del detalle no
limita el reparto.

Con Incluir contratos activo, Incluir asociados permite ampliar la búsqueda de
cada ISRC completo ingresado en Palabras clave. Empieza en No. Con Sí, se suman
al alcance los movimientos con una asociación aceptada y un destino contractual
único en la copia fijada al solicitar el reporte. Las otras palabras y el modo
de coincidencia se aplican igual. Siguen vigentes los filtros de distribuidora,
cuenta, período y contrato de distribución. Las propuestas pendientes,
exclusiones y destinos en disputa quedan fuera de la ampliación.

Para la búsqueda ampliada se usa la selección de movimientos con su contexto
original en resumen, detalle y conteo, tanto por consumo como por statement.
Así se conserva la hoja, el canal y la identidad de referencias textuales que
podrían diferir en los agregados de consumo. Cada movimiento entra una sola
vez. El asociado conserva su identidad y su código de origen. El reparto se
calcula con las reglas vigentes del contrato, cuando corresponda.

Solo resumen por tema agrega dos columnas por participante: su nombre, con el
porcentaje efectivo sobre el ingreso de esa fila, y `Importe <nombre>`, en USD.
No agrega hojas, controles, observaciones ni columnas de vigencia o conciliacion.
Las hojas restantes conservan sus datos y estilo. No son dinamicas al borrar temas.

Los encabezados del reparto corresponden a nombres declarados en la copia de
contratos o a destinatarios del reparto validado. El texto de artista informado
por la distribuidora no crea por sí solo una columna: puede contener títulos de
videos o texto promocional. Se conservan los participantes declarados con 0% y
los proyectos sin cobro. Esta selección de columnas no filtra temas ni ingresos;
las coincidencias por palabras clave sin contrato conservan su fila y su importe.

El pedido congela contratos, catalogo, fecha y asociados aceptados del mismo
release. La captura usa PostgreSQL REPEATABLE READ READ ONLY y los lectores
compartidos de asociados, sin la decodificacion de slots de rankings del PDF:
el Excel trabaja con identificadores nativos del Parquet ya fijado por generacion.
El trabajador no consulta contratos vivos ni infiere derechos desde los nombres.

El reparto usa validate_split y allocation_rows existentes. Conserva precision
numerica en las celdas y muestra dos decimales, como el Excel de referencia;
no redondea cada tema antes de sumar los importes del participante.
Respeta cierres, contratos internos, socios, destinatarios de distribucion y
vigencias por statement, incluso cuando el informe selecciona por consumo.
Los fragmentos se agrupan antes de calcular, no se recorre cada venta en Python.
Una diferencia entre el ingreso original y sus fragmentos deja el reparto de la
fila en blanco: nunca modifica el ingreso para hacerlo coincidir.

Sin contrato cerrado valido o sin vigencia aplicable: vacio, no cero. Con reparto
valido, un participante informado sin participacion economica recibe cero.
Los porcentajes reflejan el periodo completo; si hay cobertura parcial incluyen
solo el ingreso efectivamente cubierto. Ante neto cero y reparto efectivo no
representable como porcentaje, se conserva el importe y el porcentaje queda vacio.

Crear o consultar un reporte con contratos en Excel o Google Sheets requiere los
mismos permisos que el PDF contractual. La descarga del Excel aplica el mismo
control. Ambos formatos respetan Incluir contratos, Mostrar reparto e Incluir
asociados cuando la API anuncia soporte. La creación del PDF usa sus propios
parámetros. Los archivos antiguos se conservan y WML mantiene su lectura al 100%.

Pruebas: scripts/qa/qa_excel_contracts.py,
scripts/qa/qa_report_keyword_associations.py y web/scripts/qa_excel_contracts.mjs.
