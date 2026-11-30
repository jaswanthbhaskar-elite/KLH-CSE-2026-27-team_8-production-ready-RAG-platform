"""
Local management commands. These run on the server machine only; there is no
HTTP endpoint that can create an administrator.

    python -m auth.manage create-admin --email you@klh.edu.in --name "Your Name"
    python -m auth.manage reset-password --email you@klh.edu.in
    python -m auth.manage reset-mfa --email you@klh.edu.in      (lost phone AND recovery codes)
    python -m auth.manage list-users

The password is asked for interactively (hidden). For scripts it can come from
the ADMIN_PASSWORD environment variable instead. Nothing is hardcoded.
"""

import argparse
import getpass
import os
import sys

import database
from uuid import uuid4

from auth import mfa_service, repository, service
from auth.errors import AuthError
from governance.audit import log_auth_event


def _read_password(confirm: bool) -> str:
    env = os.environ.get("ADMIN_PASSWORD")
    if env:
        return env
    first = getpass.getpass("Password: ")
    if confirm and first != getpass.getpass("Repeat password: "):
        raise AuthError(422, "password_mismatch", "The passwords do not match.", "rejected")
    return first


def _create_admin(args) -> int:
    name = args.name or os.environ.get("ADMIN_NAME") or input("Full name: ")
    email = args.email or os.environ.get("ADMIN_EMAIL") or input("Email: ")
    password = _read_password(confirm=True)
    user = service.create_admin(full_name=name, email=email, password=password)
    print(f"Administrator created: {user.email} (status: {user.status})")
    return 0


def _reset_password(args) -> int:
    email = args.email or input("Email: ")
    user = service.reset_password(email=email, password=_read_password(confirm=True))
    print(f"Password changed for {user.email}. Existing sessions were ended.")
    return 0


def _reset_mfa(args) -> int:
    """For an administrator who lost both the authenticator and the recovery codes."""
    email = args.email or input("Email: ")
    user = mfa_service.reset_for_user(email)
    log_auth_event(trace_id=uuid4(), action="mfa_reset", decision="allow", target_user_id=user.user_id,
                   reason="Reset with the local management command; sessions ended")
    print(f"Two-step verification removed for {user.email}. Their sessions were ended; "
          "they set it up again at the next sign-in.")
    return 0


def _list_users(_args) -> int:
    print(f"{'status':<11}{'role':<12}{'email'}")
    for user in repository.list_users():
        print(f"{user.status:<11}{user.role:<12}{user.email}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Account management for the Knowledge Platform.")
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create-admin", help="create an approved administrator")
    create.add_argument("--email")
    create.add_argument("--name")
    create.set_defaults(run=_create_admin)

    reset = commands.add_parser("reset-password", help="set a new password for an account")
    reset.add_argument("--email")
    reset.set_defaults(run=_reset_password)

    reset_mfa = commands.add_parser("reset-mfa", help="remove an administrator's authenticator and recovery codes")
    reset_mfa.add_argument("--email")
    reset_mfa.set_defaults(run=_reset_mfa)

    commands.add_parser("list-users", help="show all accounts").set_defaults(run=_list_users)

    args = parser.parse_args(argv)
    database.init_db()
    try:
        return args.run(args)
    except AuthError as error:
        print(f"Error: {error.reason}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
