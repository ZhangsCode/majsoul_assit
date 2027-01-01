"""Package only the project, check links, then verify every archive member."""

from collections import Counter
import hashlib
import json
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
    "安装JianYangAI.cmd",
    "安装Mortal.cmd",
    "配置云端.cmd",
    "查看调试记录.cmd",
    "界面预览.png",
    "LICENSE",
    "THIRD_PARTY.md",
    "CHANGELOG.md",
    "吃牌提示示例.png",
    "来牌识别示例.png",
    "立直提示示例.png",
    "碰杠提示示例.png",
    "三家牌河校正对比.png",
    "docs/architecture.png",
    "docs/board.png",
    "docs/grid.png",
    "docs/right-east.png",
    "docs/nine-terminals.png",
    "docs/action-rows.png",
    "docs/engine.png",
    "docs/mortal.png",
    "docs/debug.png",
    "docs/strip.png",
    "docs/readings.png",
    "docs/kan-comparison.png",
    "docs/sequence.png",
    "docs/settlement.png",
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


def validation_files():
    """Package only reviewed filenames and image bytes from the regression set."""
    folder = BASE / "validation"
    paths = [
        folder / name
        for name in (
            "README.md",
            "cases.json",
            "sha256.json",
            "data.py",
            "features.py",
            "replay.py",
            "readings.py",
            "jianyang.py",
            "sequences.py",
            "inspect_frame.py",
            "verify.py",
            "reference/LICENSE",
        )
    ]
    for name, checksum in json.loads((folder / "sha256.json").read_text("utf8")).items():
        if not re.fullmatch(r"(frames|details|reference|settlement)/[a-zA-Z0-9_.-]+\.png", name):
            raise ValueError(name)
        file = folder / name
        if file.is_symlink() or not file.resolve().is_relative_to(folder.resolve()):
            raise ValueError(name)
        if hashlib.sha256(file.read_bytes()).hexdigest() != checksum:
            raise ValueError(f"验证图片校验失败 {name}")
        paths.append(file)
    return paths


def files():
    paths = [BASE / s for s in DOCS] + validation_files()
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
            or file == ROOT / "desktop/incident.html"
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
    subprocess.run(
        [sys.executable, "-B", "-E", "validation/verify.py", "--full"], cwd=BASE, check=True
    )
    paths = files()
    out = BASE / "dist" / "majsoul_assit-windows.zip"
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
    version = (ROOT / "VERSION").read_text("ascii").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Invalid VERSION")
    versioned = out.with_name(f"majsoul_assit-v{version}-windows.zip")
    package = out.read_bytes()
    versioned.write_bytes(package)
    digest = hashlib.sha256(package).hexdigest()
    versioned.with_suffix(".zip.sha256").write_text(
        f"{digest}  {versioned.name}\n", encoding="ascii", newline="\n"
    )
    print(versioned.name, "SHA-256", digest)


if __name__ == "__main__":
    main()
