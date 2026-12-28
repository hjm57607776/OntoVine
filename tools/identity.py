"""Local administrator controls for OpenID Connect bindings."""
import argparse
import json
import os
import sqlite3

from team_memory.oidc import bindings, link, unlink
from team_memory.projects import DEFAULT_HOME, ProjectStore


def main(argv=None):
    parser = argparse.ArgumentParser(description="管理统一身份与知藤本机账号的绑定")
    parser.add_argument("--home", default=DEFAULT_HOME)
    parser.add_argument("--issuer", default=os.environ.get("ONTOVINE_OIDC_ISSUER"))
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list")
    for name in ("link", "unlink"):
        command = commands.add_parser(name)
        command.add_argument("subject")
        if name == "link":
            command.add_argument("user")
    args = parser.parse_args(argv)
    try:
        store = ProjectStore(args.home)
        if args.action == "link":
            link(store, args.issuer, args.subject, args.user)
            print("已绑定统一身份，项目角色仍由知藤本机授权决定。")
        elif args.action == "unlink":
            unlink(store, args.issuer, args.subject)
            print("已解除绑定，该身份的旧会话已失效。")
        else:
            print(json.dumps(bindings(store, args.issuer), ensure_ascii=False, indent=2))
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
