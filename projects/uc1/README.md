# UC1 on the dev node: from git clone to a results PR

UC1 is the cardiac benchmarking study (R, OMOP CDM 5.4). Its source is the private
`PHDS-centralized-services/MVP-Code` repo, so it is not in this one. Everything else is here:
`projects/uc1/` holds the database, the seed and the node project it runs as. The general
mechanics are in [README.md](../README.md).

## Today: by hand

Needs the dev cluster up with Tilt (or the port-forwards for nexus-api 5000, Gitea 4000 and
Dagster 3000), `fncli` on PATH, and `.dev.env` at the repo root. Run everything from the repo
root. If `fncli project` says "No such command", run `mise run setup` in this checkout.

```bash
git clone https://github.com/PHDS-centralized-services/MVP-Code projects/sources/uc1
fncli project deploy          # the projects release, with the uc1-omop database
fncli project build uc1   # localhost:5001/uc1-fn:latest (slow: R package restore)
fncli project seed uc1    # dummy OMOP data into uc1-omop
fncli project setup uc1   # project "uc1" in the node
fncli project run uc1     # trigger PR -> task -> results PR in Gitea uc1-results-repo
```

`deploy`, `seed`, `setup` and `run` can be rerun after a failure. `fncli project run uc1 --local` runs the
image in docker straight against the database, with no node involved, to tell an analysis
failure from a node one.

| Step | What it does | Where |
|---|---|---|
| `deploy` | helm upgrade of the `projects` release: Postgres, database `uc1-omop`, role `uc1_omop_user`, generated password | namespace `projects` |
| `build` | `docker buildx bake` with `projects/uc1/docker-bake.hcl`: builds `projects/sources/uc1`, pushes `uc1-fn` to the kind registry | host Docker |
| `seed` | checks the release is up, loads the synthetic OMOP data over `kubectl exec` (recreating its schemas) | namespace `projects` |
| `setup` | checks the release is up, waits for the dataset `uc1-omop` (at `db-datasets.projects.svc`, made by `deploy`) to sync, then `fncli gitea setup` and `kubectl apply` of `config/projects/uc1.yaml` (Gitea repos `uc1-trigger-repo` and `uc1-results-repo`, their tokens, and project `uc1`), and waits for it to sync; needs `bootstrap/context.yaml` | backend + Gitea |
| `run` | starts the sensors, opens and merges a PR with `projects/uc1/trigger.json`, watches the task and the results PR | Gitea + Dagster |

A full run takes about 8 minutes, nearly all of it in the R cohort building. The data is
small (832 patients); the time goes on the many small queries the R packages run.

### Tear down and redeploy

```bash
fncli project teardown uc1 -y   # remove project "uc1" and its repositories from the node (the dataset stays until `down`; Gitea repos stay)
fncli project down           # or: uninstall the release
fncli project deploy             # back again (the database files survive `down`)
fncli project setup uc1      # `seed uc1` too if you wiped the data
fncli project run uc1        # `build uc1` first only if the source changed
```

To start from empty data, after `down`: `kubectl delete ns projects` and
`sudo rm -rf ~/.fn/data/projects`.

### Dev mode

`run` and `run --local` pass `DEV_ENV` from your shell to the task, e.g.
`DEV_ENV='{"UC1_DEV":"1"}' fncli project run uc1`: fewer cohorts, for proving the pipeline.
Without it the whole study runs. `UC1_DEV` needs R changes that are not on MVP-Code's main yet. Without them
the variable is ignored and the full study runs, which still works, only slower.

## Planned: one command

```bash
fncli project all uc1
```

Not built yet. It would run, in order:

1. **Clone** when `sources/uc1` is missing: `SOURCE_REPO` and `SOURCE_REF` from
   `project.env`, authenticated with `GH_TOKEN` from `.dev.env` (it needs read access to
   MVP-Code), so nobody has to log in. An existing `sources/uc1` is left as it is.
2. **`setup`**, **`build`**, **`run`** as above.

Each step is idempotent, so a failed `all` is fixed and run again.

Also planned: `run --local` waits for its port-forward with a socket connect instead of
`pg_isready`, so the host needs no Postgres client.

Open:

- `SOURCE_REF`: MVP-Code's `main`, or a branch carrying the dev-mode R changes (needs the
  MVP-Code owners' agreement).
