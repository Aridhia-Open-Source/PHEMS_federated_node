# Demo walkthrough

The demo shows the whole path on one dev cluster: Flux installs the node from a site repository, the project and its repositories appear in nexus-api from the node config in that repository, a merged pull request starts a task, and the results come back as a pull request that a person merges. Every step below is a command and the result you should see. It is the same path a real site follows, with the dev cluster's Gitea in place of the site's git host.

Steps marked **(cluster)** need a running dev cluster. The rest are file edits.

What the demo touches, from the site repository to the results pull request:

```mermaid
flowchart LR
    SR[fn-site repository] -->|read by| FX[Flux]
    FX -->|upgrades| REL[Node release]
    REL -->|renders nodeConfig as| CR[Custom resources]
    CR -->|synced by operator to| API[nexus-api]
    PR[Task pull request] -->|merged into| TR[demo-trigger-repo]
    TR -->|polled by| DG[Dagster]
    DG -->|starts| TP[Task pod]
    DG -->|opens| RPR[Results pull request]
```


## Before you start

You need a dev node from [Run locally](./Run-Locally) steps 1 to 6: the tools, `mise run setup`, a deployed node with Gitea (`mise run deploy`), the demo database (`fncli project deploy`, `fncli project seed demo`, `fncli project setup demo`) and the sensors started (`fncli start-sensor --group all`). Do not run `tilt up` while Flux owns the release.


## 1. Make the demo's git repositories (cluster)

```bash
fncli gitea setup -f config/gitea.yaml -f config/demo.yaml
kubectl apply -f config/gitea.yaml
```

Expected: Gitea has `gitea_admin/demo-trigger-repo` and `gitea_admin/demo-results-repo`, and namespace `fn-operator` has the Secrets `demo-trigger-repo-creds` and `demo-results-repo-creds`, one Gitea OAuth app each. `kubectl get fn -n fn-operator` shows the GitProvider `gitea-local` synced.

Do not `kubectl apply -f config/demo.yaml`. The same records come from the site repository in step 3, and two owners of one resource fight.


## 2. Hand the release to Flux (cluster)

```bash
mise run flux publish 0.0.1-dev
mise run flux up
mise run flux status
```

Expected: `flux status` shows the `fn-site` source and Kustomization ready, and `helm history` shows a new revision of the release made by Flux. `mise run deploy` now refuses, because Flux owns the release. [Flux dev loop](./Flux-Dev-Loop) explains what `up` does.


## 3. Put the project in the site repository

Clone `http://localhost:4000/gitea_admin/fn-site.git` (login `gitea_admin`, password from `kubectl get secret gitea-admin -n fn -o jsonpath='{.data.password}' | base64 -d`). Add this to its `values.yaml`, then commit and push:

```yaml
nodeConfig:
  secrets:
    demo-trigger-repo-creds:
      fromSecret: {name: demo-trigger-repo-creds}
    demo-results-repo-creds:
      fromSecret: {name: demo-results-repo-creds}
  repositories:
    triggers:
      - name: demo-trigger-repo
        uri: http://gitea.fn.svc:4000/gitea_admin/demo-trigger-repo
        secret: demo-trigger-repo-creds
    results:
      - name: demo-results-repo
        uri: http://gitea.fn.svc:4000/gitea_admin/demo-results-repo
        secret: demo-results-repo-creds
  projects:
    - name: demo-gitea
      datasets: [demo-db]
      access:
        - {group: /roles/admins, relation: read}
      repositories:
        triggers:
          - repository: http://gitea.fn.svc:4000/gitea_admin/demo-trigger-repo
            watchDir: specs/
            baseBranch: main
        results:
          repository: http://gitea.fn.svc:4000/gitea_admin/demo-results-repo
          targetDir: results/
          baseBranch: main
```

No secret values are in the file. Each secret names the Kubernetes Secret step 1 made. The dataset `demo-db` is not listed because the projects chart already made it.

The provider stays in `config/gitea.yaml`: its spec has a `name` field of its own, and `nodeConfig.providers` uses `name` for the resource name.


## 4. Watch the project appear (cluster)

```bash
flux reconcile kustomization fn-site -n flux-system --with-source
kubectl get fn -n fn-operator
```

Expected: the NodeSecrets, both Repositories and the Project `demo-gitea` show `Synced`. If one does not, its `Message` says what it waits for ([Node config](./Node-Config#check-it)). The project is now a record in nexus-api: `GET /projects` lists `demo-gitea`, with `demo-db` and both repositories assigned.


## 5. Ask for a task with a pull request (cluster)

```bash
fncli demo --project demo-gitea
```

The demo reads the Project resource first and stops if it is not synced. Before each step it says what the step does. **Enter** runs it.

1. It opens a pull request in `demo-trigger-repo` that adds one task spec under `specs/`, and merges it.
2. Within a sensor interval, Dagster stores the merged pull request, nexus-api makes a trigger for `demo-gitea` and the trigger becomes a task.
3. The task pod starts in namespace `tasks` with the `demo-fn` image and reads `demo-db`.

Expected: the task's status goes `PENDING`, `QUEUED`, `RUNNING`, `SUCCESS` (the demo prints each, and waits up to 5 minutes).


## 6. Review the results pull request (cluster)

Expected: a new branch in `demo-results-repo` with `results.zip`, `spec.json` and `run.json` under `results/`, and a pull request from it. The result's step is `OPENED`.

The demo's next step merges it, as a reviewer would after reading it. Within a sensor interval the result's step becomes `MERGED`.

To see the failure path, run `fncli demo --project demo-gitea triggers/examples/demo-failing.json`: the task ends `FAILED` and nothing is delivered.


## 7. Take it back down (cluster)

Remove the `nodeConfig` block from `values.yaml` and push: the operator soft-deletes the project and its repositories, and the Gitea repositories stay. `mise run flux down` hands the release back to `mise run deploy`.


## Read more

- [ADR 0031](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0031-gitops-deployment-with-flux.md): why a site deploys through Flux, and what was weighed against it.
- [ADR 0032](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0032-declarative-node-config-through-an-operator.md): why node config is custom resources synced by an operator.
- [ADR 0030](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0030-fncli-demo-only-walks-the-pull-request-process.md): why `fncli demo` only walks the pull request.
- [flows.md](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/docs/architecture/flows.md): each sensor and job the task passes through.
- [Architecture](./Architecture#how-a-task-runs): the same path, explained.
