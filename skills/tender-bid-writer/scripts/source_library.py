#!/usr/bin/env python3
"""私有证明索引与历史方法复用。只读本地文件，输出仅供内部复核。"""
import argparse
import hashlib
import json
from datetime import date
from pathlib import Path
import re
import sys

CONTEXT = ("project", "package", "baseline")
COMMON = ("type", "kind", "subject")
SPEC = {"enterprise": (), "product": ("model", "config"), "history": ("scenario",)}
# 历史方法只返回固定动作，不回显旧正文、自由标签、文件名或参数。
ACTIONS = {"receive": "接收", "inspect": "核验", "isolate": "隔离", "record": "登记",
           "dispatch": "派单", "repair": "处置", "handover": "交接", "retest": "复测",
           "restore": "恢复", "accept": "验收", "reconcile": "对账", "archive": "归档"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(obj, required, optional=(), structured=()):
    require(isinstance(obj, dict) and set(required) <= obj.keys() <= set(required) | set(optional),
            "必填字段缺失或有未定义字段")
    for key in obj.keys() - set(structured):
        v = obj[key]
        require(isinstance(v, str) and v.strip() and v == v.strip(), key + " 应为非空字符串")


def parse_date(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value),
            "日期须为 YYYY-MM-DD")
    return date.fromisoformat(value)


def add_unique(result, key, item):
    require(key not in result, "键名或编号重复")
    result[key] = item


def unique_object(pairs):
    result = {}
    for key, item in pairs:
        add_unique(result, key, item)
    return result


def records(rows, source):
    require(isinstance(rows, list) and (source or rows), "请提供材料数组和非空需求数组")
    result = {}
    for r in rows:
        require(isinstance(r, dict) and isinstance(r.get("type"), str) and r["type"] in SPEC,
                "类型须为 enterprise、product 或 history")
        required = ("id", *COMMON, *SPEC[r["type"]])
        if source:
            required += ("path", "version", "valid_from", "valid_until", "grants")
            if r["type"] == "history":
                required += ("steps",)
            fields(r, required, ("sha256", "replaced_by"), ("valid_from", "valid_until", "grants", "steps"))
            if "sha256" in r:
                require(re.fullmatch(r"[a-fA-F0-9]{64}", r["sha256"]), "sha256 格式错误")
            if "steps" in r:
                require(isinstance(r["steps"], list) and r["steps"] and
                        all(isinstance(s, str) and s in ACTIONS for s in r["steps"]),
                        "历史材料只登记已脱敏的动作代号")
            require(isinstance(r["grants"], list), "grants 应为数组")
            grants = {}
            for grant in r["grants"]:
                fields(grant, (*CONTEXT, "purpose", "verified"), structured=("verified",))
                require(grant["verified"] is None or type(grant["verified"]) is bool, "核验标记错误")
                add_unique(grants, tuple(grant[k] for k in (*CONTEXT, "purpose")), grant)
        else:
            fields(r, (*required, "purpose"), ("version",))
        require(re.fullmatch(r"[A-Za-z0-9._-]{1,60}", r["id"]), "须使用简短的材料和需求代号")
        add_unique(result, r["id"], r)
    return result


def inspect_source(r, root, when, through):
    issues = []
    entry = {"id": r["id"], "type": r["type"], "version": r["version"], "issues": issues}
    if r["type"] == "history":
        require(re.fullmatch(r"[A-Za-z0-9._-]{1,40}", r["version"]), "历史版本须用匿名代号")
    name = r["path"]
    require(":" not in name and "\\" not in name and
            all(part not in ("", ".", "..") for part in name.split("/")), "仅用库内相对路径")
    path = root
    for part in name.split("/"):
        path /= part
        require(not path.is_symlink(), "不跟随符号链接")
    path.resolve().relative_to(root)
    if not path.is_file() or path.stat().st_size == 0:
        issues.append("文件缺失或为空")
    else:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1024 * 1024), b""):
                h.update(block)
        entry["sha256"] = h.hexdigest()
        if "sha256" not in r:
            issues.append("首次建档，须核对原件并登记指纹")
        elif entry["sha256"] != r["sha256"].lower():
            issues.append("文件已变更，重新核证及授权")
    if "replaced_by" in r:
        issues.append("已被替代")
    start, end = r["valid_from"], r["valid_until"]
    if start is None or end is None:
        issues.append("适用期限未核")
    else:
        start = parse_date(start)
        end = date.max if end == "open" else parse_date(end)
        require(start <= end, "有效期限倒置")
        if when < start:
            issues.append("尚未生效")
        if end < through:
            issues.append("已过期" if end < when else "未覆盖要求日期")
    return entry


def run(data, root):
    fields(data, (*CONTEXT, "as_of", "needs", "sources"), ("through",), ("needs", "sources"))
    require(root.is_dir() and not root.is_symlink(), "须指定实际私有库目录")
    root = root.resolve()
    when = parse_date(data["as_of"])
    through = parse_date(data.get("through", data["as_of"]))
    require(through >= when, "要求覆盖日期早于核查日")
    sources = records(data["sources"], True)
    needs = records(data["needs"], False)
    index = {k: inspect_source(s, root, when, through) for k, s in sources.items()}
    for k, s in sources.items():
        seen = set()
        while k in sources and "replaced_by" in sources[k]:
            require(k not in seen, "替代链存在循环")
            seen.add(k)
            k = sources[k]["replaced_by"]
    matches, issues = [], []
    for n, need in needs.items():
        found, reasons, skipped = [], [], 0
        for k, s in sources.items():
            if any(s[a] != need[a] for a in (*COMMON, *SPEC[need["type"]])):
                skipped += 1
                continue
            why = list(index[k]["issues"])
            if "version" in need and s["version"] != need["version"]:
                why.append("指定版本不符")
            if not any(g["verified"] is True and g["purpose"] == need["purpose"] and
                       all(g[a] == data[a] for a in CONTEXT) for g in s["grants"]):
                why.append("本项目、包、基线及用途的授权或人工核验不足")
            if why:
                reasons.append({"id": k, "issues": why})
            else:
                found.append(k)
        flags = []
        item = {"id": n, "candidates": found, "excluded": reasons,
                "不匹配条数": skipped, "issues": flags}
        if not found:
            flags.append("缺少候选，核主体、类别、场景或型号配置及排除原因")
        elif len(found) > 1:
            flags.append("候选不唯一，核版本冲突、替代关系和原件，不自动择新")
        elif need["type"] == "history":
            item["仅供方法参考"] = [ACTIONS[k] for k in sources[found[0]]["steps"]]
        if not flags and need["type"] != "history":
            # Re-check chapters if the approved scope changes even when a file is reused.
            item["scope"] = hashlib.sha256(json.dumps(need, sort_keys=True).encode()).hexdigest()
        if flags:
            issues.append(n)
        matches.append(item)
    return {**{k: data[k] for k in (*CONTEXT, "as_of")}, "through": through.isoformat(),
            "index": list(index.values()), "matches": matches, "issues": issues,
            "边界": "仅按登记条件筛选。回看原件、适用条款及提交证明页。历史动作不得充当实绩、产品能力或授权承诺。"}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("manifest", type=Path)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--catalog", type=Path, help="可选，独立保存的 sources 数组")
    args = cli.parse_args()
    try:
        def read(path):
            return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_object)
        data = read(args.manifest)
        if args.catalog:
            require(isinstance(data, dict) and "sources" not in data, "材料目录不得重复指定")
            data["sources"] = read(args.catalog)
        report = run(data, args.root)
    except (OSError, ValueError, RuntimeError) as e:
        cli.error(str(e) if type(e) is ValueError else "核对本地文件、目录和 JSON 格式")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(bool(report["issues"]))


if __name__ == "__main__":
    sys.exit(main())
