# Especificación funcional del agente inmobiliario

Estado: borrador operativo. Los nombres de CRM, calendario, tenants, monedas y reglas comerciales quedan por conectar al proyecto real.

## Objetivo

Atender prospectos por canales conversacionales, identificar necesidades, consultar oferta vigente, generar cotizaciones reproducibles, agendar atención y derivar a una persona sin inventar datos ni confirmar efectos que no se hayan persistido.

## Intenciones admitidas

1. Identificar o recuperar prospecto.
2. Calificar preferencias: ubicación, tipología, presupuesto, plazo, financiamiento y propósito.
3. Buscar y comparar proyectos autorizados.
4. Generar una cotización versionada.
5. Consultar y reservar horarios.
6. Derivar a un ejecutivo con resumen y motivo.

Fuera de alcance inicial: negociación autónoma, aprobación crediticia, firma de documentos, cambios de precio, cancelaciones sin política definida y cualquier acción financiera.

## Invariantes

- El modelo no es fuente de precios, stock, condiciones, agenda ni permisos.
- Toda respuesta distingue información confirmada, dato aportado por el usuario e inferencia.
- Una mutación requiere autorización efectiva y devuelve un identificador persistido.
- Ante datos faltantes, el agente pregunta solo lo necesario para continuar.
- Ante ambigüedad o riesgo, deriva con el contexto reunido y sin ocultar el fallo.
- Los datos personales y comerciales quedan fuera de la biblioteca de ingeniería.

## Estado mínimo del prospecto

```json
{
  "prospect_id": "string|null",
  "tenant_id": "string",
  "channel_identity": "string",
  "consent": {"status": "unknown|granted|revoked", "recorded_at": "datetime|null"},
  "preferences": {
    "locations": [],
    "property_types": [],
    "budget": {"currency": "string|null", "min": null, "max": null},
    "purchase_horizon": "string|null",
    "financing_status": "string|null",
    "purpose": "residence|investment|unknown"
  },
  "stage": "new|qualifying|exploring|quoted|scheduled|handed_off",
  "last_confirmed_at": "datetime|null"
}
```

## Resultado conversacional

Cada turno produce una respuesta al canal y un registro interno estructurado con intención, campos confirmados, campos pendientes, fuentes comerciales consultadas, herramientas invocadas y estado siguiente. El texto al usuario nunca reemplaza ese registro.

## Cierre de una acción

- Consulta: se cierra con datos, vigencia y fuente efectiva.
- Cotización: se cierra con `quote_id`, versión, desglose y vencimiento.
- Agendamiento: se cierra con `booking_id`, fecha, zona horaria y responsable.
- Derivación: se cierra con `handoff_id` y destino confirmado o con un estado de cola explícito.

