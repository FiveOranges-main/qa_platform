# -*- coding: utf-8 -*-
"""本地用户管理命令：忘记密码时在本机恢复。"""
from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import user_store  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="QA Platform 本地用户管理")
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="列出本地用户")
    sub.add_parser("init-admin", help="从 QA_ADMIN_USER/QA_ADMIN_PASSWORD 创建管理员")

    add = sub.add_parser("add", help="创建用户")
    add.add_argument("username")
    add.add_argument("--role", default="tester", choices=list(user_store.ROLES))

    reset = sub.add_parser("reset", help="重置用户密码")
    reset.add_argument("username")

    role = sub.add_parser("role", help="调整用户角色")
    role.add_argument("username")
    role.add_argument("role", choices=list(user_store.ROLES))

    delete = sub.add_parser("delete", help="删除用户")
    delete.add_argument("username")

    args = ap.parse_args()
    try:
        if args.command == "list":
            users = user_store.list_users()
            if not users:
                print("暂无本地用户（当前为本机匿名管理模式）")
            for item in users:
                print("%-24s %s  %s" % (item["username"], item["role"], item["created_at"]))
        elif args.command == "init-admin":
            created = user_store.bootstrap_from_env()
            print("已创建管理员: %s" % created["username"] if created else "无需创建或缺少 QA_ADMIN_USER/QA_ADMIN_PASSWORD")
        elif args.command == "add":
            password = getpass.getpass("新密码（至少 8 位）: ")
            result = user_store.create_user(args.username, password, args.role)
            print("已创建: %s (%s)" % (result["username"], result["role"]))
        elif args.command == "reset":
            password = getpass.getpass("新密码（至少 8 位）: ")
            user_store.set_password(args.username, password)
            print("已重置密码: %s" % args.username)
        elif args.command == "role":
            result = user_store.set_role(args.username, args.role)
            print("已调整角色: %s -> %s" % (result["username"], result["role"]))
        elif args.command == "delete":
            user_store.delete_user(args.username)
            print("已删除用户: %s" % args.username)
    except Exception as e:
        print("操作失败: %s" % e, file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
