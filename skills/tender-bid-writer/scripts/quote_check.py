#!/usr/bin/env python3
"""单包单轮普通报价算术复核，只读 JSON。Python 3.9+，仅使用标准库。"""
import argparse
from collections import Counter
from decimal import Decimal, DecimalException, ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, localcontext
import json
from pathlib import Path
import re
import sys

MODES = {"half_up": ROUND_HALF_UP, "half_even": ROUND_HALF_EVEN, "down": ROUND_DOWN}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 字段重复，{key!r}")
        result[key] = value
    return result


def fields(obj, required, optional, where):
    if not isinstance(obj, dict):
        raise ValueError(f"{where}应为对象")
    missing = set(required.split()) - obj.keys()
    unknown = obj.keys() - set((required + " " + optional).split())
    if missing or unknown:
        raise ValueError(f"{where}缺少字段 {sorted(missing)}，未知字段 {sorted(unknown)}")


def label(value, where):
    if (not isinstance(value, str) or not value.strip()
            or value.strip() != value or not value.isprintable()):
        raise ValueError(f"{where}须为非空文字，不能含首尾空格或控制字符")
    return value


def literal(token):
    if "e" in token.lower():
        raise ValueError("请用普通十进制表示数值")
    return Decimal(token)


def number(value, where):
    if isinstance(value, Decimal):
        value = format(value, "f")
    if not re.fullmatch(r"[0-9]{1,24}(?:\.[0-9]{1,12})?", str(value)):
        raise ValueError(f"{where}须为非负十进制数（整数部分至多24位，小数至多12位）")
    return Decimal(value)


def check(data):
    fields(data, "package round basis places rounding round_at required items total",
           "cap other_totals", "报价")
    for key in ("package", "round", "basis"):
        label(data[key], key)
    places = data["places"]
    if type(places) is not int or not 0 <= places <= 12:
        raise ValueError("places 须为 0 至 12 的整数")
    mode, at = data["rounding"], data["round_at"]
    if mode not in tuple(MODES) or at not in ("line", "total"):
        raise ValueError("rounding 选 half_up、half_even 或 down，round_at 选 line 或 total")
    quantum = Decimal(1).scaleb(-places)

    def rounded(x):
        return x.quantize(quantum, rounding=MODES[mode])

    def compare(where, actual, expected, limit=False):
        if actual > expected or (not limit and actual < expected):
            reason = "超限" if limit else "不一致"
            print(f"【{reason}】{where} {actual:f}，{'上限' if limit else '对照值'} "
                  f"{expected:f}，差额 {actual - expected:+f}")
            issues.append(where)

    required, items = data["required"], data["items"]
    if not isinstance(required, list) or not required or not isinstance(items, list):
        raise ValueError("required 须为非空项号数组，items 须为明细数组")
    required = [label(key, "应报项号") for key in required]
    if len(set(required)) != len(required):
        raise ValueError("应报项号重复，请先核对应报清单")
    total = number(data["total"], "明细表总价")
    sources = data.get("other_totals", {})
    if not isinstance(sources, dict) or ("other_totals" in data and not sources):
        raise ValueError("other_totals 须为非空的来源及对应总价对象")
    sources = {label(k, "来源"): number(v, k) for k, v in sources.items()}
    cap = number(data["cap"], "包限价") if "cap" in data else None
    print(f"{data['package']} / {data['round']} / {data['basis']} / "
          f"{'逐行' if at == 'line' else '汇总'}舍入 {places} 位，{mode}")
    issues, errors, counts = [], [], Counter()
    raw_sum = rounded_sum = subtotal_sum = Decimal(0)
    unit_caps = subtotal_caps = 0
    for index, row in enumerate(items, 1):
        where = f"明细第{index}行"
        try:
            if isinstance(row, dict):
                where += " 项号 " + label(row.get("id"), where + "项号")
                counts[row["id"]] += 1
            fields(row, "id qty unit subtotal", "unit_cap subtotal_cap", where)
            values = {k: number(v, f"{where} {k}") for k, v in row.items() if k != "id"}
            qty, unit, sub = values["qty"], values["unit"], values["subtotal"]
            if qty <= 0:
                raise ValueError(f"{where} 数量须大于零")
        except ValueError as e:
            errors.append(str(e))
            continue
        raw = qty * unit
        calc = rounded(raw)
        raw_sum += raw
        rounded_sum += calc
        subtotal_sum += sub
        compare(where + " 填报小计", sub, calc)
        if "unit_cap" in values:
            unit_caps += 1
            compare(where + " 单价", unit, values["unit_cap"], True)
        if "subtotal_cap" in values:
            subtotal_caps += 1
            compare(where + " 填报小计", sub, values["subtotal_cap"], True)
            if sub != calc:
                compare(where + " 复算小计", calc, values["subtotal_cap"], True)
    for kind, keys in [("漏项", sorted(set(required) - counts.keys())),
                       ("清单外项", sorted(counts.keys() - set(required))),
                       ("重复项", [f"{k}×{n}" for k, n in counts.items() if n > 1])]:
        if keys:
            print(f"【{kind}】" + "、".join(keys))
            issues.append(kind)
    print(f"已录入 {len(items)} 行，应报 {len(required)} 项。已检查单价限额 {unit_caps} 行、"
          f"小计限额 {subtotal_caps} 行、包限价 {'有' if cap is not None else '未录入'}，外部总价 {len(sources)} 处。")
    for key, value in sources.items():
        compare(key + " 与明细表总价", value, total)
    totals = [("明细表总价", total), *sources.items()]
    if errors or not items:
        print("明细不完整，跳过复算汇总。")
    else:
        calc = rounded_sum if at == "line" else rounded(raw_sum)
        print(f"按录入行复算合计 {calc:f}，填报小计之和 {subtotal_sum:f}，明细表总价 {total:f}。")
        if at == "line" and subtotal_sum != calc:
            compare("明细表总价与填报小计之和", total, subtotal_sum)
        if at == "total" and rounded_sum != calc:
            print(f"【舍入说明】逐行舍入后之和 {rounded_sum:f}，与汇总舍入差 {rounded_sum - calc:+f}。")
        for key, value in totals:
            compare(key + " 与复算合计", value, calc)
        if all(value != calc for _, value in totals):
            totals.append(("复算合计", calc))
    if cap is not None:
        for key, value in totals:
            compare(key, value, cap, True)
    for error in errors:
        print("【输入错误】" + error)
    print("存在待核对项。" if errors or issues else "已录入范围未发现算术或清单差异。")
    return 2 if errors else int(bool(issues))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", help="UTF-8 JSON 文件，- 代表标准输入")
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()
        data = json.loads(raw.decode("utf-8-sig"), parse_float=literal, object_pairs_hook=unique)
        with localcontext() as ctx:
            ctx.prec = 100
            return check(data)
    except json.JSONDecodeError as error:
        print(f"【输入错误】JSON 格式错误，第{error.lineno}行第{error.colno}列。", file=sys.stderr)
    except (OSError, ValueError, DecimalException, RecursionError) as error:
        print(f"【输入错误】{error}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
