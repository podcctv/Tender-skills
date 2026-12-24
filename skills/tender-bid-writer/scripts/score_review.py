#!/usr/bin/env python3
"""按本包、本轮评分条款演算客观分、分档及偏差项数。只读 JSON。"""
from decimal import Decimal
import sys

from quote_check import fields, label, number
from technical_calc import run


def flag(value, where):
    if type(value) is not bool:
        raise ValueError(f"{where} 须为布尔值")
    return value


def items(value, where):
    if not isinstance(value, list):
        raise ValueError(f"{where} 须为数组")
    return value


def deviation(block):
    fields(block, "source by max entries complete", "", "偏差")
    source = label(block["source"], "偏差依据")
    by, cap = block["by"], block["max"]
    if by not in ("row", "item", "pending"):
        raise ValueError("偏差计数口径应为 row、item 或 pending")
    if cap is not None and (type(cap) is not int or cap < 0):
        raise ValueError("偏差项数上限应为非负整数或 null")
    counts, seen, forbidden, pending = set(), {}, [], []
    for entry in items(block["entries"], "偏差记录"):
        fields(entry, "row item allowed", "", "偏差记录")
        row = label(entry["row"], "偏差行")
        key = (row, label(entry["item"], "偏差子项"))
        allowed = entry["allowed"]
        if allowed is not None:
            flag(allowed, "allowed")
        if key in seen and seen[key] != allowed:
            raise ValueError(f"{key} 允许偏差的判定冲突")
        if key not in seen:
            if allowed is False:
                forbidden.append(key)
            elif allowed is None:
                pending.append(key)
        seen[key] = allowed
        counts.add(row)
    per_row, per_item = len(counts), len(seen)
    n = {"row": per_row, "item": per_item, "pending": None}[by]
    reasons = []
    if forbidden:
        reasons.append("存在超出允许范围的偏差")
    if cap is not None and n is not None and n > cap:
        reasons.append("已录偏差超出项数上限")
    complete = flag(block["complete"], "偏差 complete")
    if pending or not complete:
        reasons.append("允许范围或核查完整性待核")
    if n is None:
        reasons.append("计数口径待核，分别按行和子项试算")
    if cap is None:
        reasons.append("未录入项数上限，不作上限判断")
    return {"依据": source, "按行": per_row, "按子项": per_item, "计入项数": n,
            "上限": cap, "超出范围": forbidden, "范围待核": pending, "提示": reasons}


def apply_events(item, key, maximum):
    rates = item["rates"]
    if not isinstance(rates, dict) or not rates:
        raise ValueError(f"{key} rates 须为非空的分值表")
    rates = {label(k, key): number(v, key) for k, v in rates.items()}
    events, repeated = {}, []
    for event in items(item["events"], key + " events"):
        fields(event, "key rule ref", "", key)
        unit, rule, ref = [label(event[k], key + " " + k) for k in ("key", "rule", "ref")]
        if rule not in rates:
            raise ValueError(f"{key} 未定义分值规则 {rule}")
        if unit in events:
            if events[unit]["规则"] != rule:
                raise ValueError(f"{key} 同一计分单元 {unit} 有不同规则，请核互斥及兼计")
            repeated.append({"计分单元": unit, "位置": ref})
        else:
            events[unit] = {"规则": rule, "位置": ref, "分值": f"{rates[rule]:f}"}
    raw = sum((rates[e["规则"]] for e in events.values()), Decimal(0))
    applied = min(raw, maximum)
    earned = applied if item["kind"] == "award" else maximum - applied
    complete = flag(item["complete"], key + " complete")
    return {"计入事件": events, "重复未计": repeated, "原始变动": f"{raw:f}",
            "封顶后变动": f"{applied:f}", "已录事件试算": f"{earned:f}",
            "状态": "按已标明查完的记录试算" if complete else "未查完，不计入小计"}, earned if complete else None


def review(data):
    fields(data, "gates items", "deviations total", "评分表")
    gates = data["gates"]
    fields(gates, "qualification substance", "", "准入")
    if any(v not in ("pass", "pending", "fail") for v in gates.values()):
        raise ValueError("准入状态应为 pass、pending 或 fail")
    result = {"准入": gates}
    blocked = "fail" in gates.values()
    conditional = "pending" in gates.values()
    if "deviations" in data:
        result["偏差"] = deviation(data["deviations"])
        conditional |= bool(result["偏差"]["提示"])
    result["口径"] = ("准入未通过，不汇总，单项仅供排查" if blocked else
                      "准入或偏差待核，以下为条件试算" if conditional else "按已录入的准入状态试算")
    risk = conditional or blocked
    ids, rows, unresolved = set(), [], []
    full = subtotal = capacity = Decimal(0)
    count = 0
    common = "id source kind max"
    for item in items(data["items"], "评分项"):
        fields(item, common, "rates events complete low high reason value", "评分项")
        key = label(item["id"], "评分项号")
        if key in ids:
            raise ValueError(f"评分项号重复，{key}")
        ids.add(key)
        kind, source = item["kind"], label(item["source"], key + " 依据")
        maximum = number(item["max"], key + " 满分")
        full += maximum
        row = {"id": key, "类型": kind, "依据": source, "满分": f"{maximum:f}"}
        if kind in ("award", "deduct"):
            fields(item, common + " rates events complete", "", key)
            details, earned = apply_events(item, key, maximum)
            row.update(details)
            if earned is None:
                unresolved.append(key)
            else:
                count += 1
                capacity += maximum
                subtotal += earned
                row["未获分"] = f"{maximum-earned:f}"
                risk |= earned < maximum
        elif kind == "subjective":
            fields(item, common + " low high reason", "", key)
            low, high = [number(item[k], key + k) for k in ("low", "high")]
            if not low <= high <= maximum:
                raise ValueError(f"{key} 主观区间有误")
            row.update({"估计区间": [f"{low:f}", f"{high:f}"], "理由": label(item["reason"], key)})
        elif kind in ("price", "unknown"):
            fields(item, common + " reason", "value" if kind == "price" else "", key)
            row["理由"] = label(item["reason"], key)
            if kind == "price" and item.get("value") is not None:
                price = number(item["value"], key + " 价格分")
                if price > maximum:
                    raise ValueError(f"{key} 价格分超过满分")
                row["价格分（另计）"] = f"{price:f}"
            else:
                unresolved.append(key)
                row["状态"] = "待核，未按零分处理"
        else:
            raise ValueError(f"{key} 未知评分类型")
        rows.append(row)
    if not rows:
        raise ValueError("至少需要一项评分")
    if "total" in data and full != number(data["total"], "评分表总分"):
        raise ValueError("录入各项满分之和与原表总分不符，核对缺项和权重")
    result.update({"明细": rows, "本次满分合计": f"{full:f}", "待核项": unresolved,
                   "边界": "仅汇总已查完的客观项。主观区间与价格另列，不计算排名或中标概率。"})
    if count and not blocked:
        result["已核客观项小计"] = {"项数": count, "得分": f"{subtotal:f}", "满分": f"{capacity:f}"}
    return result, risk or bool(unresolved)


if __name__ == "__main__":
    sys.exit(run(__doc__, review))
