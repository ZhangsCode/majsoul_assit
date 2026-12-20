"""Configure only the optional, user-selected Akagi v3 service."""

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from decision.mortal.cloud import Account, FILE, HOST, models


def main():
    parser = argparse.ArgumentParser(description="在本机配置第三方 Akagi 云端推理")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--clear", action="store_true", help="移除本机密钥")
    group.add_argument("--models", action="store_true", help="用已存密钥查询四麻模型")
    group.add_argument("--status", action="store_true", help="仅检查本地配置")
    opt = parser.parse_args()
    try:
        if opt.clear:
            FILE.unlink(missing_ok=True)
            print("本机配置已移除。请同时切回本地引擎以停止现有进程。")
            return 0
        if opt.status or opt.models:
            account = Account.read()
            print("已配置", HOST, "指定模型", account.model or "服务端默认")
            if opt.models:
                print("可用四麻模型", ", ".join(models(account)) or "未列出")
            return 0
        if not sys.stdin.isatty():
            sys.exit("请在交互式终端输入密钥。")
        print(f"第三方服务 {HOST}，仅将密钥加密保存在本机。不会自动联网。")
        print("已有配置时，输入新密钥会替换本地配置；直接回车退出。")
        key = getpass.getpass("API Key（隐藏输入） ").strip()
        if not key:
            return 0
        model = input("四麻模型 ID（回车使用服务端默认） ").strip()
        Account(key, model).save()
        print("配置已保存。请从面板选择 Akagi 云端并确认发送范围。")
        return 0
    except (KeyboardInterrupt, EOFError):
        return 1
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception:
        print("操作失败，请检查 Windows 账户及本地权限。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
