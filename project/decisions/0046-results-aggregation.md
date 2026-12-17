# 0046: Results aggregation

Status: proposed. Two options are open; neither is decided or preferred yet.

## Context

A project runs the same task on several hospital nodes. Each node's results are reviewed by that hospital's data
controller and must then be collected in one place for the researcher.

- A data controller sees only their own hospital's results, before and after review.
- Today a GitHub Actions workflow in the central organisation copies approved results from each data controller's
  repository into a per-project repository. The push credential lives in the central organisation, never at a hospital.
- A hospital node runs in the hospital's own cluster, so any credential it holds can be read by the hospital.
- On GitHub a credential that can push can also read.

## Options

### 1. Central aggregator node

- Each hospital node delivers results to its own local results repository, as now. Merging the results pull request is
  the data controller's approval.
- A node run by the project coordinator, not a hospital, has read access to each hospital's results repository. It
  collects approved results and opens a pull request with them on the project's aggregate repository, one folder per
  hospital.
- Hospital nodes hold no credential for the aggregate repository or for each other's repositories.
- Works with plain git and with DVC (ADR 0045). With DVC, the aggregator resolves each hospital's pointers and copies
  the data into the project's storage, so it needs read access to every hospital's storage.
- Does what the GitHub Actions workflow does today, inside FN, on GitHub and Gitea alike. Needs network access to every
  hospital's Git host.

### 2. Sites push to the project's storage (DVC only)

- On approval, each node uploads the data to the project's storage with a write-only credential (S3 and Azure Blob
  support put without read) and pushes only the DVC pointer files to the aggregate repository.
- No aggregator and no cross-site reads. Other sites see pointers (hashes and file names) and the spec and run record,
  but cannot read the data, so none of those may be sensitive.
- Needs DVC and a project storage credential on every site. Plain git has no write-only credential, so it does not
  apply to projects without DVC.

## Consequences

- Either option keeps the access boundary.
- Analysis results only. ML results, which may need results passed back into later tasks, are a separate decision.
- The GitHub Actions workflow keeps working until an option is chosen.

## Alternatives considered

- Hospital nodes push plain git results straight to the aggregate repository: the push credential can also read, so
  every hospital could read every other hospital's results. Acceptable only if the partners drop the access boundary.
- A separate relay service that only accepts pushes: one more service to run and secure, for what option 1 gives.

## Open questions

- Which option, agreed with the other project partners.
- Where the aggregate repository and the project's storage live.
- How an aggregator reaches hospital Git hosts and storage it cannot reach directly (option 1).
