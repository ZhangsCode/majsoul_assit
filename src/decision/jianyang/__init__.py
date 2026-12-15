"""JianYangAI adapter. Assets are installed separately under local/, never in the package."""

import json
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
MANIFEST = json.loads((PACKAGE / "manifest.json").read_text("ascii"))
COMMIT = MANIFEST["commit"]
HOME = PACKAGE.parents[2] / "local" / "jianyang" / COMMIT
FAMILIES = {
    "N300x150": (49, (212, 300, 150, 35)),
    "N300x200": (50, (212, 300, 200, 35)),
    "N350x250": (49, (212, 350, 250, 35)),
    "R300x200x100": (40, (225, 300, 200, 100, 34)),
    "R350x200x100": (40, (225, 350, 200, 100, 34)),
}


def width(layers):
    return sum((a + 1) * b for a, b in zip(layers, layers[1:]))


def installed(home=HOME):
    try:
        return (
            (home / "installed.txt").read_text("ascii").strip() == COMMIT
            and all((home / k).is_file() for k in MANIFEST["sha256"] if k.endswith(".py"))
            and all(
                (home / (key + ".bin")).stat().st_size == count * width(layers) * 8
                for key, (count, layers) in FAMILIES.items()
            )
        )
    except (OSError, UnicodeError):
        return False
