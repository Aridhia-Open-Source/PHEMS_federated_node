# Interface review pack (placeholder)

Clients change the node only through Flux and the operator. Before beta, every interface they or the operator depend on
is reviewed, marked keep or change, then frozen (additive changes only after beta).

To review, one page each, generated from the code:

- [ ] CRDs (operator resources)
- [ ] Chart values (`values.yaml`, `values.schema.json`)
- [ ] Roles, sign-in and the Cedar policies
- [ ] The API, admin routes included (`openapi.json`)
- [ ] Database schema and the Keycloak realm migrations
- [ ] Secret key names
- [ ] Task env vars (the task image contract)
- [ ] Index page linking these to `project/QA/` and the ADRs

Tracked in xo as T-162.
