#!/usr/bin/env python3
"""只读核对两个 DOCX 的指定原表，不打印正文。序号从 1 起。"""
import argparse
import json
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def positive(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("序号与表头行数从 1 开始")
    return n


def read(path, number):
    with ZipFile(path) as f:
        doc = ET.fromstring(f.read("word/document.xml"))
    tabs = doc.find(W + "body").findall(W + "tbl")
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
            cells.append((int(span.get(W + "val")) if span is not None else 1,
                          vm.get(W + "val", "continue") if vm is not None else "",
                          "".join(txt.split())))
        rows.append(cells)
    return widths, rows


def check(left, right, header=1, grow=False):
    a, b = left
    c, d = right
    if min(len(b), len(d)) < header:
        raise ValueError("表头超出表格范围")
    changes, blanks = [], []
    if not a or not c:
        changes.append("缺少网格定义，列宽待核")
    if len(a) != len(c):
        changes.append("网格列数不同")
    elif a != c:
        changes.append("网格列宽不同")
    if len(b) > len(d) or (len(b) < len(d) and not grow):
        changes.append("表格行数变化")
    for i, row in enumerate(d):
        ref = b[i] if i < len(b) else b[-1]
        if [x[:2] for x in ref] != [x[:2] for x in row]:
            changes.append(f"第{i+1}行列数或合并关系变化")
        for j, (base, actual) in enumerate(zip(ref, row)):
            if i < header and base[2] != actual[2]:
                changes.append(f"第{i+1}行第{j+1}格表头变化")
            elif header <= i < len(b) and base[2] and base[2] not in actual[2]:
                changes.append(f"第{i+1}行第{j+1}格预置内容变化")
        if i >= header and any(x[2] for x in row):
            blanks.extend([i+1, j+1] for j, x in enumerate(row) if not x[2] and x[1] != "continue")
    return {"原表行列": [len(b), len(a)], "成稿行列": [len(d), len(c)],
            "结构或文字差异": changes, "有内容行中的空格": blanks,
            "限制": "顶层表，坐标按物理单元格。忽略文本空白。增行与末行结构比较。空格可能为选填、签章或图片。另核单位、脚注、签署、渲染和实际响应。"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("template", type=Path)
    p.add_argument("answer", type=Path)
    p.add_argument("--source", type=positive, default=1)
    p.add_argument("--target", type=positive, default=1)
    p.add_argument("--header", type=positive, default=1)
    p.add_argument("--allow-appended-rows", action="store_true")
    a = p.parse_args()
    result = check(read(a.template, a.source), read(a.answer, a.target), a.header, a.allow_appended_rows)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["结构或文字差异"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
