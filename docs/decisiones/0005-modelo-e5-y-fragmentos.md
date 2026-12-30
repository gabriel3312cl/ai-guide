# 0005. Modelo E5 base, fragmentos de 1.600 caracteres y evaluación por pasajes

Estado: aceptada. Ajusta `0004-base-vectorial-y-mcp.md` sin reemplazarla.

El modelo anterior, `paraphrase-multilingual-MiniLM-L12-v2`, lee como máximo 128 tokens. Con fragmentos de hasta 2.400 caracteres solo se vectorizaba cerca del primer tercio de cada uno. Las 15 consultas de `tests/fixtures/retrieval_cases.json` no lo detectaban porque comprueban la sección, no el fragmento, y usan vocabulario en inglés presente en los títulos.

Se añade `tests/fixtures/retrieval_cases_passages.json`: 38 preguntas en español cuya respuesta está en la mitad final de un fragmento en inglés. Acierta solo el fragmento que contiene el texto esperado. Sobre un subconjunto de siete libros, en modo vectorial, recall@5 fue: MiniLM con fragmentos de 2.400, 0,05; MiniLM con 500, 0,21; E5 small con 1.600, 0,32; E5 base con 1.600, 0,61; E5 base con 900, 0,45; E5 large con 1.600, 0,50; E5 large con 900, 0,58. Con 38 casos, diferencias de pocos puntos no son significativas; la diferencia entre MiniLM y E5 base sí lo es.

Decisiones:

- El modelo es `intfloat/multilingual-e5-base` (768 dimensiones, 512 tokens), con los prefijos `query:` y `passage:` que exige. E5 large no mejoró el resultado y es tres veces más lento.
- Los fragmentos tienen 1.600 caracteres con 200 de solapamiento, para caber en la ventana del modelo.
- Los embeddings se calculan con `sentence-transformers`, que usa la GPU de Apple (MPS). En CPU con ONNX el índice completo tardaba horas.
- No se generan fragmentos para índices alfabéticos, tablas de contenido, portadas, créditos ni dedicatorias. Siguen disponibles con `read_section`.
- Las regiones de menos de 300 caracteres se unen a una región vecina de la misma sección.
- Cada resultado de búsqueda incluye `section_offset`, la posición aproximada del fragmento dentro de su sección.
- La construcción escribe en `data/library.sqlite3.partial` y confirma cada 250 fragmentos. Si se interrumpe, la siguiente ejecución reutiliza los embeddings ya calculados.

- Los 40 mejores candidatos de la fusión se reordenan con el cross-encoder `BAAI/bge-reranker-v2-m3`. `search_library` lo aplica por defecto y admite `rerank: false`. Cuesta cerca de 3 segundos por búsqueda en la GPU.

Resultado sobre la biblioteca completa (91.007 fragmentos), recall@5 en el conjunto de pasajes: índice anterior, 0,05; E5 base en modo híbrido sin reranker, 0,50; con reranker, 0,79 (MRR 0,71). Con 30 candidatos el reranker dio 0,71 y con 60, 0,82, a 2,4 y 4,7 segundos por consulta.

En `retrieval_cases.json` se ampliaron las secciones esperadas de cuatro consultas: el índice nuevo devuelve otras secciones que también responden la consulta (por ejemplo, el apéndice de Django REST Framework de *Test-Driven Development with Python*) y que la anotación original no incluía.

Pendiente: evaluar BGE-M3 como modelo de embeddings; no se midió.
