# Arquitectura del agente inmobiliario

## Problema

Una conversación puede interpretar intención y lenguaje ambiguo, pero no debe decidir por sí sola si existe una unidad, cuánto cuesta, si un horario sigue libre o quién puede ver los datos de un prospecto. Esos hechos cambian y requieren controles deterministas.

## Recomendación de las fuentes

Las fuentes separan el agente que decide cuándo actuar de las herramientas que ejecutan operaciones. También recomiendan comenzar con un alcance acotado, usar componentes simples antes de añadir orquestación y conservar trazas de la conversación, las búsquedas y las llamadas a herramientas.

## Decisión del proyecto

Usar una arquitectura de un solo agente conversacional con servicios de dominio deterministas. No crear varios agentes por módulo en la primera versión.

```text
WhatsApp/web
  -> adaptador de canal
  -> orquestador conversacional
       -> política y autorización
       -> estado estructurado del prospecto
       -> herramientas de dominio
            -> proyectos/disponibilidad
            -> cotizaciones
            -> calendario
            -> CRM/derivación
       -> respuesta
  -> trazas y métricas
```

El modelo puede clasificar intención, pedir datos faltantes, resumir y redactar. El código valida permisos, aplica reglas comerciales, lee datos vigentes, calcula montos, crea reservas y registra derivaciones.

## Cuándo no aplicarla

Separar en varios agentes solo cuando las evaluaciones muestren que un único orquestador falla por exceso de herramientas, contextos incompatibles o flujos independientes que realmente puedan ejecutarse en paralelo. No hacerlo para imitar ejemplos de libros.

## Aplicación por módulo

- Identificación: el canal entrega una identidad técnica; el servicio de prospectos resuelve o crea el registro según una política explícita.
- Calificación: el modelo extrae señales; un esquema valida presupuesto, comuna, tipología, plazo y estado de financiamiento.
- Consulta de proyectos: una herramienta de solo lectura filtra datos vigentes y devuelve fuente y momento de consulta.
- Cotización: un servicio versionado calcula condiciones. El modelo explica el resultado, no inventa números.
- Agendamiento: una herramienta mutante revalida disponibilidad y usa una clave de idempotencia.
- Derivación: el orquestador prepara un resumen estructurado; el servicio de CRM asigna y registra al ejecutivo.

## Criterios de aceptación

- Ningún precio, stock, reserva o asignación se obtiene de memoria del modelo.
- Cada herramienta declara nombre, parámetros tipados, autorización, posibles errores y si produce efectos.
- Toda llamada mutante tiene identidad del actor, identificador de conversación e idempotencia.
- Una traza permite seguir canal, turno, decisión, herramienta, resultado y respuesta sin registrar secretos.

## Fuentes consultadas

- *AI Engineering*, “6. RAG and Agents”, `ai-engineering-epub-0011`: [texto extraído](../libros/ai-engineering/capitulos/0011-6-rag-and-agents.md).
- *AI Agents in Action, Second Edition*, “11 Tips for building agentic systems”, `ai-agents-in-action-second-edition-epub-0020`: [texto extraído](../libros/ai-agents-in-action-second-edition/capitulos/0020-11-tips-for-building-agentic-systems.md).
- *Building Effective AI Agents*, “Common architecture patterns”, `building-effective-ai-agents-pdf-0010-0026`: [texto extraído](../libros/building-effective-ai-agents/capitulos/0004-common-architecture-patterns.md).

