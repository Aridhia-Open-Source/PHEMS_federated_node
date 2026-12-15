# operator stack: review notes

PRs: #700, #716, #690, #698, #697, #699. Format and statuses: see [README](README.md).


## #700 feat: operator stack (open)

- No review comments.

## #716 docs(adr): 0032 Kubernetes Nexus Operator (open)

- No review comments.

## #690 feat(k8s): kopf operator core (open)

- **CodePint** `nexus/operator/nexus_operator/sync.py:169`: **Claude:** A Repository is keyed in nexus-api by `spec.uri` (and `spec.type`), but both are editable. Change the uri or type on an existing resource and the update creates a new record while the old one stays in nexus-api for good, since delete only ever looks up the current spec. Fix: make `uri.... Status: open
- **CodePint** `k8s/federated-node/templates/_helpers.tpl:302`: **Claude:** "Never the release namespace" is only a comment. If `operator.watchNamespaces` lists the release namespace, the operator gets `secrets: get` there, and a NodeSecret with `fromSecret: {name: kc-secrets}` copies the node's own Keycloak credentials into nexus-api. Fix: `fail` in this hel.... Status: open

## #698 feat(k8s): operator nexus secrets (open)

- No review comments.

## #697 feat(k8s): operator on grants (open)

- **CodePint** `nexus/operator/nexus_operator/sync.py:77`: **Claude:** status.access records every wanted entry, including a group grant that already existed (say from an approved data access request). When that entry later leaves the spec, the operator deletes a grant it never made, which breaks "other grants stay". Fix: decide by the grant's `created_b.... Status: open

## #699 docs: operator docs and wiki (open)

- No review comments.
