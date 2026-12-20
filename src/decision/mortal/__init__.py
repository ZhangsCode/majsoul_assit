"""Pinned third-party assets. This module never imports torch or a native extension."""

from hashlib import sha256
from pathlib import Path
import platform
import sys

REPOSITORY = "shinkuan/Akagi-MjaiBot-Mortal"
COMMIT = "9b3936b3f32cab4c4f74330d1891fc4b069bee11"
HOME = Path(__file__).resolve().parents[3] / "local" / "mortal" / COMMIT
FILES = {
    "model.py": "af2d66ba023a3c096ec98ea0605cc2c34952c2438f12bf99fdf98acd29f38087",
    "_libriichi_loader.py": "0d05c00dc4ad12a0c7ae5b6e233fbf1007694d37017090af878c8d4d5e646f21",
    "online_status.py": "2505d322a296f29e32aecc4e2e06d3e21100a31ca303fddebafd18f1f63028a2",
    "mortal.pth": "e94dc90bc3aaf412b0270d670660d7fe55c9d33b14419f97caf42fe77c01456f",
    "libriichi/libriichi-3.12-x86_64-pc-windows-msvc.pyd": "db86fc6ebfeef3acda6b1819887ba705e50e9b63dc0f0c883f761affeab8d0bc",
    "LICENSE": "8486a10c4393cee1c25392769ddd3b2d6c242d6ec7928e1414efff7dfb2f07ef",
    "README.md": "f32c994af679f52b50454fc320e1a0a2cec2f02be353ee57671b6b9060a9bb9f",
}
LIMIT = 6 * 1024 * 1024


def supported():
    return (
        sys.platform == "win32"
        and platform.machine().lower() in ("amd64", "x86_64")
        and sys.maxsize > 2**32
        and sys.version_info[:2] == (3, 12)
        and sys.implementation.name == "cpython"
    )


def checked(name, data):
    if len(data) > LIMIT or sha256(data).hexdigest() != FILES[name]:
        raise ValueError("Mortal 文件校验失败 " + name)
    return data


def verify(home=HOME):
    # The upstream loader has a legacy online config. Do not accept it here.
    if (home / "ot_settings.json").exists():
        raise ValueError("本地引擎目录不可含有在线配置")
    for name in FILES:
        path = home / name
        if path.is_symlink() or not path.resolve().is_relative_to(home.resolve()):
            raise ValueError("Mortal 文件路径异常")
        with path.open("rb") as stream:
            checked(name, stream.read(LIMIT + 1))


def installed(home=HOME):
    return supported() and all((home / name).is_file() for name in FILES)
