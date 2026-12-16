# Prompt: generate the 2.x wiki pages

The prompt used to write the Design-Decisions, Security-And-Governance, Architecture and
Demo-Walkthrough pages of the 2.x wiki (`docs/versions/2.x/docs/`). Give it to a coding assistant
as it is. It is kept here so the pages can be regenerated the same way. It is not part of the
published docs or the wiki.

````
You are updating the Federated Node 2.x wiki in docs/versions/2.x/docs/ (repo: PHEMS_federated_node). The wiki is the readable, searchable account of how the node works and why. The readers are technical reviewers, data controllers at partner organisations, and developers who will work on the node. Write ONE coherent set of pages for all of them. Do not label sections by audience and do not write "for data controllers" or "for developers". Define every internal term once, in plain words, where it first appears. Plain, specific, concrete prose. No marketing tone, no emoji, no filler. Define once, link after.

SOURCES
- The ADRs in project/decisions/ and the pages in docs/architecture/ (entities, flows, revoke-and-enabled, sensors/) are the source of truth. Read them and the existing pages (Architecture.md, Node-Config.md, Authentication.md, Datasets.md, Projects.md, Operations.md, Deploy-With-Flux.md, Flux-With-GitHub.md, Flux-With-Local-Gitea.md) first. Do not audit the code for the index, the architecture reasoning or the diagrams.
- EXCEPTION: every claim in Security-And-Governance.md must be confirmed with one targeted grep or file read (network policy, resource limits, the approval step, revocation, secret handling, roles). If a claim does not hold, leave it out and list it in the final report. State only what is true today.

DELIVERABLES
1. Design-Decisions.md: a searchable index of every ADR, grouped by theme (tasks and their lifecycle, state and records, git and result delivery, access and authorization, node configuration and deployment, tooling). Per ADR: number linked to its file, one sentence for the decision, one for the reason, one for the trade-off. Link to the ADR; do not copy it.
2. Security-And-Governance.md: what happens to data and who decides. Cover: where analysis runs and what leaves the node; task isolation (network egress, resource limits, no cross-project access); the human approval step on results (a pull request); how a project is granted datasets and how access is revoked (enabled, revoked, soft delete: ADR 0008, 0026); how credentials are stored and kept out of config and logs (ADR 0007); who can do what (roles, grants, policies: ADR 0035 to 0037); what is audited and where to see it; what the node does NOT do, stated honestly. One "where to look in the code" line per claim.
3. Architecture.md: add the reasoning for each major design choice, with links into Design-Decisions.md, add the diagrams below, and fix anything stale.
4. Demo-Walkthrough.md: the exact steps and expected result for the demo (deploy through Flux, projects and datasets appear from node config, a pull request triggers a task, results come back as a reviewed pull request). Mark the steps that need a running cluster.
5. Link the new pages from the wiki home, sidebar or index the same way existing pages are linked, and from docs/README.md (update its reading order). Do not touch ADR contents or the 1.x-* pages.

STRUCTURE OF EVERY SECTION (Architecture, Security-And-Governance, each theme in Design-Decisions)
- Open with two or three plain sentences saying what it is and why it is built this way, then its one diagram if it has one. No label or heading for this opener. A reader who stops here has the right idea.
- Then the detail under ordinary topic subheadings that name the thing (for example "Refused moves", "Where credentials live"), not generic ones. Do not repeat the opener.
- Close with a heading "Read more": a short list of links, each labelled by what it gives: the ADR (the decision and the alternatives), the matching page in docs/architecture/ (states and flows), and the Code docs page (generated from the Python docstrings). Link only what exists.
- Use this same pattern on every page. Do not use the words "layer", "summary", "overview level" or "deep dive" in headings or text.

EXAMPLES
Add a short worked example (4 to 6 lines: the situation, what the node does, the outcome) under an ordinary subheading such as "Example: revoking access" in Security-And-Governance, Architecture (one end-to-end example tied to the task sequence diagram), Projects and Datasets. Not in Design-Decisions or purely mechanical sections. Do not use "As a ..., I want ..." user-story format.

CODE DOCS
"Code docs" are generated Python documentation built from docstrings with mkdocstrings (not an API reference; the REST API is already documented in Using-The-API and the swagger pages). Link to Code docs pages only once those pages exist on your branch; leave a note in your final report listing the links still to add. The Code docs pages are not published to the GitHub wiki, so on the wiki link to the docs site by absolute URL or leave the link out.

DIAGRAMS (mermaid in the pages, no images)
Required: (a) system context: researcher, data controller, node, git provider, with the data boundary drawn; (b) components inside the node (nexus-api, Keycloak, Postgres, Dagster, operator, Gitea or GitHub, the task pods) and who calls whom; (c) the life of a task, as a sequence diagram from pull request to approved results; (d) the trust view: what runs inside the node, what crosses out, and the approval gate; (e) task and result state machines from nexus/api/app/rules/state_rules.py; (f) how deployment works: Git deployment repo, Flux, Helm chart, operator syncing node config to nexus-api.
Rules: a diagram answers one question and has a one-line caption above it saying which. At most about 12 nodes; split rather than cram. Label every edge with a verb. Use flowchart for structure, sequenceDiagram for time, stateDiagram-v2 for states. Names match the code and ADRs. Reuse and adapt the diagrams already in docs/architecture/. Use a neutral default theme so it renders on GitHub light and dark (subgraphs and layout: elk are fine). Check that every diagram renders with mermaid-cli (npx @mermaid-js/mermaid-cli) or a mermaid parser, and fix errors.

RULES
- Docs only, no code changes. Follow AGENTS.md. The docs build runs mkdocs build --strict, so links must be right.
- Work on a new branch off stack/verify and open a PR titled docs(wiki): design decisions, security and governance, following .github/PULL_REQUEST_TEMPLATE/pull_request_template.md. Do not merge.
- Final report: pages added or changed, claims you could not verify, ADR versus code mismatches, Code docs links still to add, and how you checked the diagrams render.
````
