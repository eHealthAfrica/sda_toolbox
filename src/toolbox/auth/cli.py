"""Manage users from the command line, for the first administrator and for a locked-out one.

    python -m toolbox.auth.cli list
    python -m toolbox.auth.cli create-user --username ada --name "A B" --role admin
    python -m toolbox.auth.cli reset-password --username a@b.org
    python -m toolbox.auth.cli sync-users --from /seed/auth.sqlite3

The password is asked for at the prompt (not echoed) or generated; it is never taken from the command line, so
it does not end up in a shell history. In Docker:  docker compose exec app python -m toolbox.auth.cli ...
"""
import argparse
import getpass
import sys

from toolbox.auth import service
from toolbox.auth import store
from toolbox.auth.store import ROLES, connect


def _ask_password() -> str | None:
    first = getpass.getpass('Password (leave empty to generate one): ')
    if not first:
        return None
    if getpass.getpass('Repeat the password: ') != first:
        raise SystemExit('The two passwords differ.')
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='SDA Toolbox users')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('list', help='show every user')
    create = sub.add_parser('create-user', help='add a user')
    create.add_argument('--username', required=True)
    create.add_argument('--name', required=True)
    create.add_argument('--role', required=True, choices=ROLES)
    create.add_argument('--no-force-change', action='store_true', help='do not require a password change at first sign-in')
    reset = sub.add_parser('reset-password', help='set a new password for a user (they must change it at next sign-in)')
    reset.add_argument('--username', required=True)
    sync = sub.add_parser('sync-users', help='copy the users of another auth database into this one (sandbox)')
    sync.add_argument('--from', dest='source', required=True)
    args = parser.parse_args(argv)

    try:
        if args.command == 'list':
            print(f'Accounts are kept in: {store.describe()}')
            for user in service.list_users():
                state = 'active' if user['is_active'] else 'OFF'
                print(f"{user['username']:40} {user['role']:8} {state:7} {user['name']}")
        elif args.command == 'create-user':
            user, temporary = service.create_user(args.username, args.name, args.role, _ask_password(),
                                                  must_change_password=not args.no_force_change, actor='cli')
            print(f"Created {user['username']} ({user['role']}).")
            if temporary:
                print(f'Temporary password (shown once): {temporary}')
        elif args.command == 'reset-password':
            with connect() as conn:
                row = conn.execute('SELECT id FROM users WHERE lower(username) = ?', (service.normalize_username(args.username),)).fetchone()
            if not row:
                raise SystemExit('No user with that name.')
            user, temporary = service.admin_reset_password(row['id'], {'id': 'cli', 'username': 'cli'}, _ask_password())
            print(f"Password reset for {user['username']}; they must change it at next sign-in.")
            if temporary:
                print(f'Temporary password (shown once): {temporary}')
        elif args.command == 'sync-users':
            print(f'Copied {service.copy_users_from(args.source)} user(s).')
    except service.AuthError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
