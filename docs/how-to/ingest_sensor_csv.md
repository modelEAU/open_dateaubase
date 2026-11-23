# Ingest Sensor CSV

For one-off or small-scale sensor imports, you can post scalar CSV data directly to the API. For production pipelines, use the [YAML importer](../getting-started.md#6-running-the-importer).

## Prerequisites

- The parameter and unit already exist in the database (names must match exactly; unknown names return 422).
- You know the data acquisition system (`das_name`) and the signal interface (`signal_interface_name`, the PLC, basestation or controller) the readings come from.
- You have an [API access token](authenticate_with_the_api.md).

## Example: tagged scalar series

```bash
curl -X POST http://localhost:8000/api/v1/ingest/sensor \
  -H "Authorization: Bearer eyJ..." \
  -H "Content-Type: application/json" \
  -d '{
    "das_name": "PlantSCADA",
    "signal_interface_name": "PlantPLC",
    "tag": "TIT-101",
    "parameter_name": "Total suspended solids",
    "unit_name": "mg/L",
    "values": [
      {"timestamp": "2025-09-10T10:00:00Z", "value": 185.0},
      {"timestamp": "2025-09-10T10:15:00Z", "value": 192.3}
    ]
  }'
```

`signal_interface_name` is required. One interface carries many tags; a channel is identified by interface, tag, parameter, provenance and processing step. The API creates the `Channel` on first ingest and returns the `channel_id` and `rows_written`. Unknown DAS and interface names are created with a warning, unless `"strict": true`, which returns 422 instead.

For a direct-connect instrument with no SCADA tag, post to `/ingest/sensor-tagless` with `das_name`, `equipment_name`, `signal_interface_name`, `parameter_name`, `unit_name` and `values`.

## Verify

Open **Operations → Visualize Data**, select the equipment and parameter, and confirm the points appear.

## See also

- [Self-Configuring Ingestion](../architecture/ingestion_routing.md)
- [Ingest Lab Results](ingest_lab_results.md)
