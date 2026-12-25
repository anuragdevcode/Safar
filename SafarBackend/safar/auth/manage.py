"""CLI utility to manage private Safar accounts without opening public signup.

Usage (from SafarBackend/):
    .venv/bin/python -m safar.auth.manage create --email judge@safar.com --password '...' --name Judge
    .venv/bin/python -m safar.auth.manage list
    .venv/bin/python -m safar.auth.manage delete --email judge@safar.com
"""

import argparse

from ..storage import Store
from .store import AuthStore


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage private Safar auth accounts.")
    sub = parser.add_subparsers(dest="command", required=True)

    create_p = sub.add_parser("create", help="Create or update a user account.")
    create_p.add_argument("--email", required=True)
    create_p.add_argument("--password", required=True)
    create_p.add_argument("--name", default="Guest")
    create_p.add_argument("--role", default="guest", choices=["owner", "guest"])

    sub.add_parser("list", help="List existing user accounts (never prints hashes).")

    del_p = sub.add_parser("delete", help="Delete a user account and revoke its sessions.")
    del_p.add_argument("--email", required=True)

    args = parser.parse_args()
    store = Store()
    auth = AuthStore(store.engine)
    try:
        if args.command == "create":
            user = auth.upsert_user(args.email, args.password, name=args.name, role=args.role)
            print(f"Saved account: {user['email']} ({user['role']})")
        elif args.command == "list":
            for user in auth.list_users():
                print(
                    f"- {user['email']} | {user['name']} | {user['role']} | active={user['isActive']}"
                )
        elif args.command == "delete":
            removed = auth.delete_user(args.email)
            print("Deleted account." if removed else "Account not found.")
    finally:
        store.engine.dispose()


if __name__ == "__main__":
    main()
