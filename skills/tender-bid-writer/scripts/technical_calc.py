#!/usr/bin/env python3
"""同一标包、配置和工况内的技术复算。只读 UTF-8 JSON，Python 3.9+。"""
import argparse
from decimal import Decimal, DecimalException, ROUND_CEILING, ROUND_HALF_UP, localcontext
import json
import operator
from pathlib import Path
import sys

from quote_check import fields, label, literal, number, unique

# 单位区分大小写。角度在需要时通过度与弧度的比值换算。
UNITS = {
    "mass": {"kg": 1000, "g": 1, "mg": ".001"},
    "length": {"km": 1000, "m": 1, "cm": ".01", "mm": ".001"},
    "time": {"h": 3600, "min": 60, "s": 1, "ms": ".001"},
    "power": {"W": 1, "kW": 1000},
    "energy": {"Wh": 1, "kWh": 1000},
    "charge": {"Ah": 1, "mAh": ".001"},
    "rate": {"bps": 1, "kbps": 10**3, "Mbps": 10**6, "Gbps": 10**9},
    "storage": {"B": 1, "MB": 10**6, "GB": 10**9, "TB": 10**12,
                "MiB": 2**20, "GiB": 2**30, "TiB": 2**40},
    "angle": {"rad": 1, "mrad": ".001", "μrad": ".000001", "urad": ".000001"},
    "days": {"工作日": 1},
}
PI = Decimal("3.141592653589793238462643383279502884197169399375105820974944592")
OPS = {"<": operator.lt, "<=": operator.le, "=": operator.eq, ">=": operator.ge, ">": operator.gt}
ARGUMENTS = {"sum": "parts", "energy": "parts hours efficiency usable",
             "storage": "parts hours", "days": "work teams per_team parallel"}


def unit(text):
    label(text, "单位")
    if text in ("°", "deg"):
        return "angle", PI / 180
    for kind, scales in UNITS.items():
        if text in scales:
            return kind, Decimal(scales[text])
    raise ValueError(f"未知单位 {text!r}，核对量纲和大小写")


def one(check):
    common = "id source kind unit"
    fields(check, common, "parts hours efficiency usable work teams per_team parallel op limit comparable places", "复算项")
    key = label(check["id"], "复算项编号")
    kind = label(check["kind"], key)
    if kind not in ARGUMENTS:
        raise ValueError(f"{key} 未知计算方法")
    fields(check, common + " " + ARGUMENTS[kind], "op limit comparable places", key)
    target, scale = unit(check["unit"])
    if ((kind == "sum" and target == "days") or (kind != "sum" and target != kind)):
        raise ValueError(f"{key} 计算方法与目标量纲不匹配")
    missing = []

    def read(value, where, positive=True, integer=False):
        if value is None:
            missing.append(where)
            return None
        n = number(value, where)
        if (positive and n <= 0) or (integer and n != n.to_integral_value()):
            raise ValueError(f"{where} 须为正{'整数' if integer else '数'}")
        return n

    result = {"id": key, "来源": label(check["source"], key), "单位": check["unit"]}
    if kind == "days":
        work, teams, rate, parallel = [read(check[f], f, integer=f in ("teams", "parallel"))
                                       for f in ARGUMENTS[kind].split()]
        result["算法"] = "工作量 ÷ (有效并行组数 × 每组日完成量)，向上取整，仅为现场作业下界"
        if not missing:
            groups = min(teams, parallel)
            result["有效并行组数"] = int(groups)
            result["日完成量"] = f"{rate * groups:f}"
            value = (work / (rate * groups)).to_integral_value(rounding=ROUND_CEILING)
    else:
        parts = check["parts"]
        if not isinstance(parts, list) or not parts:
            raise ValueError(f"{key} parts 须为非空数组")
        expected = {"energy": "power", "storage": "rate"}.get(kind, target)
        total = Decimal(0)
        for i, part in enumerate(parts, 1):
            loc = f"{key} 部件{i}"
            if not isinstance(part, list) or len(part) not in (2, 3):
                raise ValueError(f"{loc} 应填 [数值,单位] 或 [数值,单位,份数]")
            dimension, factor = unit(part[1])
            if dimension != expected:
                raise ValueError(f"{loc} 的量纲与 {expected} 不符")
            n = read(part[0], loc, positive=False)
            qty = read(part[2] if len(part) == 3 else 1, loc + " 份数", integer=True)
            if n is not None and qty is not None:
                total += n * qty * factor
        result["算法"] = "同量纲逐项折算后按份数求和"
        if kind != "sum":
            hours = read(check["hours"], "hours")
            if kind == "storage":
                result["算法"] = "总比特率 × 小时数 × 3600 ÷ 8，未含冗余或额外开销"
                if not missing:
                    total *= hours * 3600 / 8
            else:
                result["算法"] = "总有功功率 × 小时数 ÷ 转换效率 ÷ 可用容量比例"
                eff, usable = [read(check[k], k) for k in ("efficiency", "usable")]
                if any(x is not None and x > 1 for x in (eff, usable)):
                    raise ValueError(f"{key} 效率和可用容量比例均应在 (0,1] 内")
                if not missing:
                    total = total * hours / (eff * usable)
        if not missing:
            value = total / scale
    places = check.get("places", 6)
    if type(places) is not int or not 0 <= places <= 12:
        raise ValueError(f"{key} places 须为 0 至 12 的整数")
    if not missing:
        result["计算值"] = f"{value:f}"
        result["展示值"] = f"{value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP):f}"
    state = "仅测算"
    if "op" in check or "limit" in check or "comparable" in check:
        op = label(check.get("op"), key + " op").replace("≤", "<=").replace("≥", ">=")
        if op not in OPS or "limit" not in check:
            raise ValueError(f"{key} 比较须同时给出有效 op 和 limit")
        limit = read(check["limit"], "limit", positive=False)
        comparable = check.get("comparable")
        if comparable is not None and type(comparable) is not bool:
            raise ValueError(f"{key} comparable 只能是布尔值或 null")
        result.update({"比较": op, "要求值": None if limit is None else f"{limit:f}"})
        if comparable is not True:
            missing.append("配置、工况或统计口径不可比或未核")
        if not missing:
            result["差额（计算值减要求值）"] = f"{value-limit:f}"
            state = "数值满足" if OPS[op](value, limit) else "数值不符"
    if missing:
        result["待核项"] = missing
        state = "待核"
    result["状态"] = state
    return result


def check_all(data):
    fields(data, "checks", "", "技术复算")
    if not isinstance(data["checks"], list) or not data["checks"]:
        raise ValueError("checks 须为非空数组")
    rows = [one(item) for item in data["checks"]]
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("复算项编号重复")
    return {"复算": rows, "边界": "按展示舍入前的值比较。测算不能替代实测、签章证明或授权承诺。"}, any(
        r["状态"] in ("数值不符", "待核") for r in rows)


def run(description, checker):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("file", help="UTF-8 JSON 路径，- 表示标准输入")
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()
        data = json.loads(raw.decode("utf-8-sig"), parse_float=literal, object_pairs_hook=unique,
                          parse_constant=literal)
        with localcontext() as context:
            context.prec = 128
            result, warn = checker(data)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(warn)
    except (ValueError, OSError, DecimalException, RecursionError) as exc:
        print(f"输入错误，{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(run(__doc__, check_all))
