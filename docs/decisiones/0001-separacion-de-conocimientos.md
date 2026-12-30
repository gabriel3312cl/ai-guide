# 0001. Separar biblioteca, estado y datos comerciales

Estado: aceptada.

La biblioteca de ingeniería bajo `knowledge/` se usa solo durante el desarrollo. El estado del prospecto y los datos comerciales viven en almacenes propios, con autorización y vigencia. La conversación recibe únicamente el contexto necesario para el turno.

Motivo: reduce exposición de datos, evita usar libros como reglas de negocio y permite evaluar recuperación, privacidad y frescura por separado.

