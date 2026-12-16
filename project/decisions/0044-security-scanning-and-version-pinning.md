# 0044. Security scanning and version pinning

Status: Accepted, 2026-12-15.

## Context

- **Nothing scans the repository for security problems today.** CI runs pylint, hadolint, helm lint and the tests. A vulnerable base image, a leaked key, an unsafe workflow or an open storage account would merge unnoticed.
- **Versions are loose.** GitHub Actions are pinned to tags, base images to tags, and most CLI tools are "current stable". A tag can move. On 19 March 2026 an attacker force-pushed 76 of 77 version tags of `aquasecurity/trivy-action` to credential-stealing code and published a malicious Trivy release; images referenced by digest were not affected ([GHSA-69fq-xp46-6x23](https://github.com/aquasecurity/trivy/security/advisories/GHSA-69fq-xp46-6x23)). A scanner that runs in our CI with our tokens is as exposed as anything else we install.
- **What needs scanning:**
  - container images: `nexus-api-fn`, `dagster-fn`, `nexus-ui-fn`, `nexus-operator-fn`, `keycloak-fn`, `kc-init-fn`, `alpine-fn`, and the `demo-fn` task image (names from `docker-bake.hcl`);
  - Python dependencies (`requirements*.txt`) and UI npm dependencies (`nexus/ui/package-lock.json`);
  - the Helm chart, Kubernetes manifests, Dockerfiles and the Flux configuration (`k8s/`, `build/`, the deployment repository files);
  - Pulumi programs (`pulumi/`, ADR 0034, [PR #773](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/773));
  - secrets in files and in git history;
  - our own Python code;
  - the GitHub workflows.
- **The repository is public and GPL-3.0.** Tools that run only in CI ship nothing and link nothing, so their licences do not touch ours. The tools should still be open source.
- **Scanners disagree.** Each finds things the others miss and raises findings the others call noise. Choosing needs data from this repository, not opinions.

## Decision

One rule for versions: **every version is locked to a hash, and one bot proposes the bumps.** One runner runs the scanners from one pinned container with one config, and starts report-only.

### Tools

| Area | Tool | Why over the alternative |
|---|---|---|
| Images, dependencies | Trivy (`vuln`) | Over Grype: no loose name matching and no unfixed noise. Over pip-audit and `npm audit`: one tool and one report for Python and npm. |
| Chart, manifests, Dockerfiles, Flux | Trivy (`misconfig`) | Over Checkov and KICS: good enough for Helm and Kubernetes, and no second configuration tool to run. |
| Secrets in files | Betterleaks (in MegaLinter) | Finds everything Trivy's secret scanner finds. |
| Secrets in git history | Gitleaks, in its own job | Over TruffleHog: it never sends a found key to the provider to "verify" it. |
| Our Python code, Pulumi Python | Semgrep | Over Bandit: focused findings, custom rules, and the same tool covers Pulumi. |
| GitHub workflows | zizmor and actionlint | zizmor finds security problems (injection, over-broad permissions, unpinned actions); actionlint finds syntax and expression errors. Neither does the other's job. |
| Version bumps | Renovate | Over Dependabot version updates: it updates mise tools and Action commit pins and keeps the version comment. Dependabot security alerts stay on, since they cost nothing. |
| Action pins | pinact | Rewrites tags to full commit SHAs with a version comment, and checks that every Action is pinned. |
| Runner | MegaLinter | One pinned image, one config, one SARIF upload. |

#### Comparison result

A report-only run of every candidate on [PR #798](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/798) (CI, 2026-12-07) decided which tools stay.

| Area | Kept | Dropped | Why |
|---|---|---|---|
| Dependencies | Trivy | Grype, OSV-Scanner | Grype matches loosely by product name (CPE) and reports unfixed CVEs: 178 extra findings, mostly noise, and the slowest tool (108 s). OSV-Scanner: 49 extra findings, all warnings with no severity split (80 s). Every Trivy finding was confirmed by another tool. |
| Configuration | Trivy | Checkov, KICS | Checkov found 7 that Trivy missed, not worth a second tool with its own ignores and pins. KICS produced no results. |
| Code | Semgrep | Bandit | Bandit had 2118 findings, almost all notes; Semgrep's 18 are focused. |
| Secrets | Betterleaks, Gitleaks | TruffleHog, Trivy's secret scanner | TruffleHog found nothing (0; 18 s). Trivy's secret scanner found nothing Betterleaks did not. |
| Workflows | zizmor, actionlint | none | Neither does the other's job. |

### Overlaps

- **Secrets:** Trivy's secret scanner is off (`scanners: [vuln, misconfig]`). Betterleaks reads the files and Gitleaks walks the history, so each secret finding has one owner.
- **Trivy and Semgrep both look at code-adjacent files** (Dockerfiles, YAML). Trivy owns configuration; Semgrep owns source.

### Pulumi

Trivy config does not read Pulumi programs: it reads rendered Terraform, CloudFormation and Kubernetes files, not Python that calls a provider. Checkov does not either, which is one reason it is not added. So:

- **Semgrep custom rules on the Pulumi Python** catch the known-bad settings (public blob access, an AKS cluster with no network policy, a Key Vault with purge protection off).
- **Pulumi CrossGuard policies** run on `pulumi preview` and check the planned resources. They arrive with the real Pulumi stack, not with this ADR.

### Runner

MegaLinter runs the tools from one container image with one config file (`.mega-linter.yml`), and writes SARIF that goes to GitHub code scanning (free for a public repository). Every finding lands in the Security tab and on the pull request, whichever tool made it.

The workflow pins the MegaLinter image by digest, not by tag: the Action's own `action.yml` points at a tag, so pinning only the Action commit would still pull a mutable image.

### Version pinning

- **GitHub Actions** are pinned to the full commit SHA with the version in a comment (`uses: actions/checkout@<sha> # v7.0.1`). `pinact run` rewrites them and `pinact run --check` fails CI on an unpinned one.
- **CLI tools** are declared in `mise.toml` and locked with the mise lockfile (`mise.lock`, which records checksums). CI installs them through mise, so CI and a developer's machine run the same versions.
- **Container images** (base images in Dockerfiles, the MegaLinter image, images in the chart values) are pinned by digest next to their tag.
- **Renovate** proposes the bump for every one of these, plus pip (`pip-compile` output) and npm, one pull request each, grouped by ecosystem.

### Licences

All open source, and none ships with the node.

| Tool | Licence |
|---|---|
| Trivy | Apache-2.0 |
| Gitleaks, Betterleaks | MIT |
| Semgrep | LGPL-2.1 (the community rules are under the Semgrep Rules License) |
| zizmor, actionlint, pinact, mise | MIT |
| Renovate, MegaLinter | AGPL-3.0 |

AGPL tools only run in CI; we run them, we do not offer them as a service or distribute them, so the AGPL has nothing to attach to. Gitleaks' official GitHub Action needs a free licence key for organisation repositories, so CI runs the pinned binary instead. MegaLinter v10 replaced Gitleaks with Betterleaks (same author, reads `.gitleaks.toml`); the full history scan runs the Gitleaks binary in its own job, since a runner image rarely gets a full clone.

### Configuration

Scope, ignores and pass bars live in each tool's own file, one per tool. Every ignore carries a reason and an expiry date, so an ignore comes back for review instead of staying for good.

```yaml
# trivy.yaml: what to scan, and what to skip
scan:
  scanners: [vuln, misconfig]
  skip-dirs: [node_modules, charts, .venv]
  skip-files: [nexus/api/openapi.json, nexus/ui/src/api/schema.d.ts]
severity: [CRITICAL, HIGH]
ignore-unfixed: true
```

```yaml
# .trivyignore.yaml: one entry per accepted finding, with a reason and an end date
vulnerabilities:
  - id: CVE-2026-0000
    paths: ["nexus/api/requirements.txt"]
    statement: "Not reachable: the vulnerable parser is never called (checked 2026-11-26)."
    expired_at: 2027-02-26
```

```toml
# .gitleaks.toml: allow a known test value, say why
[allowlist]
description = "Fixtures with fake credentials"
paths = ['''dagster/app/tests/.*''', '''nexus/api/tests/.*''']
```

```yaml
# .mega-linter.yml: scope for every tool in one place
FILTER_REGEX_EXCLUDE: '(node_modules/|charts/|nexus/ui/src/api/schema\.d\.ts|nexus/api/openapi\.json)'
```

**Pass bars**

| Tool | Report only (now) | Gate |
|---|---|---|
| Trivy vulnerabilities | report only | fail on CRITICAL and HIGH with a fix available |
| Trivy config | report only | fail on CRITICAL and HIGH |
| Secrets (Betterleaks, Gitleaks) | report only | fail on any finding |
| Workflows (zizmor, actionlint) | report only | fail on any finding |
| Semgrep | report only | fail on `ERROR` severity; `WARNING` and `INFO` report only |

### Rollout

1. **Report only (done, 2026-12-07).** MegaLinter ran every candidate with errors disabled and uploaded SARIF. Nothing blocked a merge.
2. **Compare (done, 2026-12-15).** A job read each tool's SARIF and wrote a table to the job summary. The result is in "Comparison result" above, and the dropped tools are removed from the run.
3. **Gate the kept tools.** The kept tools move to the pass bars above, one at a time, secrets and workflows first.
4. **Pin and bump.** Actions, tools and images are pinned in the same stack; Renovate is turned on once the pins exist.

## Consequences

- Security findings show up in the Security tab and on pull requests; a finding can be dismissed there with a reason.
- Every ignore has an owner's reason and an expiry; an expired ignore makes the finding visible again.
- Pinned versions mean a bump is always a reviewed pull request, never a surprise. The cost is the volume of Renovate pull requests; grouping keeps it to a handful a week.
- MegaLinter's image bundles its own tool versions, while mise pins the local and standalone ones. The two can drift: a finding can appear in CI and not on a laptop. The MegaLinter image digest is the reference, and Renovate bumps it.
- Early on, report-only runs produce a long list. Triage is a one-off cost.
- CI run time grows by one MegaLinter job and one Gitleaks job.

## Alternatives considered

- **One workflow per tool, built by hand:** the most control, and the most files to keep pinned and updated; every tool needs its own SARIF upload and its own version pin.
- **Trunk Check:** fast, hermetic and pins its tools, but it is vendor-owned (the tool is open source, the hosted parts are not) and it overlaps mise for tool pinning. Reconsider if MegaLinter proves too slow.
- **Super-Linter:** covers formatting and syntax well but has less security coverage than MegaLinter.
- **DefectDojo (an aggregator for findings):** a server to host and feed; far more than one repository needs. The GitHub Security tab does the job.
- **Dependabot for version updates:** does not update mise tools or Action commit pins with a version comment as well as Renovate does. Dependabot security alerts stay on.
- **Grype:** it matches packages loosely by product name (CPE) and reports unfixed CVEs, so most of its 178 extra findings were noise, given the gate fails only on fixable ones. It was also the slowest tool (108 s). Every Trivy dependency finding was confirmed by another tool.
- **pip-audit and `npm audit`:** Trivy covers both in one report.
- **OSV-Scanner:** 49 extra findings, all warnings with no severity split; 80 s.
- **Bandit:** 2118 findings of its own, almost all notes. Semgrep's 18 are focused.
- **Checkov:** 7 configuration findings that Trivy missed. A second configuration tool means a second set of ignores and pins, and it does not read Pulumi Python either. Any of the 7 that matter become Trivy or Semgrep custom rules.
- **KICS:** produced no results in the comparison run.
- **TruffleHog:** found nothing (0 findings); 18 s. Its verification step also sends a found key to the provider to test it.

## Open questions

- Does the Security tab (code scanning alerts) or a monthly written summary serve the people who triage?
- What do CrossGuard policies check, and when does `pulumi preview` run in CI? This belongs to the Pulumi stack's ADR (0034).
- Should the images the node builds be scanned in the same workflow, after `docker buildx bake`, or in a separate release job?
