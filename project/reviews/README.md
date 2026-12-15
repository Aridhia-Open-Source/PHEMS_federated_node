# Review notes

One file per stack, holding every review comment on its PRs and what happened to it. New review notes (from reviewers, or our own follow-ups) go here, not in PR descriptions.

Each PR has a section. Each item is one line: who raised it, the file and line, a short summary, and a status:

- `open`: not addressed yet.
- `answered, open`: replied to, change not made yet.
- `resolved`: the thread is resolved on GitHub.
- `fixed in #N`: done in a later PR.
- `deferred`: agreed to do later; say when or where.
- `won't fix`: with a one-line reason.

The files were seeded from the GitHub review threads; keep them in step when a thread changes.

| File | Stack |
|---|---|
| [ci.md](ci.md) | CI |
| [refactor.md](refactor.md) | nexus-api layout refactor |
| [fednode.md](fednode.md) | shared fednode package, API cleanup, settings |
| [auth.md](auth.md) | Keycloak authentication |
| [authz.md](authz.md) | Cedar authorization and grants |
| [operator.md](operator.md) | Kubernetes config operator |
| [flux.md](flux.md) | Flux deployment, Gitea mirror, Pulumi stub |
| [security.md](security.md) | security scanning and remediations |
