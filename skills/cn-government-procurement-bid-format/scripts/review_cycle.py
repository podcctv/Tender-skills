"""Prepare a stage-specific brief and check review records against current files."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

from release_check import array, clean_name, digest, fields, local, nonblank, normalized, require


def ident(value):
    value = normalized(nonblank(value)).casefold()
    require(value, "人员代号不能为空")
    return value


def unique(values):
    values = [nonblank(value) for value in array(values, True)]
    require(len(set(values)) == len(values), "清单重复")
    return set(values)


def fingerprint(value):
    blob = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def unique_object(pairs):
    obj = {}
    for k, value in pairs:
        require(k not in obj, "JSON 字段重复 " + k)
        obj[k] = value
    return obj


def placeholder(v):
    phrase = normalized(v).strip("[]【】。.,，!！?？:：-—_…").casefold()
    phrase = re.sub(r"^(?:暂时|暂|仍|尚|目前|有待(?=核))", lambda m: "待" if m[0] == "有待" else "", phrase)
    return phrase in {
        "", "待核", "待复验", "待填写", "未核", "未审", "未核实", "未确认", "待核实",
        "待补充", "待补", "待确认", "待定", "todo", "tbd", "n/a", "待查", "待提供"}


def check_rounds(events, task, files, authors):
    reasons, findings = [], {}
    for i, event in enumerate(events, 1):
        before = len(reasons)
        label = f"第{i}次 "
        kind, version, fix = event["result"], event["snapshot"], event.get("fix")
        issue = event.get("issue")
        if event["file"] not in files:
            reasons.append(label + "定位文件缺失或本阶段不可见")
        # A signed-off review must never be confused with a writer logging a pending edit.
        edit_only = kind == "pending" and fix and ident(event["by"]) == ident(fix["by"])
        if ident(event["by"]) in authors and not edit_only:
            reasons.append(label + "复核人与编制或整改人员重合，需另行独立复核")
        if any(placeholder(event[k]) for k in ("at", "reason", "by", "impact") if k in event):
            reasons.append(label + "存在未核位置、人员、意见或影响")
        if fix and any(placeholder(v) for v in fix.values()):
            reasons.append(label + "整改人员、依据或动作未核")
        if kind == "revise":
            require(not fix, "新问题与整改记录须分开登记")
            code = issue or f"#{i}"
            require(code not in findings, "问题编号重复，新问题请另编号")
            findings[code] = {"original": version, "fixed": None, "verified": None,
                              "invalid": len(reasons) != before}
            continue

        if not findings and not issue and not fix:
            continue
        # A lone legacy finding can be matched by position. Never guess between issues.
        if not issue and len(findings) == 1:
            issue = next(iter(findings))
        if issue not in findings:
            reasons.append(label + "未对应唯一的前次问题，须按问题号分别整改与复验")
            continue
        record = findings[issue]
        record["invalid"] |= len(reasons) != before
        if fix:
            record["fixed"] = version
            record["verified"] = None
        record["pending"] = kind == "pending"
        if kind == "pass" and version != record["original"]:
            # A previously verified correction may be independently rechecked after repagination.
            if record["fixed"] == version or record["verified"]:
                record["verified"] = version
    if not events:
        reasons.append("未评")
    elif events[-1]["result"] != "pass":
        reasons.append("仍待判定或整改")
    if events and events[-1]["snapshot"] != task["snapshot"]:
        reasons.append("当前可见材料或审查依据已变，旧复核无效")
    outstanding = [code for code, row in findings.items()
                   if row["invalid"] or row.get("pending") or not row["verified"]
                   or row["verified"] != task["snapshot"]]
    if outstanding:
        reasons.append("整改未闭合，须在现版分别复验 " + "、".join(outstanding))
    return dict(task, rounds=len(events), outstanding=outstanding, issues=reasons)


def run(data, root, brief=False):
    fields(data, "project package baseline stage authors slots files tasks", "reviews")
    require(root.is_dir(), "拟交目录不存在")
    scope = {k: nonblank(data[k]) for k in ("project", "package", "baseline", "stage")}
    authors = {ident(v) for v in unique(data["authors"])}
    slots = unique(data["slots"])
    files, declared, issues = {}, set(), []
    for f in array(data["files"], True):
        fields(f, "file slot")
        name, slot = clean_name(f["file"]), nonblank(f["slot"])
        require(name not in declared, "文件重复登记")
        declared.add(name)
        if slot not in slots:
            continue  # Do not open other volumes or include their names in the brief.
        p = local(root, name)
        if not p.is_file() or not p.stat().st_size:
            issues.append("可见文件缺件或为空 " + name)
        else:
            files[name] = {"file": name, "slot": slot, "sha256": digest(p)}
    for missing in sorted(slots - {f["slot"] for f in files.values()}):
        issues.append("缺少本阶段所列册别 " + missing)
    visible = [files[k] for k in sorted(files)]
    tasks = {}
    for task in array(data["tasks"], True):
        fields(task, "id source")
        key = nonblank(task["id"])
        require(key not in tasks, "判据编号重复")
        source = nonblank(task["source"])
        snap = fingerprint([scope, key, source, sorted(slots), visible]) if not issues else None
        tasks[key] = {"id": key, "source": source, "snapshot": snap}

    if brief:
        # Construct an allowlist packet. Never serialize the input or review history here.
        return dict(scope, files=visible, tasks=list(tasks.values()), issues=issues)

    history = {k: [] for k in tasks}
    for event in array(data.get("reviews", [])):
        fields(event, "id by snapshot result file at reason", "impact fix issue")
        if "issue" in event:
            nonblank(event["issue"])
        for k in ("id", "by", "snapshot", "result", "file", "at", "reason"):
            nonblank(event[k])
        key = event["id"]
        require(key in tasks, "评审记录未对应当前判据，核查变更和归档")
        require(event["result"] in ("pass", "revise", "pending"), "无效评审结果")
        require(re.fullmatch("[a-f0-9]{64}", event["snapshot"]), "评审指纹格式错误")
        if event["result"] == "revise":
            nonblank(event.get("impact"))
        if "fix" in event:
            fields(event["fix"], "by basis action")
            for value in event["fix"].values():
                nonblank(value)
            authors.add(ident(event["fix"]["by"]))
        history[key].append(event)

    checked = []
    for key, task in tasks.items():
        row = check_rounds(history[key], task, files, authors)
        issues.extend(key + " " + r for r in row["issues"])
        checked.append(row)
    return dict(scope, files=visible, tasks=checked, issues=issues,
                limits="仅核所列文件、任务与登记记录。人员独立性、原文、证明位置和平台权限均须实际复查。")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("ledger", type=Path)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--brief", action="store_true", help="仅生成本阶段可见任务，不代表已评审")
    args = cli.parse_args()
    try:
        data = json.loads(args.ledger.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_object)
        result = run(data, args.root.resolve(), args.brief)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(bool(result["issues"]))
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"审查输入错误 {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
