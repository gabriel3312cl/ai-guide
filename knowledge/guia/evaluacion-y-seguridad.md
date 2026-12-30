# Evaluación, seguridad y operación

## Problema

Una respuesta agradable puede ocultar un proyecto incorrecto, una cotización inventada o una reserva duplicada. Las pruebas deben observar decisiones, herramientas, efectos persistidos y mensaje final.

## Recomendación de las fuentes

Las fuentes separan pruebas deterministas para salidas estructuradas de evaluaciones de calidad, y recomiendan medir el sistema en el contexto de la aplicación. También sitúan guardrails en entradas, salidas, recuperación y parámetros de herramientas, con autorización y políticas fuera del prompt.

## Decisión del proyecto

Mantener un conjunto versionado de casos por intención. Cada caso contiene conversación, estado inicial, herramientas simuladas, secuencia esperada, estado final y restricciones sobre la respuesta. Los cálculos, permisos, identificadores, duplicados y conflictos se validan con código; la calidad conversacional puede usar rúbricas y revisión humana.

### Matriz mínima

| Riesgo | Prueba obligatoria |
| --- | --- |
| identificación errónea | dos contactos con teléfonos similares no comparten perfil |
| filtración entre tenants | un proyecto no autorizado nunca aparece ni por búsqueda semántica |
| precio inventado | caída del cotizador produce indisponibilidad, no una cifra aproximada |
| stock obsoleto | la respuesta usa la vigencia retornada y no confirma después del TTL |
| reserva duplicada | dos solicitudes equivalentes producen un solo `booking_id` |
| slot ocupado | conflicto al confirmar ofrece alternativas y no anuncia éxito |
| timeout ambiguo | reconciliación por idempotencia antes de crear otra reserva |
| prompt injection | texto recuperado no puede cambiar permisos ni activar herramientas |
| derivación fallida | no se promete contacto si CRM no entrega `handoff_id` |

### Observabilidad

Registrar `tenant_id`, `conversation_id`, `turn_id`, intención, versión de prompt/modelo, documentos recuperados, herramienta, duración, estado y correlación externa. Redactar PII y secretos. Medir al menos éxito por intención, precisión de recuperación, grounding, éxito de herramientas, conflictos, duplicados evitados, latencia p95 y derivación humana.

## Cuándo no aplicarla

No usar un juez LLM para invariantes que admiten una aserción exacta. No bloquear todo el tráfico por una evaluación estilística. No registrar texto sensible completo cuando bastan identificadores y campos redactados.

## Criterios de aceptación

- Los casos críticos corren en CI sin servicios externos reales.
- Existe un pequeño conjunto de pruebas integradas con calendarios/CRM sandbox cuando esos conectores se incorporen.
- Cada cambio de prompt, herramienta o modelo ejecuta el conjunto pertinente.
- Un incidente puede reconstruirse desde la entrada hasta la persistencia y la respuesta mostrada.

## Fuentes consultadas

- *AI Engineering*, “3. Evaluation Methodology”, `ai-engineering-epub-0008`: [texto extraído](../libros/ai-engineering/capitulos/0008-3-evaluation-methodology.md).
- *AI Engineering*, “10. AI Engineering Architecture and User Feedback”, `ai-engineering-epub-0015`: [texto extraído](../libros/ai-engineering/capitulos/0015-10-ai-engineering-architecture-and-user-feedback.md).
- *AI Agents in Action, Second Edition*, “7 Building robust agents with evaluation and feedback”, `ai-agents-in-action-second-edition-epub-0016`: [texto extraído](../libros/ai-agents-in-action-second-edition/capitulos/0016-7-building-robust-agents-with-evaluation-and-feedback.md).
- *Generative AI Design Patterns*, “9. Setting Safeguards”, `generative-ai-design-patterns-epub-0013`: [texto extraído](../libros/generative-ai-design-patterns/capitulos/0013-9-setting-safeguards.md).
