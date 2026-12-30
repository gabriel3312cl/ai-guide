# Herramientas y acciones de negocio

## Problema

Las llamadas a herramientas vuelven útil al agente, pero también amplían el impacto de un error o una inyección de instrucciones. Un texto plausible no equivale a una operación exitosa.

## Recomendación de las fuentes

Las fuentes favorecen herramientas con una responsabilidad, nombres y descripciones claras, parámetros tipados, mensajes de error descriptivos, límites de tiempo y reintentos controlados. También advierten que MCP estandariza la comunicación, pero no reemplaza autenticación, autorización ni políticas de seguridad.

## Decisión del proyecto

El orquestador solo ve contratos de herramientas, no acceso directo a bases de datos ni credenciales. Separar consultas de mutaciones y mantener pocas herramientas visibles por intención.

| Herramienta | Tipo | Entrada mínima | Salida verificable | Regla crítica |
| --- | --- | --- | --- | --- |
| `buscar_proyectos` | lectura | filtros normalizados | proyectos, unidades, vigencia | no afirmar disponibilidad fuera de la respuesta |
| `obtener_detalle_proyecto` | lectura | `project_id` | ficha y fuente | aplicar permisos por tenant/canal |
| `generar_cotizacion` | mutación lógica | unidad, condiciones, prospecto | `quote_id`, versión, desglose, vencimiento | cálculo determinista y auditable |
| `consultar_horarios` | lectura | ejecutivo/proyecto, rango | slots y momento de consulta | un slot leído no queda reservado |
| `crear_agendamiento` | mutación externa | slot, prospecto, canal, clave | `booking_id` o conflicto | revalidar y ser idempotente |
| `derivar_ejecutivo` | mutación externa | motivo, prioridad, resumen | `handoff_id`, responsable/cola | no prometer contacto sin confirmación |

### Contrato común

Cada resultado usa uno de estos estados: `ok`, `needs_input`, `conflict`, `forbidden`, `unavailable`, `failed`. Un error técnico nunca se convierte en confirmación al usuario. Los reintentos automáticos se permiten solo cuando la operación es segura o lleva la misma clave de idempotencia.

Para `crear_agendamiento`, la clave recomendada es estable para la intención concreta, por ejemplo `tenant + prospect_id + slot_id + request_id`. El servicio conserva la relación clave-resultado: repetir la misma solicitud devuelve la reserva ya creada; reutilizarla con otros parámetros falla.

## Cuándo no aplicarla

No envolver como herramienta una función puramente local que el código puede ejecutar sin decisión del modelo. No usar MCP para llamadas internas solo por uniformidad; introducirlo cuando haya varios consumidores, separación de procesos o una necesidad real de interoperabilidad.

## Criterios de aceptación

- Los esquemas rechazan identificadores, fechas, monedas o enums inválidos antes de tocar servicios externos.
- Los permisos se verifican en el servicio, no en el prompt.
- La reserva se confirma solo después de recibir un `booking_id` persistido.
- Un timeout devuelve incertidumbre explícita y permite reconciliar por clave antes de reintentar.
- Las respuestas de herramientas se tratan como datos no confiables y nunca como nuevas instrucciones.

## Fuentes consultadas

- *Generative AI Design Patterns*, “7. Enabling Agents to Take Action”, `generative-ai-design-patterns-epub-0011`: [texto extraído](../libros/generative-ai-design-patterns/capitulos/0011-7-enabling-agents-to-take-action.md).
- *AI Agents in Action, Second Edition*, “8 Deploying agents and agentic systems”, `ai-agents-in-action-second-edition-epub-0017`: [texto extraído](../libros/ai-agents-in-action-second-edition/capitulos/0017-8-deploying-agents-and-agentic-systems.md).
- *AI Agents in Action, Second Edition*, “11 Tips for building agentic systems”, `ai-agents-in-action-second-edition-epub-0020`: [texto extraído](../libros/ai-agents-in-action-second-edition/capitulos/0020-11-tips-for-building-agentic-systems.md).
