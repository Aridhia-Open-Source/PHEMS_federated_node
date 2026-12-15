"""
`fncli login` saves a nexus-api login in the context file (bootstrap/context.yaml, gitignored), after signing in once
with it. Every other command signs in with it unless --username / --password or FN_USERNAME / FN_PASSWORD say otherwise.
"""

import click
import yaml

from fednode.cli.cmds.target import context_option
from fednode.http import BackendSession


@click.command("login")
@click.option("--username", required=True, help="The nexus-api username.")
@click.option("--password", required=True, help="The nexus-api password.")
@context_option
def login_command(username, password, context):
    """Sign in to the node's nexus-api once, then save the username and password in the context file."""
    BackendSession(context.node.url, username, lambda: password).login()
    data = yaml.safe_load(context.path.read_text())
    data["node"]["credentials"] = {"username": username, "password": password}
    context.path.write_text(yaml.safe_dump(data, sort_keys=False))
    context.path.chmod(0o600)
    click.echo(f"Signed in to {context.node.url} as {username}; saved in {context.path}")


COMMANDS = [login_command]
