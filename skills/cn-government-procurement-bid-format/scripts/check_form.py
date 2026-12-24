#!/usr/bin/env python3
"""只读比对两个 DOCX 的指定顶层表，默认不输出正文。"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def positive(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("序号与表头行数从 1 开始")
    return n


def read(path, number):
    with ZipFile(path) as f:
        if f.getinfo("word/document.xml").file_size > 96 * 1024**2:
            raise ValueError("主文档过大，请分表复核")
        doc = ET.fromstring(f.read("word/document.xml"))
    body = doc.find(W + "body")
    tabs = [] if body is None else body.findall(W + "tbl")
    if not 1 <= number <= len(tabs):
        raise ValueError("未找到指定顶层表，当前表数 " + str(len(tabs)))
    tab = tabs[number - 1]
    widths = [c.get(W + "w") for c in tab.findall(W + "tblGrid/" + W + "gridCol")]
    rows = []
    for row in tab.findall(W + "tr"):
        cells = []
        for cell in row.findall(W + "tc"):
            span = cell.find(W + "tcPr/" + W + "gridSpan")
            vm = cell.find(W + "tcPr/" + W + "vMerge")
            txt = "".join(t.text or "" for t in cell.iter(W + "t"))
            cells.append((int(span.get(W + "val", "1")) if span is not None else 1,
                          vm.get(W + "val", "continue") if vm is not None else "", txt))
        rows.append(cells)
    return widths, rows


def validate(rules, rows, header):
    if not isinstance(rules, dict) or set(rules) - {"fields", "required", "fixed_blank", "optional"}:
        raise ValueError("原表规则字段错误")
    allowed = {f"{i}:{j}": x[2] for i, row in enumerate(rows, 1) if i > header
               for j, x in enumerate(row, 1) if x[1] != "continue"}
    fields = rules.get("fields", {})
    if not isinstance(fields, dict):
        raise ValueError("fields 应为原表坐标到占位串的映射")
    for key, mark in fields.items():
        text = allowed.get(key, "")
        if (not text.strip() or not isinstance(mark, str)
                or (mark and (mark not in text or text.find(mark) != text.rfind(mark)))):
            raise ValueError("填写区必须是非表头原格中的唯一占位串，末尾追加用空字符串")
    used = set()
    for name in ("required", "optional", "fixed_blank"):
        items = rules.get(name, [])
        if (not isinstance(items, list) or any(not isinstance(i, str) or i not in allowed for i in items)
                or set(items) & used or len(set(items)) != len(items)):
            raise ValueError(name + " 包含无效、重复或冲突坐标")
        if any(allowed[i].strip() and (name == "fixed_blank" or i not in fields) for i in items):
            raise ValueError(name + " 只适用于相应的空格或显式填写区")
        used.update(items)


def compare_cell(raw, actual, mark, serial):
    """返回（差异类别，填写区是否留空）。不把固定原文的子串命中视为一致。"""
    if mark is not None:
        before, _, after = raw.partition(mark) if mark else (raw, "", "")
        if (len(actual) < len(before) + len(after) or not actual.startswith(before)
                or not actual.endswith(after)):
            return "填写区外固定文字变化", False
        part = actual[len(before):len(actual)-len(after)].strip()
        return None, not part or part == mark.strip() or bool(re.fullmatch(r"[_＿]+", part))
    if serial:
        return (None if actual.strip().isdigit() else "增行序号待核"), not actual.strip()
    if not raw.strip():
        return None, not actual.strip()
    return (None if raw == actual else "预置内容变化"), False


def check(left, right, header=1, grow=False, rules=None, context=False):
    a, b = left
    c, d = right
    if min(len(b), len(d)) < header:
        raise ValueError("表头超出表格范围")
    rules = {} if rules is None else rules
    validate(rules, b, header)
    changes, blanks, details, reviews, empty_rows = [], [], [], [], []
    if not a or not c:
        changes.append("缺少网格定义，列宽待核")
    if len(a) != len(c):
        changes.append("网格列数不同")
    elif a != c:
        changes.append("网格列宽不同")
    if len(b) > len(d) or (len(b) < len(d) and (not grow or len(b) == header)):
        changes.append("表格行数变化")
    for label, table in (("原表", b), ("成稿", d)):
        for i, row in enumerate(table[:header], 1):
            cells = defaultdict(list)
            for j, (_, merge, raw) in enumerate(row, 1):
                if raw.strip() and merge != "continue":
                    cells["".join(raw.split())].append(j)
            for cols in cells.values():
                if len(cols) > 1:
                    reviews.append(f"{label}第{i}行{cols}列表头文字重复，回看原页及上级表头")
    for i, row in enumerate(d, 1):
        idx = min(i, len(b))
        ref = b[idx-1]
        if [x[:2] for x in ref] != [x[:2] for x in row]:
            changes.append(f"第{i}行列数或合并关系变化")
        has_content = any(x[2].strip() for x in row)
        if i > header and not has_content:
            empty_rows.append(i)
        for j, (base, actual) in enumerate(zip(ref, row), 1):
            key = f"{idx}:{j}"
            serial = (i > len(b) and j == 1 and base[2].strip().isdigit()
                      and any(r and "".join(r[0][2].split()) == "序号" for r in b[:header]))
            if i <= header:
                problem, empty = ("表头变化" if base[2] != actual[2] else None), False
            else:
                problem, empty = compare_cell(base[2], actual[2], rules.get("fields", {}).get(key), serial)
                if key in rules.get("fixed_blank", []) and not empty:
                    problem = "原表留空区有文字"
                if empty and key in rules.get("required", []):
                    problem = "必填文字未填或待核"
                if (empty and has_content and actual[1] != "continue"
                        and key not in rules.get("fixed_blank", []) and key not in rules.get("optional", [])):
                    blanks.append([i, j])
            if problem:
                changes.append(f"第{i}行第{j}格{problem}")
                at = next((k for k, (u, v) in enumerate(zip(base[2], actual[2])) if u != v),
                          min(len(base[2]), len(actual[2])))
                rec = {"行": i, "格": j, "原因": problem}
                if context:
                    rec.update({"原表片段": base[2][max(0, at-12):at+20],
                                "成稿片段": actual[2][max(0, at-12):at+20]})
                details.append(rec)
    return {"原表行列": [len(b), len(a)], "成稿行列": [len(d), len(c)],
            "结构或文字差异": changes, "差异定位": details, "需回看原页": reviews,
            "有内容行中的空格": blanks, "无文字行": empty_rows,
            "限制": "物理格序号。固定文字含空格逐字比对，增行参照末行。无文字可能是签章或图片。另核图像、修订、脚注、字段、签署、渲染和实际响应。"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("template", type=Path)
    p.add_argument("answer", type=Path)
    p.add_argument("--source", type=positive, default=1)
    p.add_argument("--target", type=positive, default=1)
    p.add_argument("--header", type=positive, default=1)
    p.add_argument("--allow-appended-rows", action="store_true")
    p.add_argument("--rules", type=Path, help="内部原表规则 JSON")
    p.add_argument("--show-context", action="store_true", help="仅在本地显示变更的短片段，注意脱敏")
    a = p.parse_args()
    try:
        rules = json.loads(a.rules.read_text(encoding="utf-8-sig")) if a.rules else {}
        if not isinstance(rules, dict):
            raise ValueError("原表规则必须是 JSON 对象")
        result = check(read(a.template, a.source), read(a.answer, a.target), a.header,
                       a.allow_appended_rows, rules, a.show_context)
    except (OSError, KeyError, ET.ParseError, BadZipFile, RuntimeError, ValueError) as exc:
        p.error(str(exc) if type(exc) is ValueError else "无法读取文件，请核对原表、格式及规则")
    result.update({"原表序号": a.source, "成稿表序号": a.target})
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["结构或文字差异"] or result["需回看原页"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
