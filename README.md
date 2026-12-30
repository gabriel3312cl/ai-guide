# ai-guide

Biblioteca local de ingeniería de software que los agentes de desarrollo consultan por MCP. Convierte tus libros EPUB y PDF en Markdown por secciones, los indexa con búsqueda híbrida y entrega cada resultado con su libro, sección y ruta para poder verificarlo.

**Este repositorio no incluye libros, texto extraído ni índices.** Debes aportar archivos que tengas derecho a usar.

## Cómo funciona

```
books/*.epub, *.pdf ──build_library.py──> knowledge/libros ──┐
Apple, Google, W3C ──import_official_guides.py──> knowledge/oficial ──┤
                                    knowledge/guia, docs/ ──┴──ai-guide-index build──> data/library.sqlite3
                                                                                            │
                                                          Agente (cliente MCP) <──stdio── ai-guide-mcp
```

La búsqueda fusiona embeddings multilingües (`intfloat/multilingual-e5-base`, `sqlite-vec`) con texto completo (FTS5) y reordena los candidatos con `BAAI/bge-reranker-v2-m3`. Los modelos se ejecutan localmente.

Herramientas MCP, todas de solo lectura:

| Herramienta | Qué hace |
| --- | --- |
| `search_library` | Busca pasajes en modo `hybrid`, `vector` o `lexical`. |
| `read_section` | Lee una sección completa, con paginación. |
| `list_library_books` | Lista los libros y colecciones disponibles. |
| `library_status` | Comprueba la integridad del índice y si está desactualizado. |

## Requisitos

- Python 3.12 o posterior
- [uv](https://docs.astral.sh/uv/)
- [Poppler](https://poppler.freedesktop.org/) para los PDF (`brew install poppler` en macOS)
- Espacio para los modelos, que se descargan a `data/models/` la primera vez que se usan

## Crear tu biblioteca

Copia tus archivos en `books/` y ejecuta:

```bash
uv sync --locked
uv run python scripts/build_library.py
uv run ai-guide-index build
uv run ai-guide-index status
```

Para añadir las guías oficiales de Apple, Google y W3C, ejecuta esto antes de `ai-guide-index build`:

```bash
uv run python scripts/import_official_guides.py
```

Prueba una búsqueda:

```bash
uv run ai-guide-index search "cómo evaluar un agente" --mode hybrid --limit 5
```

## Conectar un agente

El servidor usa stdio. Por ejemplo, desde la raíz del repositorio:

```bash
claude mcp add --scope user ai_guide_library -- uv --directory "$PWD" run ai-guide-mcp
```

Los detalles de uso, filtros y diagnóstico están en [la guía del MCP](knowledge/guia/mcp-y-busqueda-vectorial.md). La skill [`consultar-biblioteca`](.agents/skills/consultar-biblioteca/SKILL.md) define el flujo de consulta para agentes.

## Estructura

| Ruta | Contenido |
| --- | --- |
| `src/ai_guide_mcp/` | Fragmentación, embeddings, índice, CLI y servidor MCP |
| `scripts/` | Extracción de libros, importación de guías, validación y evaluación |
| `knowledge/guia/` | Guías propias aplicadas a un agente inmobiliario |
| `docs/` | Especificación, decisiones y tareas de ese agente |
| `tests/` | Pruebas y casos de recuperación |

Los enlaces de `knowledge/guia/` a `../libros/` y `../oficial/` apuntan a contenido que no se publica.

## Desarrollo

Estas pruebas no necesitan una biblioteca y son las que ejecuta CI:

```bash
uv run pytest -q tests/test_build_library.py tests/test_chunking.py tests/test_official_guides.py
```

`tests/test_library.py`, `tests/test_mcp.py` y `scripts/evaluate_retrieval.py` se escribieron para la biblioteca privada original: exigen un índice construido y, en parte, libros concretos. `evaluate_retrieval.py` también usa `tests/fixtures/retrieval_cases_passages.json`, que no se publica porque contiene frases literales de los libros.

## Privacidad

La biblioteca y las consultas se quedan en tu equipo. La red se usa para descargar dependencias, modelos y guías oficiales. No mezcles la biblioteca con datos de clientes ni la conectes a un agente de producción.

## Licencia

[MIT + NO CLAUDE (MITNC-1.0)](LICENSE). No es una licencia de código abierto aprobada por la OSI: excluye a Anthropic y sus afiliadas. Cubre el código y los documentos de este repositorio, no los libros ni las guías de terceros que proceses con él.
