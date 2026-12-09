# Settings sync

Sensor `settings_sync` (`SettingsSyncSensor`). Code: `dagster/app/definitions/sensors/settings_sync.py`. Index: [README](README.md).

## 1. Purpose

Switches the sensors from their node settings, so nexus-api never calls Dagster. A sensor has the setting `sensor.<name>` (value `{}`) only when the operator or a node admin overrides it; its `enabled` flag is the switch.

- A sensor with no setting uses the chart default (`fnDagster.sensors`: the sensor's own entry, else `defaults.enabled`). Dagster never creates or deletes settings.
- Each sensor of the code location gets the Dagster status its setting asks for: enabled is `RUNNING`, disabled is `STOPPED`.
- An existing setting always wins over the chart. nexus-api stores the settings and never reads their names.

Who changes a setting afterwards:

- An admin with an `operate` grant on the `sensor` setting group: `PUT /global/settings/sensor.<name>`, or `fncli start-sensor` / `stop-sensor`, which set `enabled` and keep the value.
- A `Setting` resource in git (`config/settings.yaml`): the nexus operator writes it (the Operator role may change every setting group). Deleting the resource deletes the setting; the sensor then follows the chart default again.

Dagster only reads settings: it holds no write permission on them (ADR 0037).

## 2. When it runs

- Interval sensor, at most once per its minimum interval, from the chart (30 s by default). A change takes effect on its next tick.
- Always on: its default status is `RUNNING`, whatever `SENSORS_INITIAL_STATUS` says, and it never changes itself.
- It launches nothing: it ends every tick with a skip reason naming the sensors it started and stopped.
- A sensor switched in the Dagster UI is switched back on its next tick: the setting is the record.

## 3. Intervals

Intervals are not settings. A sensor's `minimum_interval_seconds` is fixed when the code location loads, from the chart's `fnDagster.sensors` (the `SENSORS_CONFIG` environment variable): `defaults.minIntervalSeconds`, or the sensor's own entry under `sensors`. Nothing is read from nexus-api at load. Changing an interval is a chart change.

```yaml
fnDagster:
  sensors:
    defaults: {enabled: true, minIntervalSeconds: 30}
    sensors:
      task_reconcile_sensor: {minIntervalSeconds: 120, enabled: false}
```

## 4. What it reads and writes

| Who | Call | Note |
|---|---|---|
| nexus-api | `GET /global/settings?group=sensor` | Only the sensor group; Dagster reads it through `*.read.all` |
| Dagster webserver | GraphQL `repositoriesOrError` (`SERVICES_DAGSTER_URI`) | Every sensor with its status; only the `dagster-fn` code location's are changed |
| Dagster webserver | GraphQL `startSensor` / `stopSensor` | Only for a sensor whose status differs from its setting |

## 5. Flow chart

```mermaid
flowchart TD
    A([Tick]) --> B["List the sensors (GraphQL)"]
    B --> C["GET /global/settings?group=sensor"]
    C --> D{"Next sensor?"}
    D -->|"settings_sync, or another code location"| D
    D -->|yes| E{"Has a setting?"}
    E -->|no| F["enabled from the chart"]
    F --> G
    E -->|yes| G{"enabled matches its status?"}
    G -->|no| H["startSensor or stopSensor"]
    G -->|yes| D
    H --> D
    D -->|"none left"| Z(["Skip reason: started, stopped"])
```
