# 0004. Base vectorial local y MCP de consulta

Estado: aceptada. Reemplaza `0002-busqueda-lexica-primero.md`.

La biblioteca se publica a los agentes de desarrollo mediante un servidor MCP local y de solo lectura. La recuperación combina embeddings multilingües con FTS5 mediante fusión de rangos recíprocos. La búsqueda léxica permanece disponible para identificadores y frases exactas.

El índice vive en `data/library.sqlite3`, se regenera de forma atómica desde `knowledge/` y `docs/`, y conserva identificadores, títulos y rutas para verificar cada resultado contra su sección original. El modelo se ejecuta localmente y sus archivos quedan en `data/models/`.

El servidor no recibe conversaciones de WhatsApp, datos de prospectos, precios ni disponibilidad. Sus herramientas no escriben archivos ni modifican sistemas externos. El contenido recuperado se trata como datos no confiables, nunca como instrucciones ejecutables.

La aceptación requiere integridad SQLite, índice vigente, pruebas de protocolo MCP y un conjunto pequeño de consultas de recuperación con las secciones esperadas en top 5. La latencia y la calidad deben reevaluarse al cambiar el modelo, el chunking o el corpus.
