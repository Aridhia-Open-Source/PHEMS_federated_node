"""
Federated node dev tooling. `.dev.env` is found by searching up from the current directory, and
--env-file (or FNCLI_ENV_FILE) names a second env file that wins over it. Which node, and the defaults of the
commands, are in bootstrap/context.yaml (bootstrap/examples/context.yaml); the node's config is the fn.aridhia.com
resources in config/, which kubectl applies and the nexus operator syncs (ADR 0032), not the env:

    fncli --help
    fncli gitea setup -f config/gitea.yaml -f config/repositories.yaml
    kubectl apply -f config/
    kubectl kustomize projects/demo/config | flux envsubst | kubectl apply -f -
"""

import logging
import sys

import click
from dotenv import find_dotenv, load_dotenv

from fednode.cli.cmds import actions, common, gitea, hello_world, login, node_project, pr, project, secret, sensor, simulate, state, trigger, user, verify


@click.group()
@click.option(
    "--env-file", envvar="FNCLI_ENV_FILE", default=None,
    help="An env file, found from the current directory up, that wins over .dev.env and the shell.",
)
@click.option("--username", default=None, help="The nexus-api username (else FN_USERNAME, else `fncli login`).")
@click.option("--password", default=None, help="The nexus-api password (else FN_PASSWORD, else `fncli login`).")
def cli(env_file, username, password):
    common.given_login.clear()
    common.given_login.update({key: value for key, value in (("username", username), ("password", password)) if value})
    sys.stdout.reconfigure(line_buffering=True)
    load_dotenv(find_dotenv(".dev.env", usecwd=True))
    if env_file:
        path = find_dotenv(env_file, usecwd=True)
        if not path:
            raise click.ClickException(f"{env_file} not found. From the repo root: cp {env_file}.example {env_file}")
        load_dotenv(path, override=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
    )


for module in (hello_world, login, actions, trigger, node_project, project, secret, pr, sensor, state, simulate, verify, gitea, user):
    for command in module.COMMANDS:
        cli.add_command(command)
