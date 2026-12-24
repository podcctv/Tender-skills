#!/usr/bin/env python3
"""只读核查逐项台账与拟交目录。按册、包、条件和具体位置比对，不代判证明效力。"""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import re
import sys
import unicodedata

from bid_quality_check import extract

META = {"kind": "证明类型", "version": "版本", "model": "型号", "config": "配置"}
UNITS = {"年": ("月", 12), "个月": ("月", 1), "天": ("日", 1),
         "kg": ("g", 1000), "千克": ("g", 1000), "克": ("g", 1),
         "m": ("mm", 1000), "cm": ("mm", 10), "毫米": ("mm", 1),
         "米": ("mm", 1000), "厘米": ("mm", 10), "万元": ("元", 10000)}


def fields(data, must, optional=()):
    if not isinstance(data, dict) or not set(must) <= data.keys() <= set(must).union(optional):
        raise ValueError("字段缺失或拼写错误，请核对 " + ", ".join(sorted(must)))
    for key, value in data.items():
        if key in ("page", "paragraph", "start", "end"):
            if type(value) is not int or value < 1:
                raise ValueError("页号和段号须为正整数")
        elif key in ("files", "facts", "evidence", "slots", "values", "parts"):
            if not isinstance(value, list) or not value:
                raise ValueError(key + " 须为非空数组，未检查的范围请省略该字段")
            if key == "slots" and any(not isinstance(s, str) or not s.strip() for s in value):
                raise ValueError("slots 只能填写非空的分册或槽位名称")
        elif not isinstance(value, str) or not value.strip():
            raise ValueError(key + " 须为非空字符串，数值也用字符串保留原精度")


def entries(records):
    used = set()
    for row in records:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not re.fullmatch(
                r"[A-Za-z0-9._-]{1,60}", row["id"]) or row["id"] in used:
            raise ValueError("每个数组的 id 须为唯一、简短的字母数字代号")
        used.add(row["id"])
        yield row


def ordinary_value(obs):
    """无单位时按原字符串处理，保留型号前导零及大小写。"""
    value = obs["value"].strip()
    unit = obs.get("unit", "").strip()
    if unit and re.fullmatch(r"-?\d{1,16}(?:\.\d{1,8})?", value):
        norm, multiplier = UNITS.get(unit, (unit, 1))
        return (norm, Decimal(value) * multiplier)
    return (unit, value)


def line_text(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


INDEX_ONLY = re.compile(
    r"(?:详见|参见|见|详载于|请见|请参阅|参阅)?[《(【]?(?:附件|附录|附表)[:、]?"
    r"[0-9一二三四五六七八九十百零〇A-Za-z.-]*[》)】]?"
    r"(?:[,:、(【]*第?[0-9一二三四五六七八九十百零〇]+(?:[-~至—][0-9一二三四五六七八九十百零〇]+)?页[)】]?)?[。.;,]?"
)


def read_source(path):
    if not path.is_file():
        return {}, "缺件"
    if path.stat().st_size == 0:
        return {}, "空文件"
    if path.suffix.lower() not in (".txt", ".md", ".docx", ".pdf"):
        return {}, "文件类型需人工核查"
    rows = {}
    try:
        for loc, raw, aux in extract(path, lambda *args: None):
            if aux:
                continue
            pos = re.fullmatch(r"(?:PDF 物理页|word/document.xml 第|行)([0-9]+)段?", loc)
            if pos:
                rows[int(pos[1])] = line_text(raw)
    except Exception:
        return {}, "文件读取失败，核原件"
    return rows, "" if rows else "无可读正文，核解析依赖、加密、修订或图像"


def run(data, root):
    fields(data, ["files"], ["evidence", "facts"])
    if not data.get("facts") and not data.get("evidence"):
        raise ValueError("至少提供一类核对项")
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("root 须为拟交目录")
    files = {}
    paths = set()
    for f in entries(data["files"]):
        fields(f, ["id", "path", "package", "slot"], [*META, "replaced_by", "parts"])
        end = 0
        for part in f.get("parts", []):
            fields(part, ["start", "end"], [*META, "replaced_by"])
            if part["start"] <= end or part["end"] < part["start"]:
                raise ValueError("同文件的 parts 须按起止位置升序登记，范围不可重叠")
            end = part["end"]
        name = Path(f["path"])
        if name.is_absolute() or ".." in name.parts or not name.parts:
            raise ValueError("使用拟交目录内的相对文件路径")
        path = root / name
        if any(p.is_symlink() for p in (path, *[root / p for p in name.parents])):
            raise ValueError("拟交文件路径不能经过符号链接")
        path.resolve().relative_to(root)
        if path in paths:
            raise ValueError("同一文件只能登记一次，请复用 file 代号")
        paths.add(path)
        files[f["id"]] = (f, path)

    cache, checks, scopes = {}, [], set()

    def check_location(obs, req, needles, issues, used_slots):
        ref = obs["file"]
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,60}", ref):
            raise ValueError("file 须为文件代号")
        if ("page" in obs) == ("paragraph" in obs):
            raise ValueError("每个定位须且只须有 page 或 paragraph")
        page = "page" in obs
        n = obs["page"] if page else obs["paragraph"]
        where = ref + (" 物理页" if page else " 段或行") + str(n)
        if ref not in files:
            issues.append(where + " 引用未登记，核缺件或编号")
            return where
        f, path = files[ref]
        if "parts" in f:
            part = next((p for p in f["parts"] if p["start"] <= n <= p["end"]), None)
            if part:
                f = {**f, **part}
            elif "stage" in req:
                issues.append(where + " 不在登记的证明范围内")
        if "replaced_by" in f:
            issues.append(where + " 旧版已被替代，回查新件及受影响的全部引用")
        if req["package"] != f["package"]:
            issues.append(where + " 标包不符")
        elif "slots" in req and f["slot"] not in req["slots"]:
            issues.append(where + " 错册或当前阶段不可见")
        else:
            used_slots.add(f["slot"])
        for key, label in META.items():
            if key in req and req[key] != f.get(key):
                if key == "config" and "values" in req and key not in f:
                    continue  # 综合册的实际配置按每笔摘录分组
                issues.append(where + " " + label + ("不符" if key in f else "未核"))
        if path not in cache:
            cache[path] = read_source(path)
        rows, error = cache[path]
        if error:
            issues.append(where + " " + error)
        elif page != (path.suffix.lower() == ".pdf"):
            issues.append(where + " 定位口径错误，用实排 PDF 核页码")
        elif n not in rows:
            issues.append(where + (" 页码越界或未提取" if page else " 段号或行号不存在或含修订"))
        elif not rows[n]:
            issues.append(where + " 无可读文字，需目检原页")
        else:
            for label, raw in needles:
                phrase = line_text(raw)
                left = r"(?<![a-zA-Z0-9.])" if re.match(r"[a-zA-Z0-9]", phrase) else ""
                right = r"(?![a-zA-Z0-9]|[.-][a-zA-Z0-9])" if re.search(r"[a-zA-Z0-9]$", phrase) else ""
                if not re.search(left + re.escape(phrase) + right, rows[n]):
                    issues.append(where + " " + label + "未在指定位置定位，核原图与版本")
        return where

    for row in entries(data.get("facts", [])):
        fields(row, ["id", "package", "item", "config", "field", "values"], ["basis", "slots"])
        scope = tuple(row.get(k, "") for k in ("package", "item", "config", "field", "basis"))
        if scope in scopes:
            raise ValueError("相同包、项、配置、字段和条件的值请合在同一条 facts 记录")
        scopes.add(scope)
        issues, positions, slots, distinct = [], [], set(), set()
        for obs in row["values"]:
            fields(obs, ["file", "value"], ["unit", "page", "paragraph"])
            needle = obs["value"] + obs.get("unit", "")
            positions.append(check_location(obs, row, [("摘录值", needle)], issues, slots))
            distinct.add(ordinary_value(obs))
        if len(distinct) > 1:
            issues.append("同包同项数值或单位冲突，复核各处原文及条件")
        if len(set(positions)) < 2:
            issues.append("缺少独立对照位置")
        if set(row.get("slots", [])) - slots:
            issues.append("指定对照分册不全")
        checks.append({"类别": "一致性", "id": row["id"], "位置": positions, "复核": issues})

    for row in entries(data.get("evidence", [])):
        fields(row, ["id", "package", "stage", "slots", "file", "quote"],
               [*META, "page", "paragraph"])
        issues = []
        needles = [("关键文字", row["quote"])]
        if "model" in row:
            needles.append(("型号", row["model"]))
        pos = check_location(row, row, needles, issues, set())
        if INDEX_ONLY.fullmatch(line_text(row["quote"])):
            issues.append(pos + " 摘录仅为附件索引，不能证明实质内容，须定位实际证明页及关键结果")
        checks.append({"类别": "证据", "id": row["id"], "阶段": row["stage"],
                       "位置": [pos], "复核": issues})
    unused = []
    for ref, (_, path) in files.items():
        if path in cache:
            continue
        problem = "缺件" if not path.is_file() else "空文件" if not path.stat().st_size else ""
        unused.append({"file": ref, "状态": problem or "已登记但未引用，存在且非空，内容未核"})
        if problem:
            checks.append({"类别": "未引用文件", "id": ref, "位置": [ref],
                           "复核": [ref + " 未引用且" + problem]})
    return {"检查": checks, "未引用文件": unused, "需复核条目数": sum(bool(c["复核"]) for c in checks),
            "限制": "仅按所录范围比对摘录、位置和登记信息。命中不代表证明有效。核原件、适用主体、签章、图像和最终平台可见性。"}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("ledger", type=Path)
    cli.add_argument("--root", type=Path, required=True, help="本次审核的实际拟交目录")
    args = cli.parse_args()
    try:
        result = run(json.loads(args.ledger.read_text(encoding="utf-8-sig")), args.root)
    except (OSError, ValueError, RuntimeError) as e:
        cli.error(str(e) if type(e) is ValueError else "台账或目录读取失败")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result["需复核条目数"]))


if __name__ == "__main__":
    raise SystemExit(main())
