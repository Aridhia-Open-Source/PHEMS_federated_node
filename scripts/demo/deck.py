"""Build the customer onboarding demo deck (.local/demo/deck.pptx) and a PNG preview per slide.

Usage: .local/demo/venv/bin/python scripts/demo/deck.py [VIDEO_DIR]
VIDEO_DIR defaults to .local/demo/keep/github and holds 01-infrastructure.mp4 .. 05-ui-tour.mp4. A missing video becomes a placeholder box.

Edit the SLIDES list below (title, bullets, image or video, notes). The build fails if any text overflows its box.
"""
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR
from pptx.util import Emu, Inches, Pt

ROOT = Path(__file__).resolve().parents[2]
HOME = ROOT / ".local" / "demo"
MAIN_CHECKOUT = Path(subprocess.run(
    ["git", "-C", str(ROOT), "rev-parse", "--path-format=absolute", "--git-common-dir"], check=True, capture_output=True, text=True,
).stdout.strip()).parent  # the diagrams are untracked files of the main checkout
DIAGRAMS = MAIN_CHECKOUT / ".claude" / "docs" / "demo-diagrams"
OUT = HOME / "deck.pptx"
PREVIEW = HOME / "deck-preview"
POSTERS = HOME / "deck-posters"
FONT_FILE = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"  # wider than the pptx font (Arial), so the check is conservative
FONT_BOLD_FILE = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_NAME = "Arial"

BG = "1e1e2e"
TEXT = "e6e6f0"
ACCENT = "89b4fa"
MUTED = "a6adc8"
W, H = 13.333, 7.5  # inches
MARGIN = 0.6
TITLE_PT, BODY_PT, SUB_PT = 40, 28, 24
COL_HEAD_PT, COL_BODY_PT = 30, 24  # service slides: two columns, same sizes on every one
LINE = 1.25  # line height as a multiple of the font size
PARA_GAP_PT = 10
BOX_INSET = 0.1  # inches, each side

# Each slide: title, bullets (max 4), image or video (file name), notes. "kind" is title, text, image, fullimage or video.
FB = ".local/demo/keep/github"


SLIDES = [
    dict(
        kind="title",
        title="Running the PHEMS Federated Node",
        bullets=["How it is built, and how a site runs it with GitOps"],
    ),
    dict(
        kind="fullimage",
        title="Architecture",
        image="0-architecture.png",
    ),
    dict(
        kind="services",
        title="Services (1/5)",
        cols=[
            dict(head='Traefik (Gateway API)', bullets=['Reverse proxy and ingress controller for the node', 'The only ingress point: all external traffic enters through its Gateway', 'Terminates TLS and routes to nexus-ui, nexus-api and Keycloak']),
            dict(head='nexus-api (FastAPI)', bullets=['Stores projects, datasets, repositories and tasks', 'Enforces the state and access rules: decides every state change', 'Applies its own database migrations on every deploy']),
        ],
    ),
    dict(
        kind="services",
        title="Services (2/5)",
        cols=[
            dict(head='nexus-ui (React)', bullets=['The administration console for the node', 'A web application that uses the nexus-api API; it holds no rules of its own', 'Shows projects, tasks, results, users and grants']),
            dict(head='Postgres', bullets=['The database behind nexus-api and Keycloak', 'Two separate databases on one server', 'In production the site provides the server; connections use TLS']),
        ],
    ),
    dict(
        kind="services",
        title="Services (3/5)",
        cols=[
            dict(head='Keycloak (OIDC)', bullets=['Stores accounts, authenticates logins, issues tokens', 'For people and for system accounts (the operator, Dagster)', 'Holds the one node role per account; nothing per project']),
            dict(head='Dagster', bullets=['The pipeline engine; executes the decisions nexus-api makes', 'Sensors watch git for merged requests and launch each task', 'Packages the results and delivers them as a pull request']),
        ],
    ),
    dict(
        kind="services",
        title="Services (4/5)",
        cols=[
            dict(head='Task pods', bullets=["Runs the researcher's analysis container", 'One short-lived pod per task, in the tasks namespace, with access to its dataset database', 'Network: all ingress denied; egress only to DNS and the listed dataset databases']),
            dict(head='Flux', bullets=['The GitOps engine, running in your cluster', 'Pulls the site repository; installs and upgrades the Helm release', 'Optional: a manual helm upgrade with the same values gives the same result']),
        ],
    ),
    dict(
        kind="services",
        title="Services (5/5)",
        cols=[
            dict(head='SOPS', bullets=['Secrets encrypted before they are committed', 'Git only ever holds ciphertext', "Only the cluster's own key can decrypt them"]),
            dict(head='nexus operator', bullets=["Applies the node's config from git", 'Turns config files into records in nexus-api', "Signs in with its own account, never a person's"]),
        ],
    ),
    dict(
        kind="text",
        title="Auth 1: sign in",
        bullets=[
            "Keycloak stores the accounts and issues the tokens (OIDC)",
            "nexus-api checks every request's token itself, against Keycloak's keys",
            "Users and groups; a site can federate its own identity provider",
            "System accounts: the operator and Dagster each have their own",
        ],
    ),
    dict(
        kind="image",
        title="Auth 2: roles",
        bullets=[
            "NodeAdmin: operates the node; may change or revoke any record",
            "Administrator: creates records; manages those it created",
            "Operator: applies git node config; manages what it syncs",
            "SuperUser: emergency recovery; bypasses grants",
        ],
        image="7-access.png",
    ),
    dict(
        kind="text",
        title="Auth 3: grants and policies",
        bullets=[
            "A grant gives a user or group read, write or manage on one record",
            "Grants can end on a date and can be revoked",
            "Cedar checks every request against the policies: permit and forbid rules",
            "A forbid always wins, even for SuperUser",
        ],
    ),
    dict(
        kind="threecols",
        title="Three ways to run the node",
        cols=[
            dict(head='1. Helm only', bullets=['helm install and upgrade with values', 'Configure through the API, UI or fncli']),
            dict(head='2. Helm + operator', bullets=['Node config declared as files in the values', 'Applied by the nexus operator']),
            dict(head='3. Flux + operator', bullets=['Install, upgrade and config from the site repository', 'Every change a reviewed pull request']),
        ],
    ),
    dict(
        kind="image",
        title="GitOps 1: Flux, the software",
        bullets=[
            "The site repository sets the chart version and the site's settings",
            "Flux runs in the cluster and pulls from git; nothing outside pushes in",
            "Install, upgrade: a merged pull request",
        ],
        image="3b-install-node.png",
    ),
    dict(
        kind="image",
        title="GitOps 2: operator, the config",
        bullets=[
            "Config files in git: git hosts, repositories, datasets, projects",
            "The nexus operator applies exactly what was merged",
            "Secrets travel encrypted, SOPS, in the same repository",
        ],
        image="3-deploy-project.png",
    ),
    dict(
        kind="text",
        title='Namespaces and layout',
        bullets=['Release namespace: nexus-api, nexus-ui, Dagster, Traefik, Postgres (optional)', 'keycloak: Keycloak; fn-secrets: dataset logins and git credentials, readable by nexus-api and Dagster only', 'tasks: task pods only, under a NetworkPolicy and a LimitRange; fn-operator: the nexus operator, with no access to the release namespace', 'flux-system: Flux, which applies the site repository; fn-quarantine holds disabled secrets'],
    ),
    dict(
        kind="services",
        title="Dagster sensors",
        cols=[
            dict(head='Pull request to task', bullets=['Ingest: stores each merged pull request of a trigger repository, once', 'Evaluate: reads the spec; the pull request yields a PENDING task or is REJECTED', 'Launcher: for each PENDING task, nexus-api decides; Dagster starts the run']),
            dict(head='Run to results', bullets=['Run status: mirrors the run onto the task and starts delivery on success', 'Reconcile and delivery retry: repair task status; retry failed delivery', 'Results PR sync: opens the results pull request; records merged or closed']),
        ],
    ),
    dict(
        kind="text",
        title='Task lifecycle and pinning',
        bullets=['States: PENDING, then QUEUED, RUNNING, and SUCCESS, FAILED or CANCELED', 'Before launch nexus-api decides; if something the task uses is revoked or changed, it fails with a state_cause', 'At creation a task stores a JSON snapshot of its configuration and a sha256 hash', 'It holds the results repository and dataset connection, not credentials, so rotation reaches running work'],
    ),
    dict(
        kind="text",
        title='How a task reaches its data',
        bullets=["Per run, nexus-api creates a Secret (dataset login) and a ConfigMap (config.json) in the tasks namespace", 'Dagster passes only their names to the pod; it never reads the credentials', 'Both are deleted when the task succeeds, fails or is canceled', 'Engines: PostgreSQL, SQL Server, MySQL, MariaDB, Oracle; egress only to DNS and the datasetEgress databases'],
    ),
    dict(
        kind="video",
        title="Video 1: A cluster and a git host",
        video="01-infrastructure.mp4",
    ),
    dict(
        kind="video",
        title="Video 2: Create the site",
        video="02-site.mp4",
    ),
    dict(
        kind="video",
        title="Video 3: Add a project",
        video="03-project.mp4",
    ),
    dict(
        kind="image",
        title="Task and results flow",
        bullets=[
            "A merged PR in the trigger repository is the approval to run",
            "The task runs in the cluster, against its dataset database",
            "Results come back as a PR for a person to merge",
        ],
        image="5-task-results.png",
    ),
    dict(
        kind="video",
        title="Video 4: Run a task",
        video="04-run.mp4",
    ),
    dict(
        kind="video",
        title="Video 5: Tour of the node's UI",
        video="05-ui-tour.mp4",
    ),
    dict(
        kind="text",
        title="Datasets, results, API, health",
        bullets=[
            "Datasets: registered once, assigned to projects; Postgres, MySQL, MariaDB, MSSQL, Oracle",
            "Results: zipped, pushed as a branch, released by a merged PR",
            "The API and fncli: every UI operation, available from scripts",
            "Health checks: per project and per resource, plus the Dagster UI",
        ],
    ),
    dict(
        kind="text",
        title='Change management',
        bullets=['Upgrade: a pull request that changes the chart version in the site repository; Flux applies it', 'Roll back: revert the pull request. A Helm rollback does not roll the database schema back, so take a snapshot first', 'Secret rotation: PATCH /global/secrets/<label>; with GitOps the operator re-reads the source Secret on a timer', 'Task limits: CPU and memory defaults and caps in the tasks namespace LimitRange (taskCompute)'],
    ),
    dict(
        kind="text",
        title='Operations',
        bullets=['Health: GET /projects/<id>/healthcheck, and one per resource', 'Logs: Dagster UI by port-forward; fncli sensor-status for sensors', 'Audit: created_by, task and result history, git history; no API audit log yet', 'Backups: snapshot the nexus-api and Keycloak databases together'],
    ),
    dict(
        kind="text",
        title='Security 1: network isolation',
        bullets=['Tasks run in their own namespace, apart from nexus-api, Dagster and Keycloak', 'All ingress is denied; egress only to DNS and the dataset databases in datasetEgress', 'The chart refuses an egress rule that opens every destination or port', 'Traefik is the only ingress point: all external traffic enters through its Gateway'],
    ),
    dict(
        kind="text",
        title='Security 2: data and secrets',
        bullets=['Secrets are SOPS-encrypted in git and plain Kubernetes Secrets in the cluster; values never go in chart values or the API', 'Results leave only as a pull request a person reviews and merges', 'Projects and datasets can be switched off (enabled) or withdrawn at once (revoked)', 'A revoked resource blocks the work; nothing is pushed for a revoked task'],
    ),
    dict(
        kind="text",
        title='What changed from 1.x (1/2)',
        bullets=['Backend: a Flask API became nexus-api (FastAPI), with response DTOs and state rules', 'Access: 1.x held per-dataset permissions in Keycloak; 2.x has Keycloak roles, per-record grants and Cedar policies in nexus-api', 'Work: 1.x submitted tasks through the API; 2.x tasks start from merged pull requests, run by Dagster pipelines', 'Results: 1.x review was optional and off by default; in 2.x results always arrive as a pull request'],
    ),
    dict(
        kind="text",
        title='What changed from 1.x (2/2)',
        bullets=['Install and config: Flux installs from a site git repository; the nexus operator applies node config', 'Secrets: encrypted with SOPS in git, decrypted only in the cluster', 'Task network: default-deny, egress only to DNS and listed dataset databases', 'Tooling: a React admin UI and the fncli command line'],
    ),
]


NOTES = {
    "Running the PHEMS Federated Node": (
        ["The node's purpose and the use of pull requests are already known.",
         "Today covers how it is built and how a site runs it.",
         "Order: architecture, services, access, GitOps, then four videos.",
         "The videos cover deploy, add a project, run a task, tour the UI."],
        ["The title only; start with the architecture slide."],
        ["Videos are MP4 files in " + FB + "/.", "Source: .local/demo/deck.pptx, built by scripts/demo/deck.py."],
        None),
    "Architecture": (
        ["One Kubernetes deployment per site.",
         "nexus-api stores projects, datasets, repositories and tasks, and enforces the rules.",
         "Keycloak authenticates users; Dagster runs the pipelines.",
         "Each task runs as a short-lived pod.",
         "Flux and the nexus operator reconcile the node with the site's git repository."],
        ["Site repo, then Flux, then the operator, then nexus-api.", "That path is what the rest of the presentation covers."],
        ["Trigger and results repositories are on GitHub or Gitea.", "Dataset databases are outside the node, reached by task pods only."],
        "Describe it in words: git outside the cluster; the node and datasets inside the site."),
    "Services (1/5)": (
        ["Traefik is the only ingress point; all external traffic enters through its Gateway.",
         "Traefik terminates TLS and routes to nexus-ui, nexus-api and Keycloak.",
         "nexus-api stores projects, datasets, repositories and tasks.",
         "nexus-api enforces the state and access rules and decides every state change."],
        ["The two column headings; one service per column."],
        ["Traefik is an optional subchart; the Dagster UI is not exposed.", "nexus-api runs its own database migrations in an init container.", "Wiki: Architecture.md."],
        None),
    "Services (2/5)": (
        ["nexus-ui is the administration console.",
         "It uses only the nexus-api API, so all rules stay in the API.",
         "Postgres holds nexus-api's data and Keycloak's data.",
         "These are two separate databases on one server."],
        ["nexus-ui and Postgres columns."],
        ["In production the site provides the Postgres server; connections use TLS.", "Back up both databases together.", "Wiki: Architecture.md."],
        None),
    "Services (3/5)": (
        ["Keycloak stores accounts, authenticates logins and issues tokens.",
         "It serves people and system accounts: the operator and Dagster.",
         "Dagster executes the decisions nexus-api makes.",
         "Its sensors watch git, launch tasks, then deliver results as a pull request."],
        ["Keycloak and Dagster columns."],
        ["Keycloak holds one role per account and nothing per project.", "Sensors are covered later in the Dagster sensors slide.", "Wiki: Architecture.md."],
        None),
    "Services (4/5)": (
        ["A task pod runs the researcher's analysis container.",
         "One short-lived pod per task, in the tasks namespace.",
         "A NetworkPolicy denies all ingress.",
         "Egress is allowed only to cluster DNS and the listed dataset databases.",
         "Flux pulls the site repository and installs or upgrades the Helm release."],
        ["The Network bullet under Task pods.", "Flux: pull, not push."],
        ["The datasetEgress list is empty by default.", "Flux is optional: a manual helm upgrade with the same values gives the same result.", "Wiki: Architecture.md, Security-And-Governance.md (Network egress)."],
        None),
    "Services (5/5)": (
        ["SOPS encrypts secrets before they are committed.",
         "Git holds only ciphertext.",
         "Only the cluster's own key can decrypt them.",
         "The nexus operator turns config files in git into nexus-api records.",
         "The operator signs in with its own Operator account."],
        ["SOPS and nexus operator columns."],
        ["The operator runs in the fn-operator namespace.", "Wiki: Architecture.md, Node-Config.md."],
        None),
    "Auth 1: sign in": (
        ["Keycloak stores the accounts and issues the tokens (OIDC).",
         "nexus-api validates every token itself, against Keycloak's keys.",
         "A token carries the user id, one node role and the groups.",
         "A site can federate its own identity provider.",
         "The operator and Dagster sign in with their own accounts."],
        ["The four bullets, top to bottom."],
        ["Access tokens last 5 minutes; refresh tokens last for the session.", "Examples of identity providers: Entra ID, GitHub, LDAP.", "System account passwords are Kubernetes Secrets.", "Wiki: Sign-In-And-Roles.md, Authentication.md; ADR 0035 and 0036."],
        None),
    "Auth 2: roles": (
        ["Each account holds exactly one role; the roles are fixed.",
         "NodeAdmin operates the node, and the first user holds it.",
         "Administrator creates records and manages those it created.",
         "Operator is the nexus operator's account.",
         "SuperUser is for emergency recovery, not routine use."],
        ["The diagram: groups and the node role feed the Cedar policies.", "The four role bullets."],
        ["Two more roles exist: Users (grants only) and System (the Dagster account).", "Wiki: Sign-In-And-Roles.md, The five roles.", "Code: nexus/api/authz/roles.yaml."],
        None),
    "Auth 3: grants and policies": (
        ["A grant gives one user or group one relation on one record.",
         "Relations: read, execute, operate, write, manage.",
         "Grants can expire on a date and can be revoked.",
         "Cedar checks every request, reads included, against the policies.",
         "Nothing is allowed unless a permit matches; a forbid always wins."],
        ["Last bullet: a forbid applies even to SuperUser."],
        ["Lists show only what the caller may read.", "Standard rules are one reviewed file: nexus/api/authz/policies.cedar.", "Wiki: Granting-Access.md; ADR 0037."],
        None),
    "Three ways to run the node": (
        ["A site need not adopt the whole toolchain.",
         "The lowest common denominator is Helm alone.",
         "Adding the nexus operator declares node config as files.",
         "Adding Flux moves install, upgrades and config into the site repository.",
         "Every change then becomes a reviewed pull request."],
        ["The third column: the path used in this demonstration."],
        ["Helm only: configure through the API, UI or fncli.", "Operator: operator.enabled and nodeConfig values; git providers, secrets, repositories, datasets, projects.", "Wiki: Deploy-Core.md, Node-Config.md, Deploy-With-Flux.md."],
        None),
    "GitOps 1: Flux, the software": (
        ["This is the first of two loops.",
         "Flux reconciles the installed software with the site repository.",
         "The repository sets the chart version and the site's settings.",
         "Flux runs in the cluster and pulls; nothing outside pushes in.",
         "Every change is a reviewed commit."],
        ["Site repository, then Flux, then the node being created."],
        ["The repository holds a HelmRepository, a HelmRelease pinning the chart version, values.yaml and SOPS-encrypted Secrets.", "Wiki: Deploy-With-Flux.md; ADR 0031."],
        "The next video shows the same loop running."),
    "GitOps 2: operator, the config": (
        ["This is the second loop.",
         "The operator reconciles the node's configuration with git.",
         "It covers git hosts, repositories, datasets and projects.",
         "A new project is a pull request with several config files.",
         "Once merged, the operator creates the records in nexus-api."],
        ["The config files, then the operator, then the records."],
        ["Resources are custom resources in group fn.aridhia.com/v1alpha1.", "Removal soft-deletes the record.", "Wiki: Node-Config.md; ADR 0032."],
        "The Add a project video shows this loop."),
    "Namespaces and layout": (
        ["The node is split across namespaces so each has its own rules.",
         "Release namespace: nexus-api, nexus-ui, Dagster, optional Traefik and Postgres.",
         "keycloak holds Keycloak; fn-secrets holds project secrets.",
         "tasks holds task pods only, under a NetworkPolicy and LimitRange.",
         "fn-operator holds the operator; flux-system holds Flux."],
        ["Each namespace line; the reason for each separation."],
        ["The release namespace holds no secrets.", "fn-operator has no access to the release namespace.", "fn-quarantine holds the value of a disabled secret.", "Code: k8s/federated-node/values.yaml, global.namespaces. flux-system is Flux's default, not set in the chart."],
        None),
    "Dagster sensors": (
        ["Sensors are checks Dagster runs on an interval, 30 seconds by default.",
         "Ingest stores each merged pull request once.",
         "Evaluate turns a pull request into a PENDING task or rejects it.",
         "The launcher asks nexus-api, then starts the run.",
         "Run-status sensors mirror the run onto the task and start delivery.",
         "The results PR sync sensor opens the results pull request."],
        ["Left column: pull request to task.", "Right column: run to results."],
        ["Reconcile repairs a task status missed while sensors were stopped.", "The delivery retry sensor relaunches failed deliveries.", "A settings sensor switches each sensor on or off.", "Docs: docs/architecture/sensors/*.md; wiki: Operations.md."],
        None),
    "Task lifecycle and pinning": (
        ["A task is created PENDING, from a pull request or the API.",
         "It moves to QUEUED, RUNNING, then SUCCESS, FAILED or CANCELED.",
         "Before launch nexus-api checks everything the task uses.",
         "At creation the task stores a configuration snapshot and its sha256 hash.",
         "Credentials are not in the snapshot, so rotation reaches running work."],
        ["The states bullet, then the snapshot bullets."],
        ["Snapshot: results repository (id, uri, api_uri, target_dir) and dataset (name, host, port, type, schemas).", "The trigger is pinned by the pull request's merge commit.", "A changed or revoked input fails the task, with a state_cause.", "Reference: ADR 0009 (older notes cite 0024, which is the git token ADR)."],
        None),
    "How a task reaches its data": (
        ["For each run, nexus-api creates a Secret and a ConfigMap.",
         "The Secret holds the dataset login; the ConfigMap holds config.json.",
         "Dagster passes only their names to the pod.",
         "Both are deleted when the task ends.",
         "Egress is limited to DNS and the databases in datasetEgress."],
        ["Last bullet: the supported engines and the egress rule."],
        ["Engines: postgres, mssql, mysql, mariadb, oracle; others are refused.", "Connection details reach the container as environment variables.", "A database on a public address that is not listed makes the task time out.", "Code: nexus/api/app/helpers/run_resources.py; wiki: Datasets.md."],
        None),
    "Video 1: A cluster and a git host": (
        ["Setup is four steps; this is the first: the infrastructure.",
         "A local cluster, the images and chart in a local registry, and a git host.",
         "Nothing is installed on the cluster yet."],
        ["The three commands: cluster up, build, gitea up.", "The git host's empty home page."],
        ["Prerequisites: Docker, kind, mise.", "On a real site the cluster and the git host already exist."],
        "Open " + FB + "/01-infrastructure.mp4 in a player."),
    "Video 2: Create the site": (
        ["The second step: one command makes the site repository from our public template.",
         "It installs the chart version and the first user, with the password generated and encrypted.",
         "Flux then reads the site repository and brings the node up.",
         "The first user signs in to an empty node."],
        ["The password, printed once.", "An ENC[ line in the first-user Secret in git.", "Flux status Ready, then the sign-in."],
        ["Prerequisites: flux, sops, age.", "Upgrading later is a change to the one version line."],
        "Open " + FB + "/02-site.mp4 in a player."),
    "Video 3: Add a project": (
        ["The third step: one command adds a project from a git repository.",
         "It makes the project's trigger and results repositories, with their tokens.",
         "The site repository gets the project's source and the repositories, tokens encrypted.",
         "Flux applies it and the operator creates the records.",
         "The repository history shows who added it."],
        ["projects/demo/source.yaml and the global folder in the site repository.", "The Resources tab in nexus-ui."],
        ["The project's own git repository holds its config, dataset and task image build.", "The site database already holds data."],
        "Open " + FB + "/03-project.mp4 in a player."),
    "Task and results flow": (
        ["A merged pull request in the trigger repository approves the run.",
         "The node launches a task that reads only its dataset.",
         "Results leave only as a pull request.",
         "A person at the site reviews and merges it.",
         "There are two human gates, both in git."],
        ["The two pull requests: the first starts the work, the second releases results."],
        ["Delivery pushes a branch with results.zip, spec.json and run.json.", "A zip over 10 MiB is refused.", "Wiki: Security-And-Governance.md, The results pull request."],
        "State the same steps in words."),
    "Video 4: Run a task": (
        ["A researcher opens a pull request in the trigger repository.",
         "The data controller approves it by merging.",
         "Dagster ingests it, runs the task and packages the results.",
         "The results pull request is reviewed and merged.",
         "Sequence: request, approval, run, review, release."],
        ["The merge.", "Ingest, task run and results packaged in Dagster.", "The task succeeded in nexus-ui.", "The results pull request."],
        ["Sensors poll every 30 seconds by default."],
        "Open " + FB + "/04-run.mp4 in a player."),
    "Video 5: Tour of the node's UI": (
        ["nexus-ui is the administration console.",
         "Projects have overview, resources, triggers, tasks and results.",
         "Global lists cover git providers, repositories, datasets and secrets.",
         "Secrets show names only, never values.",
         "Users, roles, grants and the sensor settings are also shown."],
        ["The project tabs.", "The page showing who may do what on the project."],
        ["Everything shown is also available through the API and fncli."],
        "Open " + FB + "/05-ui-tour.mp4 in a player, or sign in live and open the same pages."),
    "Datasets, results, API, health": (
        ["A dataset is registered once and assigned to each project that may use it.",
         "Its login never appears in a spec or in the API.",
         "Results are zipped, pushed as a branch, then released by a merged pull request.",
         "The API and fncli offer every operation the UI does.",
         "Health is checked per project and per resource."],
        ["The four bullets."],
        ["Dataset types: PostgreSQL, SQL Server, MySQL, MariaDB, Oracle.", "GET /projects/<id>/healthcheck, plus one endpoint per resource.", "fncli sensor-status shows sensor state.", "Wiki: Datasets.md, Operations.md, Using-fncli.md."],
        None),
    "Change management": (
        ["Upgrade: a pull request that changes the chart version.",
         "Flux applies the upgraded release once it is merged.",
         "Roll back: revert that pull request.",
         "Take a database snapshot before upgrading.",
         "Rotate secrets through the API, or the source Secret with GitOps."],
        ["The roll-back bullet and its snapshot warning."],
        ["nexus-api applies database migrations in an init container on every deploy.", "A Helm rollback does not roll the schema back.", "Task limits: a LimitRange defaults to 500m CPU and 1Gi memory; caps are 4 CPU and 16Gi.", "nexus-api rejects a spec asking for more when the pull request is evaluated."],
        None),
    "Operations": (
        ["Health endpoints exist per project and per resource.",
         "Run logs are in the Dagster UI, reached by port-forward.",
         "Who did what: created_by, task history and git history.",
         "Back up the nexus-api and Keycloak databases together.",
         "For a pull request that produced nothing, check state_cause and Operations.md."],
        ["The audit bullet: there is no API audit log yet."],
        ["The Dagster UI has no login; use only a port-forward.", "Restoring only one database loses either projects or logins.", "Resource healthchecks: datasets, secrets, providers, trigger and results repositories.", "Wiki: Operations.md, Security-And-Governance.md (What is audited)."],
        None),
    "Security 1: network isolation": (
        ["Task pods run in their own namespace.",
         "All ingress is denied.",
         "Egress is allowed only to DNS and the datasetEgress databases.",
         "The chart refuses an egress rule that opens every destination or port.",
         "Traefik is the only ingress point."],
        ["The second and third bullets."],
        ["A NetworkPolicy is enforced only if the cluster's network plugin supports it; check it.", "The policy is on by default (taskNetworkPolicy.enabled).", "Wiki: Security-And-Governance.md, Task isolation."],
        None),
    "Security 2: data and secrets": (
        ["Secrets are SOPS-encrypted in git.",
         "In the cluster they are Kubernetes Secrets in their own namespace.",
         "Values never appear in chart values, the API or logs.",
         "Results leave only through a reviewed pull request.",
         "A resource can be switched off (enabled) or revoked."],
        ["The last two bullets: revoked blocks work at once."],
        ["If anything a task uses is revoked, nothing is pushed.", "The push precedes the review: restrict who can read the results repository.", "Wiki: Security-And-Governance.md, Credentials and Enabled and revoked."],
        None),
    "What changed from 1.x (1/2)": (
        ["The Flask backend became nexus-api on FastAPI.",
         "In 1.x Keycloak held per-dataset permissions.",
         "In 2.x nexus-api holds grants, checked by Cedar policies.",
         "In 1.x tasks were submitted through the API.",
         "In 2.x a merged pull request starts a task, run by Dagster."],
        ["The Access and Work bullets."],
        ["1.x Task Review was optional and off by default; 2.x results always arrive as a pull request.", "Wiki: 1.x-Architecture.md, 1.x-User-Roles.md, 1.x-Task-Review.md."],
        None),
    "What changed from 1.x (2/2)": (
        ["Flux installs from a site repository; the operator applies config.",
         "Secrets are SOPS-encrypted in git.",
         "The task network is default-deny.",
         "There is now a React admin UI and the fncli command line."],
        ["Each bullet; these are additions in 2.x."],
        ["Say 'new in 2.x'; the 1.x pages do not claim their absence.",
         "Q&A: data stays; only the results zip leaves, as a pull request.",
         "Q&A: no inbound route is needed to start work; the node calls out to git.",
         "Q&A: GitOps is optional; Flux restores what git specifies.",
         "Q&A: revoke stops new tasks, not a running one.",
         "Q&A: audit is git history, nexus-api records and Flux events."],
        None),
}


def format_notes(say, point, detail, fails):
    parts = ["SAY\n" + "\n".join("- " + b for b in say), "POINT AT\n" + "\n".join("- " + b for b in point),
             "DETAIL (if asked)\n" + "\n".join("- " + b for b in detail)]
    if fails:
        parts.append("IF IT FAILS\n- " + fails)
    return "\n\n".join(parts)


for _slide in SLIDES:
    _slide["notes"] = format_notes(*NOTES[_slide["title"]])


def font(size_pt, bold=False):
    return ImageFont.truetype(FONT_BOLD_FILE if bold else FONT_FILE, round(size_pt * 100 / 72))  # 100 px per inch


def wrap(text, fnt, width_in):
    """Word-wrap text to width_in inches; returns the lines."""
    max_px = width_in * 100
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if fnt.getlength(trial) <= max_px:
            line = trial
        else:
            lines.append(line)
            line = word
    lines.append(line)
    return lines


def text_layout(paragraphs, size_pt, bold, width_in, height_in, label, bullet=False):
    """Wrap paragraphs, raise if they do not fit the box. Returns the wrapped lines per paragraph."""
    fnt = font(size_pt, bold)
    inner = width_in - 2 * BOX_INSET - (0.4 if bullet else 0)
    wrapped = [wrap(p, fnt, inner) for p in paragraphs]
    lines = sum(len(w) for w in wrapped)
    used = (lines * size_pt * LINE + max(len(wrapped) - 1, 0) * PARA_GAP_PT) / 72 + 2 * BOX_INSET
    if used > height_in:
        raise SystemExit(f"text overflow on '{label}': needs {used:.2f} in, box is {height_in:.2f} in")
    return wrapped


def layout(slide, video_dir):
    """Geometry in inches for one slide: dict with title, body, media boxes (each x, y, w, h) or None."""
    kind = slide["kind"]
    full_w = W - 2 * MARGIN
    if kind == "title":
        return dict(title=(MARGIN, 2.2, full_w, 2.2), body=(MARGIN, 4.6, full_w, 1.2), media=None)
    if kind in ("services", "threecols"):
        n = 2 if kind == "services" else 3
        hh = 0.8 if kind == "services" else 1.3  # three narrow columns wrap their heads
        cw = (full_w - 0.4 * (n - 1)) / n
        cols = [(MARGIN + i * (cw + 0.4), cw) for i in range(n)]
        return dict(title=(MARGIN, 0.35, full_w, 1.0), body=None, media=None,
                    cols=[((x, 1.6, w, hh), (x, 1.7 + hh, w, 7.2 - 1.7 - hh)) for x, w in cols])
    if kind == "text":
        return dict(title=(MARGIN, 0.5, full_w, 1.1), body=(MARGIN, 1.9, full_w, 5.0), media=None)
    if kind == "video":
        # 16:9 video as large as fits under the title band
        top = 1.5
        vh = H - top - 0.3
        vw = vh * 16 / 9
        return dict(title=(MARGIN, 0.35, full_w, 1.0), body=None, media=((W - vw) / 2, top, vw, vh))
    img = Image.open(DIAGRAMS / slide["image"])
    if kind == "fullimage":
        mh = H - 1.5 - 0.2
        mw = min(mh * img.width / img.height, full_w)
        mh = mw * img.height / img.width
        return dict(title=(MARGIN, 0.35, full_w, 1.0), body=None, media=((W - mw) / 2, 1.5, mw, mh))
    aspect = img.width / img.height
    if aspect > 2:  # wide diagram: full width under the title, bullets below
        mh = min(full_w / aspect, 3.4)
        mw = mh * aspect
        return dict(
            title=(MARGIN, 0.35, full_w, 1.0),
            body=(MARGIN, 1.5 + mh + 0.2, full_w, H - (1.5 + mh + 0.2) - 0.2),
            media=((W - mw) / 2, 1.5, mw, mh),
        )
    mh = H - 1.6 - 0.3  # tall diagram: bullets left, image right
    mw = mh * aspect
    return dict(
        title=(MARGIN, 0.35, full_w, 1.0),
        body=(MARGIN, 1.6, full_w - mw - 0.3, mh),
        media=(W - MARGIN - mw, 1.6, mw, mh),
    )


def body_size(slide):
    return SUB_PT if slide["kind"] in ("image", "title") else BODY_PT


def title_size(slide):
    return 48 if slide["kind"] == "title" else TITLE_PT


def check_fit(slides, video_dir):
    """Measure every text box against its geometry; also check the minimum sizes and the bullet count."""
    for i, slide in enumerate(slides, 1):
        geo = layout(slide, video_dir)
        label = f"slide {i} {slide['title']}"
        assert slide["notes"].strip(), f"{label}: no speaker notes"
        assert len(slide.get("bullets", [])) <= 4, f"{label}: more than 4 bullets"
        assert title_size(slide) >= 36 and body_size(slide) >= 24
        x, y, w, h = geo["title"]
        text_layout([slide["title"]], title_size(slide), True, w, h, label + " title")
        for col, (head_box, body_box) in zip(slide.get("cols", []), geo.get("cols", [])):
            assert len(col["bullets"]) == (3 if slide["kind"] == "services" else 2), f"{label}: wrong bullet count for a column"
            text_layout([col["head"]], COL_HEAD_PT, True, head_box[2], head_box[3], label + " " + col["head"])
            text_layout(col["bullets"], COL_BODY_PT, False, body_box[2], body_box[3], label + " " + col["head"] + " bullets", bullet=True)
        if geo["body"] and slide.get("bullets"):
            x, y, w, h = geo["body"]
            text_layout(slide["bullets"], body_size(slide), False, w, h, label + " bullets", bullet=slide["kind"] != "title")


def extract_poster(video: Path, title: str) -> Path:
    POSTERS.mkdir(parents=True, exist_ok=True)
    poster = POSTERS / f"{video.stem}.png"
    if not video.exists():  # dark placeholder box until the recording exists
        img = Image.new("RGB", (1600, 900), "#11111b")
        fnt = font(48, True)
        d = ImageDraw.Draw(img)
        text = title if title.startswith("Video") else "Video: " + title
        d.text(((1600 - fnt.getlength(text)) / 2, 400), text, font=fnt, fill="#" + TEXT)
        img.save(poster)
        return poster
    subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-ss", "20", "-i", str(video), "-frames:v", "1", str(poster)],
        check=True,
    )
    return poster


def rgb(hex_):
    return RGBColor.from_string(hex_.upper())


def add_text(shape_tf, paragraphs, size_pt, bold, color, bullet):
    shape_tf.word_wrap = True
    shape_tf.vertical_anchor = MSO_ANCHOR.TOP
    for i, text in enumerate(paragraphs):
        p = shape_tf.paragraphs[0] if i == 0 else shape_tf.add_paragraph()
        p.space_after = Pt(PARA_GAP_PT)
        p.line_spacing = 1.0
        run = p.add_run()
        run.text = ("•  " if bullet else "") + text
        run.font.size = Pt(size_pt)
        run.font.bold = bold
        run.font.name = FONT_NAME
        run.font.color.rgb = rgb(color)


def build_pptx(slides, video_dir, posters):
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(W), Inches(H)
    blank = prs.slide_layouts[6]
    for slide in slides:
        s = prs.slides.add_slide(blank)
        s.background.fill.solid()
        s.background.fill.fore_color.rgb = rgb(BG)
        geo = layout(slide, video_dir)
        # accent bar (shape, so it does not rely on colour alone to mark the title)
        bar_y, bar_h = geo["title"][1], geo["title"][3]
        bar = s.shapes.add_shape(1, Inches(0.25), Inches(bar_y + 0.1), Inches(0.12), Inches(bar_h - 0.3))
        bar.fill.solid()
        bar.fill.fore_color.rgb = rgb(ACCENT)
        bar.line.fill.background()
        x, y, w, h = geo["title"]
        tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        add_text(tb.text_frame, [slide["title"]], title_size(slide), True, TEXT, False)
        if geo["body"] and slide.get("bullets"):
            x, y, w, h = geo["body"]
            tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
            add_text(tb.text_frame, slide["bullets"], body_size(slide), False, TEXT if slide["kind"] != "title" else MUTED, slide["kind"] != "title")
        for col, (head_box, body_box) in zip(slide.get("cols", []), geo.get("cols", [])):
            x, y, w, h = head_box
            tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
            add_text(tb.text_frame, [col["head"]], COL_HEAD_PT, True, ACCENT, False)
            x, y, w, h = body_box
            tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
            add_text(tb.text_frame, col["bullets"], COL_BODY_PT, False, TEXT, True)
        if slide["kind"] in ("image", "fullimage"):
            x, y, w, h = geo["media"]
            s.shapes.add_picture(str(DIAGRAMS / slide["image"]), Inches(x), Inches(y), Inches(w), Inches(h))
        if slide["kind"] == "video":
            x, y, w, h = geo["media"]
            if (video_dir / slide["video"]).exists():
                s.shapes.add_movie(
                    str(video_dir / slide["video"]), Inches(x), Inches(y), Inches(w), Inches(h),
                    poster_frame_image=str(posters[slide["video"]]), mime_type="video/mp4",
                )
            else:
                s.shapes.add_picture(str(posters[slide["video"]]), Inches(x), Inches(y), Inches(w), Inches(h))
        s.notes_slide.notes_text_frame.text = slide["notes"]
    prs.save(OUT)


def build_preview(slides, video_dir, posters):
    PREVIEW.mkdir(parents=True, exist_ok=True)
    px = 100
    for i, slide in enumerate(slides, 1):
        img = Image.new("RGB", (round(W * px), round(H * px)), "#" + BG)
        d = ImageDraw.Draw(img)
        geo = layout(slide, video_dir)
        x, y, w, h = geo["title"]
        d.rectangle([25, (y + 0.1) * px, 37, (y + h - 0.2) * px], fill="#" + ACCENT)
        d.text(((x + BOX_INSET) * px, (y + BOX_INSET) * px), "", font=font(10))
        fnt = font(title_size(slide), True)
        ty = (y + BOX_INSET) * px
        for line in wrap(slide["title"], fnt, w - 2 * BOX_INSET):
            d.text(((x + BOX_INSET) * px, ty), line, font=fnt, fill="#" + TEXT)
            ty += title_size(slide) * LINE / 72 * px
        if geo["body"] and slide.get("bullets"):
            x, y, w, h = geo["body"]
            bullet = slide["kind"] != "title"
            fnt = font(body_size(slide))
            by = (y + BOX_INSET) * px
            for text in slide["bullets"]:
                lines = wrap(text, fnt, w - 2 * BOX_INSET - (0.4 if bullet else 0))
                for j, line in enumerate(lines):
                    prefix = "•  " if bullet and j == 0 else ""
                    d.text(((x + BOX_INSET) * px, by), prefix + line if not j else "      " + line, font=fnt,
                           fill="#" + (TEXT if bullet else MUTED))
                    by += body_size(slide) * LINE / 72 * px
                by += PARA_GAP_PT / 72 * px
        for col, (head_box, body_box) in zip(slide.get("cols", []), geo.get("cols", [])):
            x, y, w, h = head_box
            hy = (y + BOX_INSET) * px
            for line in wrap(col["head"], font(COL_HEAD_PT, True), w - 2 * BOX_INSET):
                d.text(((x + BOX_INSET) * px, hy), line, font=font(COL_HEAD_PT, True), fill="#" + ACCENT)
                hy += COL_HEAD_PT * LINE / 72 * px
            x, y, w, h = body_box
            fnt = font(COL_BODY_PT)
            by = (y + BOX_INSET) * px
            for text in col["bullets"]:
                for j, line in enumerate(wrap(text, fnt, w - 2 * BOX_INSET - 0.4)):
                    d.text(((x + BOX_INSET) * px, by), ("•  " + line) if not j else "      " + line, font=fnt, fill="#" + TEXT)
                    by += COL_BODY_PT * LINE / 72 * px
                by += PARA_GAP_PT / 72 * px
        if geo["media"]:
            x, y, w, h = geo["media"]
            src = DIAGRAMS / slide["image"] if slide["kind"] in ("image", "fullimage") else posters[slide["video"]]
            thumb = Image.open(src).convert("RGB").resize((round(w * px), round(h * px)))
            img.paste(thumb, (round(x * px), round(y * px)))
        img.save(PREVIEW / f"slide-{i:02d}.png")


def main():
    video_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else HOME / "keep" / "github"
    video_dir = video_dir if video_dir.is_absolute() else Path.cwd() / video_dir
    check_fit(SLIDES, video_dir)
    posters = {s["video"]: extract_poster(video_dir / s["video"], s["title"]) for s in SLIDES if s["kind"] == "video"}
    build_pptx(SLIDES, video_dir, posters)
    build_preview(SLIDES, video_dir, posters)
    print(f"deck: {OUT} ({len(SLIDES)} slides, videos from {video_dir}); previews in {PREVIEW}")


if __name__ == "__main__":
    main()
