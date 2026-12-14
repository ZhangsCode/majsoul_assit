"""Package only the project, check links, then verify every archive member."""

from collections import Counter
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT.parent
DOCS = (
    "README.md",
    "开发文档.md",
    "使用说明.md",
    "启动雀魂置顶提示.cmd",
    "界面预览.png",
    "LICENSE",
    "THIRD_PARTY.md",
    "CHANGELOG.md",
    "吃牌提示示例.png",
    "来牌识别示例.png",
    "立直提示示例.png",
    "碰杠提示示例.png",
    "三家牌河校正对比.png",
)
MODS = {
    "core",
    "recognition",
    "decision",
    "execution",
    "desktop",
    "presentation",
    "tests",
    "tools",
    "examples",
}
RUNTIME = {"overlay.py", "requirements.txt", "verify.py", "engines.json", "VERSION"}


def files():
    paths = [BASE / s for s in DOCS]
    for file in ROOT.rglob("*"):
        parts = file.relative_to(ROOT).parts
        if (
            not file.is_file()
            or "__pycache__" in parts
            or any(part.startswith(".") for part in parts)
        ):
            continue
        if parts[0] not in MODS | RUNTIME:
            continue
        if not (
            file.suffix
            in {".py", ".md", ".js", ".npz", ".png", ".svg", ".json", ".cs", ".ps1", ".txt"}
            or file.name.startswith("LICENSE")
            or file == ROOT / "VERSION"
            or file.relative_to(ROOT).as_posix() == "recognition/ocr/LocalOcr.exe"
        ):
            raise ValueError(f"请核对打包清单中的文件 {file}")
        if file.suffix == ".png" and file.parent != ROOT / "recognition" / "templates":
            raise ValueError(f"识别模板以外的图片不应打包 {file}")
        paths.append(file)
    for file in paths:
        if not file.is_file() or file.is_symlink() or not file.resolve().is_relative_to(BASE):
            raise ValueError(file)
        if file.suffix == ".md":
            for link in re.findall(r"\]\(([^)]+)\)", file.read_text("utf-8")):
                if link.startswith(("https://", "#")):
                    continue
                local = (file.parent / link.split("#")[0]).resolve()
                if not any(p == local or p.is_relative_to(local) for p in paths):
                    raise ValueError(f"{file} 引用缺失 {link}")
    return sorted(paths)


def main():
    subprocess.run([sys.executable, "-B", "-E", "verify.py"], cwd=ROOT, check=True)
    paths = files()
    out = BASE / "dist" / "听风日麻-Windows.zip"
    out.parent.mkdir(exist_ok=True)
    tmp = out.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in paths:
            name = f.relative_to(BASE).as_posix()
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, f.read_bytes(), compresslevel=9)
    with zipfile.ZipFile(tmp) as z:
        names = [p.relative_to(BASE).as_posix() for p in paths]
        if z.testzip() or Counter(names) != Counter(z.namelist()):
            raise RuntimeError("压缩包校验失败")
        for p, name in zip(paths, names):
            if z.read(name) != p.read_bytes():
                raise RuntimeError(f"打包后内容变化 {p}")
    tmp.replace(out)
    print(len(paths), "files", out)
    print("SHA-256", hashlib.sha256(out.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
