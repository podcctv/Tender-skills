#!/usr/bin/env python3
"""只读核算一份实排文件的独立计页范围。页号为物理页序，含首尾。"""
import argparse
import json
import sys
from pathlib import Path


def unique_object(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("JSON 对象存在重复字段")
    return obj


def fields(obj, allowed, where):
    if not isinstance(obj, dict) or obj.keys() - allowed:
        raise ValueError(where + " 必须为对象且只能使用规定字段")


def number(value, key, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{key} 必须为不小于 {minimum} 的整数")
    return value


def count_ranges(ranges, pages, where):
    if not isinstance(ranges, list):
        raise ValueError(where + ".ranges 必须为区间数组")
    for pair in ranges:
        if (not isinstance(pair, list) or len(pair) != 2
                or any(type(n) is not int for n in pair)
                or not 1 <= pair[0] <= pair[1] <= pages):
            raise ValueError(where + ".ranges 每项须为 [起页,止页]，1 ≤ 起页 ≤ 止页 ≤ pages")
    total = last = 0
    for start, end in sorted(ranges):
        if end > last:
            total += end - max(start - 1, last)
            last = end
    return total


def calculate(data):
    fields(data, {"pages", "scopes"}, "根节点")
    pages = number(data.get("pages"), "pages", 1)
    scopes = data.get("scopes")
    if not isinstance(scopes, list) or not scopes:
        raise ValueError("scopes 必须为非空数组")
    results, seen = [], set()
    for index, scope in enumerate(scopes):
        where = f"scopes[{index}]"
        fields(scope, {"id", "rule", "ranges", "max", "reserve"}, where)
        name, rule = scope.get("id"), scope.get("rule")
        if not isinstance(name, str) or not name.strip() or name.strip() in seen:
            raise ValueError(where + ".id 须为非空且不重复的字符串")
        seen.add(name.strip())
        if rule not in ("limit", "target", "pending", "count", "off"):
            raise ValueError(where + ".rule 须为 limit、target、pending、count 或 off")
        if rule in ("limit", "target") or "max" in scope:
            number(scope.get("max"), where + ".max", 1)
        reserve = number(scope.get("reserve", 0), where + ".reserve")
        actual = count_ranges(scope.get("ranges", [] if rule == "off" else None), pages, where)
        item = {"id": name, "rule": rule}
        if rule != "off":
            item.update(actual=actual, reserve=reserve, planned=actual + reserve)
        if rule in ("limit", "target"):
            cap = scope["max"]
            item.update(max=cap, actual_margin=cap - actual, planned_margin=cap - actual - reserve)
        results.append(item)
    return {
        "pages": pages,
        "scopes": results,
        "说明": "actual 为本范围实排页并集。planned 另加尚未实排的预留页。余量为 max 减对应页数。"
                "仅 limit 比对项目上限，target 为编写目标，pending 只暂计，count 只统计，off 跳过。"
                "各范围独立，不能相加或调剂。未核实计页依据，不判断扣分或响应效力。"
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("budget", type=Path, help="UTF-8 JSON，只填范围代号和计页数据")
    args = parser.parse_args()
    try:
        data = json.loads(args.budget.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_object)
        result = calculate(data)
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
        print(json.dumps({"error": "无法读取预算或解析 JSON"}, ensure_ascii=False), file=sys.stderr)
        return 2
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(any(s["rule"] == "limit" and s["actual_margin"] < 0 for s in result["scopes"]))


if __name__ == "__main__":
    sys.exit(main())
