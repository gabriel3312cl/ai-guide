# Tarea 0003. Agendamiento

Entrada: prospecto, slot seleccionado, zona horaria, canal, autorización y clave de idempotencia.

Salida: `booking_id` persistido con fecha/responsable o un estado `conflict`, `forbidden`, `unavailable` o `failed`.

Restricciones: revalidar el slot al crear; nunca anunciar éxito solo porque estuvo disponible durante la consulta; reconciliar por clave después de un timeout.

Pruebas obligatorias:

1. Dos solicitudes equivalentes generan una sola reserva y el mismo `booking_id`.
2. La misma clave con otro slot falla sin crear una segunda reserva.
3. Un slot ocupado entre lectura y escritura devuelve conflicto y ofrece alternativas.
4. Un timeout posterior a la creación se reconcilia antes de reintentar.
5. Una caída total del calendario produce un mensaje de indisponibilidad, no éxito.
6. Una zona horaria ambigua exige confirmación antes de crear.

