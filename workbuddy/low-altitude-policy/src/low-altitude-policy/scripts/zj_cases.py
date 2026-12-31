#!/usr/bin/env python3
"""政策复验清单与回填检查。仅处理本地 JSON，自测使用虚构材料。"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import re
from pathlib import Path, PureWindowsPath
import sys

CASES = Path(__file__).resolve().parents[1] / "references" / "cases-zj.json"
GATES = ("自动发现", "补抓核查", "关联重算", "反例拦截")
POINT_FIELDS = ("证据号或路径", "证据定位", "复验人")
TASK_FIELDS = ("反例记录", "验收报告", "复验人")
MISSING = {"", "-", "—", "/", "无", "待核", "待补", "未填", "待填", "待测", "未知",
           "未核实", "不适用", "null", "none", "n/a", "todo", "tbd", "...", "…"}


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"JSON 对象中存在重复键 {key!r}，请逐项检查。")
        obj[key] = value
    return obj


def local_path(value):
    win = PureWindowsPath(value)
    if (value.replace("\\", "/").startswith("//") or "://" in value
            or any(":" in part for part in win.parts if part != win.anchor)
            or win.is_reserved()):
        raise argparse.ArgumentTypeError("请指定本地文件路径，不接受网址、网络共享或设备名。")
    return Path(value)


def read_json(path):
    if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError(f"需要 16 MiB 以内的本地常规 JSON 文件，收到 {path}。")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} 的 JSON 格式错误，位于第 {exc.lineno} 行第 {exc.colno} 列。") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path} 顶层应为 JSON 对象。")
    return data


def distribution(tasks):
    levels = Counter(task["优先级"] for task in tasks.values())
    points = [p for task in tasks.values() for p in task["复验明细"]]
    counts = Counter(task["优先级"] for task in tasks.values() for _ in task["复验明细"])
    return levels, counts, points


def baseline(tasks):
    """按本次选定清单核对字段及唯一性，不内置地区、编号范围或历史分布。"""
    if not isinstance(tasks, dict) or not tasks:
        raise ValueError("清单的“任务”应为非空对象。")
    seen = set()
    for key, task in tasks.items():
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]*", key) or not isinstance(task, dict):
            raise ValueError("任务号应由大写字母、数字、短横线或下划线组成，首字符为字母或数字。")
        for field in ("优先级", "处理方式", "复验点位"):
            if not isinstance(task.get(field), str) or not task[field].strip():
                raise ValueError(f"{key} 缺少有效的{field}。")
        rows = task.get("复验明细")
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"{key} 缺少复验明细。")
        ids = []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("点位号"), str):
                raise ValueError(f"{key} 的点位格式无效。")
            pid = row["点位号"]
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", pid) or pid in seen:
                raise ValueError(f"{key} 含非法或重复点位号。")
            ids.append(pid)
            seen.add(pid)
            required, optional = row.get("适用结论"), row.get("可选结论", "")
            if not isinstance(required, str) or required.strip().lower() in MISSING:
                raise ValueError(f"{key}/{pid} 的适用结论无效。")
            if not isinstance(optional, str) or (optional and optional.strip().lower() in MISSING):
                raise ValueError(f"{key}/{pid} 的结论字典无效。")
            if required == "附件已核" and optional not in ("", required):
                raise ValueError(f"{key}/{pid} 的附件核验不能由其他结论替代。")
            if "文号角色" in row:
                roles = row["文号角色"]
                if not isinstance(roles, dict) or not roles or any(
                        not k.strip() or not isinstance(v, str) or v.strip().lower() in MISSING
                        for k, v in roles.items()):
                    raise ValueError(f"{key}/{pid} 的文号角色应为非空的角色与文号对照表。")
        if ids != task["复验点位"].split("、"):
            raise ValueError(f"{key} 的明细与冻结点位不一致。")
    return distribution(tasks)


def blank(task):
    rows = [{"点位号": p["点位号"], "实测结论": "待核", "复验结果": "待测",
             **dict.fromkeys(POINT_FIELDS, "")} for p in task["复验明细"]]
    for row, point in zip(rows, task["复验明细"]):
        if "文号角色" in point:
            row["文号角色"] = dict.fromkeys(point["文号角色"], "")
    audit = {**dict.fromkeys(GATES, "待测"), "资料处置": "待处理", **dict.fromkeys(TASK_FIELDS, "")}
    return {"复验明细": rows, "任务级审查": audit}


def check_fields(errors, prefix, obj, fields, expected):
    for field in fields:
        value = obj.get(field)
        if not isinstance(value, str) or value.strip().lower() in MISSING:
            errors.append(f"{prefix} 缺少有效的{field}。")
    for field, allowed in expected.items():
        value = obj.get(field)
        if value not in allowed:
            errors.append(f"{prefix} {field}应为“{'”或“'.join(allowed)}”，实际为 {value!r}。")


def validate(selected, payload):
    """只以指定的本地清单为准，不信任导出文件中可编辑的结论字典。"""
    errors = []
    data = payload.get("回填")
    if not isinstance(data, dict):
        errors.append("缺少以任务号为键的“回填”对象。")
        data = {}
    for extra in sorted(data.keys() - selected.keys()):
        errors.append(f"回填包含本次未指定的任务号 {extra!r}。")
    for key, task in selected.items():
        entry = data.get(key)
        if not isinstance(entry, dict):
            errors.append(f"{key} 缺少本任务回填对象。")
            entry = {}
        points = {row["点位号"]: row for row in task["复验明细"]}
        rows = entry.get("复验明细")
        if not isinstance(rows, list):
            errors.append(f"{key} 复验明细应为数组。")
            rows = []
        seen = set()
        for i, row in enumerate(rows, 1):
            if not isinstance(row, dict) or not isinstance(row.get("点位号"), str) or not row["点位号"].strip():
                errors.append(f"{key} 第 {i} 条明细缺少有效的点位号。")
                continue
            pid = row["点位号"]
            prefix = f"{key}/{pid}"
            if pid in seen:
                errors.append(f"{prefix} 点位重复，不能抵扣其他点位。")
            seen.add(pid)
            if pid not in points:
                errors.append(f"{prefix} 点位号与任务不匹配。")
                continue
            ref = points[pid]
            allowed = [x for x in (ref["适用结论"], ref.get("可选结论")) if x]
            if "文号角色" in ref and row.get("文号角色") != ref["文号角色"]:
                errors.append(f"{prefix} 文号角色与本轮指定的对照表不符，须逐件核实。")
            check_fields(errors, prefix, row, POINT_FIELDS, {"实测结论": allowed, "复验结果": ["通过"]})
        for missing in sorted(points.keys() - seen):
            errors.append(f"{key}/{missing} 缺少点位记录。")
        audit = entry.get("任务级审查")
        if not isinstance(audit, dict):
            errors.append(f"{key} 缺少任务级审查对象。")
            audit = {}
        check_fields(errors, f"{key} 任务级审查", audit, TASK_FIELDS,
                     {**dict.fromkeys(GATES, ["通过"]), "资料处置": ["已核实"]})
    return errors


def selftest():
    """只用虚构的文号和关系，既不读取历史任务，也不写入任何材料。"""
    from copy import deepcopy

    roles = {"本件号": "演示令丙", "引用号": "演示令甲", "废止对象号": "演示令乙"}
    tasks = {
        "DEMO-A": {
            "优先级": "P0", "处理方式": "辨别文号", "复验点位": "A1",
            "复验明细": [{"点位号": "A1", "适用结论": "关系已核", "文号角色": roles}],
        },
        "DEMO-B": {
            "优先级": "P1", "处理方式": "核对共用依据", "复验点位": "B1、B2",
            "复验明细": [
                {"点位号": "B1", "适用结论": "关系已核", "引用方": "虚构实施细则"},
                {"点位号": "B2", "适用结论": "关系已核", "引用方": "虚构申报指南"},
            ],
        },
        "DEMO-C": {
            "优先级": "P1", "处理方式": "复查转发附件", "复验点位": "C1",
            "复验明细": [{"点位号": "C1", "适用结论": "附件已核"}],
        },
    }
    baseline(tasks)
    entries = {k: blank(t) for k, t in tasks.items()}
    for key, entry in entries.items():
        for point in entry["复验明细"]:
            pid = point["点位号"]
            point.update(实测结论="附件已核" if key == "DEMO-C" else "关系已核",
                         复验结果="通过", 证据号或路径=f"样本-{pid}", 证据定位="虚构条款第1项",
                         复验人="虚构测试人")
        entry["任务级审查"].update(**dict.fromkeys(GATES, "通过"), 资料处置="已核实",
                                 反例记录="虚构记录", 验收报告="虚构报告", 复验人="虚构测试人")
    entries["DEMO-A"]["复验明细"][0]["文号角色"] = roles.copy()
    if validate(tasks, {"回填": entries}):
        raise ValueError("自检异常，完整模拟回填被误拦。")

    def expect(bad, *keywords):
        text = "\n".join(validate(tasks, {"回填": bad}))
        for keyword in keywords:
            if keyword not in text:
                raise ValueError(f"自检异常，未正确拦截 {keyword}。")

    bad = deepcopy(entries)
    bad["DEMO-A"]["复验明细"][0]["文号角色"].update(本件号="演示令甲", 引用号="演示令丙")
    expect(bad, "文号角色")
    bad = deepcopy(entries)
    bad["DEMO-A"]["复验明细"][0]["文号角色"]["废止对象号"] = "演示令甲"
    expect(bad, "文号角色")
    bad = deepcopy(entries)
    rows = bad["DEMO-B"]["复验明细"]
    rows[1] = rows[0].copy()
    expect(bad, "B1 点位重复", "B2 缺少")
    bad = deepcopy(entries)
    bad["DEMO-C"]["复验明细"][0]["实测结论"] = "关系已核"
    expect(bad, "C1 实测结论")
    bad = deepcopy(entries)
    bad["DEMO-C"]["复验明细"][0].update(证据定位="", 复验人="待核")
    bad["DEMO-C"]["任务级审查"].update(反例拦截="受阻", 反例记录="")
    expect(bad, "证据定位", "复验人", "反例拦截", "反例记录")
    print("离线自检通过。虚构样例覆盖文号角色、同一上游的多处引用、附件误判和缺项拦截。"
          "未读取历史清单，未核验真实政策。")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("ids", metavar="任务号", nargs="*", help="使用本地清单中的编号，省略则汇总")
    parser.add_argument("--cases", type=local_path, metavar="清单.json",
                        help="只读本地清单。默认查找技能目录下的 references/cases-zj.json")
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--out", type=local_path, metavar="新文件.json", help="导出明细与待填表，拒绝覆盖")
    options.add_argument("--review", type=local_path, metavar="回填.json", help="按指定任务检查回填")
    options.add_argument("--selftest", action="store_true", help="仅在内存中运行虚构自测")
    args = parser.parse_args()
    ids = [item.upper() for item in args.ids]
    if args.selftest:
        if ids or args.cases:
            parser.error("--selftest 只使用虚构样例，请单独执行。")
        selftest()
        return 0
    source = args.cases or CASES
    if not source.is_file():
        parser.error("未找到本地复验清单。公开版不含历史资料。请用 --cases 指定已有清单，"
                     "或在技能目录的 references 下放置 cases-zj.json。仅做虚构自检请使用 --selftest。")
    data = read_json(source)
    tasks = data.get("任务")
    levels, counts, points = baseline(tasks)
    purpose = data.get("用途") or "本地复验清单。历史线索需要本轮证据核实。"
    if not ids:
        if args.out or args.review:
            parser.error("--out 或 --review 需指定任务号。")
        print(f"共 {len(tasks)} 项任务，{len(points)} 个复验点。")
        for level in sorted(levels):
            print(f"{level}  {levels[level]} 项任务，{counts[level]} 个复验点")
        print("点位分组  " + "，".join(f"{k} 组 {n} 点" for k, n in sorted(Counter(p["点位号"][0] for p in points).items())))
        print("处理方式  " + "，".join(f"{k} {n} 项" for k, n in Counter(t["处理方式"] for t in tasks.values()).most_common()))
        return 0
    if len(set(ids)) != len(ids):
        parser.error("任务号重复，请每项只指定一次。")
    unknown = [k for k in ids if k not in tasks]
    if unknown:
        parser.error(f"未知任务号 {'、'.join(unknown)}，请核对本次指定的本地清单。")
    selected = {k: tasks[k] for k in ids}
    if args.review:
        errors = validate(selected, read_json(args.review))
        if errors:
            print(f"回填有 {len(errors)} 处问题。相关任务保留待复核状态。")
            for item in errors:
                print(f"- {item}")
            return 1
        print(f"{'、'.join(ids)} 回填结构齐备，待人工核验证据和反例。未自动验收、关闭任务或计入召回。")
        return 0
    result = {"用途": purpose, "任务": selected, "回填": {k: blank(t) for k, t in selected.items()}}
    body = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        if args.out.suffix.lower() != ".json":
            parser.error("导出文件名应以 .json 结尾。")
        with args.out.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(body)
        print(f"已导出 {'、'.join(ids)} 的明细与待填表至 {args.out}。")
    else:
        print(body, end="")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(main())
    except FileExistsError as exc:
        print(f"目标已存在，未覆盖 {exc.filename}。请另选文件名。", file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError) as exc:
        print(f"无法处理输入或输出。请检查文件和 JSON 结构。详细原因为 {exc}。", file=sys.stderr)
    sys.exit(2)
