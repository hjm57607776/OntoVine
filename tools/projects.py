"""Local administration. Do not expose these commands as HTTP actions."""
import argparse
import getpass
import json
import sqlite3
import warnings
from pathlib import Path

from team_memory.projects import DEFAULT_HOME, ProjectStore, ROLES


def main(argv=None):
    parser = argparse.ArgumentParser(description="知藤本机项目与账号管理")
    parser.add_argument("--home", type=Path, default=DEFAULT_HOME)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("create", "add-user", "reset-password", "grant", "revoke", "audit"):
        cmd = actions.add_parser(name)
        if name not in ("add-user", "reset-password"):
            cmd.add_argument("project")
        if name not in ("create", "audit"):
            cmd.add_argument("user")
        if name == "grant":
            cmd.add_argument("role", choices=ROLES)
        if name == "audit":
            cmd.add_argument("--limit", type=int, default=100)
    options = parser.parse_args(argv)
    try:
        store = ProjectStore(options.home)
        if options.action == "create":
            print(store.create(options.project))
        elif options.action in ("add-user", "reset-password"):
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("新口令（至少 12 个字符）")
                if password != getpass.getpass("再次输入口令"):
                    raise ValueError("两次口令不一致。")
            store.add_user(options.user, password, reset=options.action == "reset-password")
            print("账号已更新", options.user)
        elif options.action == "grant":
            store.grant(options.project, options.user, options.role)
            print("已授权", options.project, options.user, options.role)
        elif options.action == "revoke":
            store.revoke(options.project, options.user)
            print("已撤销", options.project, options.user)
        else:
            print(json.dumps(store.audit(options.project, options.limit), ensure_ascii=False, indent=2))
    except (EOFError, getpass.GetPassWarning):
        parser.error("需要可隐藏口令输入的交互终端。")
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
