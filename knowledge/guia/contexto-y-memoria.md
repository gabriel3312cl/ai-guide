# Contexto, memoria y recuperación

## Problema

El agente necesita continuidad conversacional, conocimiento documental y datos comerciales vigentes. Mezclarlos en una sola memoria dificulta autorización, vigencia, borrado y evaluación.

## Recomendación de las fuentes

RAG construye contexto específico para una consulta en vez de cargar el mismo material en todas las solicitudes. Las fuentes distinguen búsqueda léxica de búsqueda semántica y señalan que la calidad depende del recuperador, el particionado, los filtros y la evaluación, no solo de almacenar embeddings.

## Decisión del proyecto

Mantener cuatro almacenes y contratos separados:

| Almacén | Contenido | Vigencia | Uso por el modelo |
| --- | --- | --- | --- |
| estado de conversación | intención, campos solicitados, referencias temporales | minutos/días | contexto del turno |
| perfil de prospecto | datos consentidos, preferencias, etapa | hasta corrección/borrado | solo con autorización |
| datos comerciales | proyectos, unidades, precios, reglas, agendas | fuente en tiempo real o TTL explícito | solo mediante herramientas |
| biblioteca de ingeniería | libros y guía para desarrollo | edición/hash | solo Codex durante ingeniería |

Persistir hechos estructurados, no una “memoria” libre generada por el modelo. Cada dato debe incluir origen, fecha y alcance de acceso. La biblioteca bajo `knowledge/` nunca se inyecta en una conversación comercial.

## Recuperación inicial

La biblioteca usa capítulos Markdown, índices por libro, índices temáticos y búsqueda textual local. Esta solución es suficiente mientras una evaluación recupere las secciones necesarias con consultas realistas. La búsqueda semántica se añade solo si las pruebas muestran fallos sistemáticos por sinónimos o formulaciones indirectas.

Para documentación comercial, el particionado debe respetar unidades útiles, por ejemplo proyecto, política comercial y versión de lista de precios. La recuperación debe filtrar tenant, rol, estado de publicación y vigencia antes de ordenar por relevancia.

## Cuándo no aplicarla

No usar memoria conversacional para hechos que pueden cambiar, como disponibilidad o precio. No usar similitud semántica para saltarse filtros de autorización. No almacenar datos personales “por si sirven” sin propósito y retención definidos.

## Criterios de aceptación

- Reiniciar el proceso no pierde la etapa confirmada del prospecto.
- Una corrección del usuario reemplaza el dato anterior con trazabilidad.
- Dos tenants nunca comparten resultados aunque los textos sean similares.
- Cada respuesta comercial indica la fuente efectiva o reconoce que no pudo consultarla.
- La evaluación de recuperación mide si aparece la sección correcta, no solo si existe algún resultado.

## Fuentes consultadas

- *AI Engineering*, “6. RAG and Agents”, `ai-engineering-epub-0011`: [texto extraído](../libros/ai-engineering/capitulos/0011-6-rag-and-agents.md).
- *AI Agents in Action, Second Edition*, “6 Working with memory and knowledge RAG for agents”, `ai-agents-in-action-second-edition-epub-0015`: [texto extraído](../libros/ai-agents-in-action-second-edition/capitulos/0015-6-working-with-memory-and-knowledge-rag-for-agents.md).
- *An Illustrated Guide to AI Agents*, “1. Memory”, `an-illustrated-guide-to-ai-agents-epub-0005`: [texto extraído](../libros/an-illustrated-guide-to-ai-agents/capitulos/0005-1-memory.md).
