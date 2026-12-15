"""
`fncli user add` makes a node user (POST /global/users): a Keycloak account with a temporary password, shown once.
Only an Administrator may add a user, and only the SuperUser an Administrator.
"""

import click

from fednode.cli.cmds.target import context_option, open_target

ROLES = {"users": "Users", "administrator": "Administrator"}


@click.group("user")
def user_group():
    """The node's users."""


@user_group.command("add")
@click.argument("email")
@click.option(
    "--role", type=click.Choice(list(ROLES), case_sensitive=False), default="users", show_default=True,
    help="The user's role. administrator needs a SuperUser login.",
)
@context_option
def add_command(email, role, context):
    """Add the user EMAIL (their username too) and print the username and the temporary password."""
    api = open_target(context)
    user = api.session.post("/global/users", json={"email": email, "role": ROLES[role.lower()]}).json()
    click.echo(f"Username: {user['username']}")
    click.echo(f"Temporary password: {user['tempPassword']}")


COMMANDS = [user_group]
