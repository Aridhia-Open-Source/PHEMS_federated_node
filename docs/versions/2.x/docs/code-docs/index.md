# Code docs

One page per Python module, generated from the docstrings each time the docs are built. They are for people working on the code. The REST API is documented in [Using the API](../Using-The-API.md) and the [API reference](../api/index.md).

Three packages, each with its own section in the menu:

- **fednode**: the shared clients, settings and `fncli`.
- **nexus-api**: the backend (`nexus/api/app`). Modules are named `nexus_api.*`.
- **Dagster**: the pipelines (`dagster/app`). Modules are named `dagster_app.*`.

Tests and migrations are left out.
