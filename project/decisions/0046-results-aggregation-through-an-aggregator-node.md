# 0046: Results aggregation through an aggregator node

Status: proposed

## Context

A project runs the same task on several hospital nodes. Each node's results are reviewed by that hospital's data
controller and must then be collected in one place for the researcher.

- A data controller sees only their own hospital's results, before and after review.
- Today a GitHub Actions workflow in the central organisation copies approved results from each data controller's
  repository into a per-project repository. The push credential lives in the central organisation, never at a hospital.
- A hospital node runs in the hospital's own cluster, so any credential it holds can be read by the hospital.

## Decision

- Each hospital node delivers results to its own local results repository, as now. Merging the results pull request is
  the data controller's approval.
- One node, run by the project coordinator rather than a hospital, is the project's aggregator.
- The aggregator has read access to each hospital's results repository. It collects approved results and opens a pull
  request with them on the project's aggregate repository, one folder per hospital.
- Hospital nodes hold no credential for the aggregate repository or for each other's repositories.
- The aggregator role is node configuration: a project resource names the hospital results repositories it collects.

## Consequences

- The access boundary holds: a hospital can read only its own repository, and only the coordinator and the researcher
  see the combined results.
- The GitHub Actions workflow is replaced by FN, so collection works the same on GitHub and Gitea.
- The aggregator needs network access to every hospital's Git host.
- Analysis results only. ML results, which may need results passed back into later tasks, are a separate decision.
- Independent of ADR 0045: with DVC, the aggregator collects the pointers and copies the data between storages.

## Alternatives considered

- Hospital nodes push straight to the aggregate repository: on GitHub a push credential can also read, so every
  hospital could read every other hospital's results.
- Keep the GitHub Actions workflow: works on GitHub only, and sits outside FN.
- Sites push straight to the project's storage when DVC is on (ADR 0045): on approval, each node uploads the data to
  the project's storage with a write-only credential (S3 and Azure Blob support put without read) and pushes only the
  DVC pointer files to the aggregate repository. No aggregator and no cross-site reads; other sites see pointers
  (hashes and file names) but cannot read the data. Approved data leaves the hospital into central storage, which the
  partners must accept, and file names must not be sensitive. Plain git has no write-only credential, so this works
  only for projects with DVC on; a good candidate for the DVC path.
- A separate relay service that only accepts pushes: one more service to run and secure for the same result.

## Open questions

- Agreement from the other project partners on the boundary and on where the aggregate repository lives.
- How the aggregator authenticates to hospital Git hosts it cannot reach directly.
