# Tarea 0002. Consulta de proyectos y cotización

Entrada: prospecto autorizado y filtros normalizados.

Salida: resultados vigentes con fuente; opcionalmente `quote_id`, versión, desglose y vencimiento.

Restricciones: no calcular montos con el modelo; no mezclar tenants; no reutilizar stock o precio fuera de su vigencia.

Pruebas: cero resultados, filtros incompletos, moneda inválida, unidad retirada entre consulta y cotización, caída de fuente, regla comercial versionada y cotización repetida.

