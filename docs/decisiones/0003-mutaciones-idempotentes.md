# 0003. Exigir idempotencia en mutaciones externas

Estado: aceptada.

Agendamientos, cotizaciones persistidas y derivaciones usan una clave de idempotencia estable y reconciliable. Repetir una solicitud equivalente devuelve el resultado previo; reutilizar la clave con parámetros distintos falla.

Motivo: los canales y proveedores pueden repetir mensajes o responder después de un timeout. Un reintento ciego puede duplicar reservas o tareas comerciales.

