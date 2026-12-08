# Settings sync

Sensor `settings_sync` (`SettingsSyncSensor`). Code: `dagster/app/definitions/sensors/settings_sync.py`, and `intervals.py` beside it. Index: [README](README.md).

## 1. Purpose

Applies the node settings to the other sensors, so nexus-api never calls Dagster. Each sensor has the node setting `sensor.<name>` = `{"interval_seconds": int}` (optional), and the setting's own `enabled` flag switches the sensor. This sensor gives each sensor of the code location the Dagster status that flag asks for (no setting is on, a disabled setting is stopped), and reloads the code location when an enabled sensor's `interval_seconds` differs from the interval Dagster loaded. A sensor with no `interval_seconds` it keeps the interval in code (`SENSORS_MIN_INTERVAL_SECONDS`). nexus-api stores the settings and never reads their names.

Where the settings come from:

- The chart seeds one per sensor (`settings.seed` in values.yaml): nexus-api's `db-migrations` init container inserts each missing one after the migrations and never overwrites one.
- An admin with an `operate` grant on the `sensor` setting group changes one: `PUT /global/settings/sensor.<name>`, or `fncli start-sensor` / `stop-sensor`, which set `enabled` and keep the rest.
- A `Setting` resource in git (`config/settings.yaml`): the nexus operator writes it (the Operator role may change every setting group). Deleting the resource deletes the setting.

## 2. When it runs

- Interval sensor, at most once per `SENSORS_MIN_INTERVAL_SECONDS` (default 30 s). A change takes effect on its next tick.
- Always on: its default status is `RUNNING`, whatever `SENSORS_INITIAL_STATUS` says, and it never changes its own status or interval.
- It launches nothing: it ends every tick with a skip reason naming the sensors it started, stopped and reloaded for.
- A sensor switched in the Dagster UI is switched back on its next tick: the setting is the record.

## 3. Intervals

A sensor's `minimum_interval_seconds` is fixed when the code location loads, so `intervals.py` reads the settings from nexus-api once then (one `GET /global/settings`); if nexus-api cannot be read, every sensor keeps the interval in code and the warning is logged. When a setting's `interval_seconds` differs from the interval the webserver shows, this sensor calls `reloadRepositoryLocation`, at most once a tick. The code server runs `dagster code-server start`, which loads the definitions in a subprocess it restarts on a reload, so the new intervals are read with no pod restart. A reload while nexus-api is down keeps the code intervals, and the next tick tries again.

## 4. What it reads and writes

| Who | Call | Note |
|---|---|---|
| nexus-api | `GET /global/settings` | Every setting; Dagster reads them through `*.read.all` on `Global` |
| Dagster webserver | GraphQL `repositoriesOrError` (`SERVICES_DAGSTER_URI`) | Every sensor with its status and interval; only the `dagster-fn` code location's are changed |
| Dagster webserver | GraphQL `startSensor` / `stopSensor` | Only for a sensor whose status differs from its setting |
| Dagster webserver | GraphQL `reloadRepositoryLocation` | When an interval differs, once a tick |

## 5. Flow chart

```mermaid
flowchart TD
    A([Tick]) --> B["GET /global/settings"]
    B --> C["List the sensors (GraphQL)"]
    C --> D{"Next sensor?"}
    D -->|"settings_sync, or another code location"| D
    D -->|yes| E{"enabled (missing = true) matches its status?"}
    E -->|no| F["startSensor or stopSensor"]
    E -->|yes| G{"interval_seconds differs from the loaded interval?"}
    F --> G
    G -->|yes| H["Note it for a reload"]
    G -->|no| D
    H --> D
    D -->|"none left"| I{"Any interval differs?"}
    I -->|yes| J["reloadRepositoryLocation dagster-fn"]
    I -->|no| Z(["Skip reason: started, stopped, reloaded for"])
    J --> Z
```
