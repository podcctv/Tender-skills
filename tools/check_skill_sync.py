"""Compare a clean checkout with two local installations. Read-only, offline."""
import argparse
import hashlib
import json
import re
from pathlib import Path

NAMES = ("cn-government-procurement-bid-format", "tender-bid-writer")


def installed(root):
    result = {name: [] for name in NAMES}
    for entry in sorted(root.glob("*/SKILL.md")):
        if entry.is_symlink() or entry.parent.is_symlink() or not entry.is_file():
            continue
        front = entry.read_text(encoding="utf-8-sig").split("---", 2)
        if len(front) != 3 or front[0].strip():
            continue
        match = re.search(r"""^name:[ \t]*['"]?([a-z0-9-]+)['"]?[ \t]*$""", front[1], re.M)
        if match and match[1] in result:
            result[match[1]].append(entry.parent)
    return result


def inventory(root):
    files = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if "__pycache__" in rel.parts or p.suffix == ".pyc":
            continue
        if p.is_symlink():
            raise ValueError("请在实际目录中对照，文件树中含链接 " + str(rel))
        if p.is_file():
            files[rel.as_posix()] = hashlib.sha256(p.read_bytes()).digest()
    return files


def compare(source, root):
    result = {}
    found = installed(root)
    for name, dirs in found.items():
        reference = source / name
        if not (reference / "SKILL.md").is_file():
            raise ValueError("仓库缺少 " + name)
        if len(dirs) != 1:
            result[name] = {"安装目录匹配数": len(dirs), "一致": False}
            continue
        a, b = inventory(reference), inventory(dirs[0])
        result[name] = {"仓库文件数": len(a), "一致": a == b,
                        "仅在仓库": sorted(a.keys() - b.keys()),
                        "仅在安装端": sorted(b.keys() - a.keys()),
                        "内容不同": sorted(k for k in a.keys() & b.keys() if a[k] != b[k])}
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--installed-root", type=Path, required=True)
    args = cli.parse_args()
    try:
        if not args.installed_root.is_dir():
            raise ValueError("安装根目录不存在")
        data = compare(Path(__file__).resolve().parents[1] / "skills", args.installed_root)
    except (OSError, ValueError) as exc:
        cli.error(str(exc))
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return int(any(not v["一致"] for v in data.values()))


if __name__ == "__main__":
    raise SystemExit(main())
