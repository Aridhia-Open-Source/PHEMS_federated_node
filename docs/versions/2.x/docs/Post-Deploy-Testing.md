# Post-Deploy Testing

Use this guide to verify your Federated Node 2.x is healthy before you set up a project and hand it over to users. It checks the install only.


## 1. Check pod status

```sh
kubectl get pods -n federated-node
kubectl get pods -n keycloak
kubectl get jobs -A
```

Every pod should reach `Running`, and the `*-db-init` jobs should show `Completed` (`keycloak-realm-init` is a Deployment: its pod stays `Running`). The first start takes a few minutes while Keycloak and the databases initialise.

If anything is stuck, check its logs:

```sh
kubectl describe pod <pod> -n federated-node
kubectl logs <pod> -n federated-node
```


## 2. Set your hostname

All examples in this guide use `$FN_HOST`.

**If accessing via a public hostname:**
```sh
export FN_HOST=https://fn.your-institution.example.com
```

**If port-forwarding to nexus-api directly (no Traefik):**
```sh
kubectl port-forward -n federated-node service/nexus-api 5000:5000
export FN_HOST=http://localhost:5000
```


## 3. Health check

```sh
curl "$FN_HOST/health_check"
```

It returns `"status": "ok"` when nexus-api can reach Keycloak, and a 502 otherwise. If it stays at 502, give Keycloak a minute and retry, then check the Keycloak pod's logs.


## 4. Login

Log in as the first user, with the email from `firstUserSecret.email` and the password in the secret you created for it. `/login` takes form fields, not JSON, and returns a bearer token:

```sh
PASSWORD=$(kubectl get secret -n keycloak fn-first-user -o jsonpath='{.data.password}' | base64 -d)

TOKEN=$(curl --silent "$FN_HOST/login" \
    -F "username=admin@your-institution.example.com" \
    -F "password=$PASSWORD" | jq -r '.token')
```

The access token lasts 5 minutes; `POST /refresh_token` with the refresh token gets a new pair, for the length of the session (`token.life`, 8 hours by default). See [Using the API](./Using-The-API#refresh-a-token). The Keycloak admin password, if you need it, is in the `kc-secrets` secret in the `keycloak` namespace.

Then check a resource, for example a dataset:

```sh
curl -sS "$FN_HOST/global/datasets/<id>/healthcheck" -H "Authorization: Bearer $TOKEN" | jq
```

A failing check shows in the body with a status of 200, never a 500, and never contains a secret value. On a new node with nothing registered yet, it has little to check.


## 5. Check Dagster

The Dagster UI has no login and no route, so reach it with a port-forward. It listens on port 80, so `3000:3000` fails:

```sh
kubectl port-forward -n federated-node svc/dagster-webserver 3000:80
```

Open http://localhost:3000 and check that the code location loads with no error. Under **Automation** you should see the sensors. They start running, and the `settings_sync` sensor stops any that a node setting or the chart's defaults turn off within a minute or so. With no project yet, they find nothing to do.


## 6. Register a test dataset

A dataset registration tells the node where a research database lives. The node stores the connection details and never copies the data. This step proves the node can reach a database from inside the cluster. Use a database you have, with a login that can read it. The full list of fields and types is in [Datasets](./Datasets).

Store the login as a secret (the keys are `USERNAME` and `PASSWORD`), then register the dataset:

```sh
AUTH=(-H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json")

curl -sS -X POST "$FN_HOST/global/secrets" "${AUTH[@]}" -d '{
  "label": "test-dataset-creds",
  "provider": "K8S",
  "values": {"USERNAME": "db-user", "PASSWORD": "db-password"}
}' | jq

DATASET_ID=$(curl -sS -X POST "$FN_HOST/global/datasets" "${AUTH[@]}" -d '{
  "name": "test_dataset",
  "host": "your-database-host.example.com",
  "port": 5432,
  "type": "postgres",
  "secret_label": "test-dataset-creds",
  "read_schema": "public"
}' | jq -r '.id')

curl -sS "$FN_HOST/global/datasets/$DATASET_ID/healthcheck" "${AUTH[@]}" | jq
```

The healthcheck connects to the database with the stored login. A failure is reported in the body, with a status of 200. If it fails, the message says why: a wrong host or port, a wrong login, or a cluster firewall in between. The healthcheck covers PostgreSQL and SQL Server datasets.

If you registered a throwaway dataset, remove it so the name is free: `DELETE /global/datasets/$DATASET_ID`, and then `DELETE /global/secrets/test-dataset-creds?force=true`. Without `force` the secret is refused while an enabled dataset still uses it.

Whether a **task** can reach the database is a separate question, because task pods are limited by the network policy. A database on a private address works by default. For any other address, list it in `taskNetworkPolicy.datasetEgress` ([Deploy: Core](./Deploy-Core#let-tasks-reach-their-dataset)).


## 7. Run the chart's own tests

```sh
helm test federatednode -n federated-node --logs
```

With `smoketests: true` in your values, the tests also create and delete real rows. The full list of checks for a node is the repo's [deploy and health checklist](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/QA/deploy-and-health.md).


## Next steps

- [Datasets](./Datasets): register the databases tasks will read from.
- [Set up a project](./Set-Up-A-Project): its repositories, its dataset, and enabling it.
- [Researcher guide](./Researcher-Guide): how a researcher asks for a task, once the project is enabled.
- [Operations](./Operations): looking after a running node.
