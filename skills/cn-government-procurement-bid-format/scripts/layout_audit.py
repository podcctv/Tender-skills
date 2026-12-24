#!/usr/bin/env python3
"""按本包指定的 JSON 规则预检 DOCX。未指定规则时只统计和定位。"""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import re
import sys
from xml.etree import ElementTree as ET
from zipfile import ZipFile, BadZipFile

from docx_style_probe import W, NA, attr, inspect_doc, profile

LANG = ("中文", "西文", "高位西文")
SWITCHES = ("粗体", "倾斜", "下划线")
CHAR = (*LANG, "字号", "颜色", *SWITCHES)
PARA = ("行距", "段前", "段后", "对齐")
FLAGS = {"no_header", "no_footer", "no_page_number", "no_images", "no_signature", "no_comments"}
SIZES = {"width": "纸宽", "height": "纸高", "left": "left", "right": "right",
         "top": "top", "bottom": "bottom"}


def require(test, field):
    if not test:
        raise ValueError("请核对规则 · " + field)


def valid_string(x):
    return isinstance(x, str) and bool(x.strip())


def validate(r, doc):
    allowed = FLAGS | {"styles", "roles", "page_mm", "repeat", "restarts", "image_exceptions",
                       "anonymous_terms"}
    require(isinstance(r, dict) and not set(r)-allowed, "字段")
    for k in sorted(FLAGS & r.keys()):
        require(type(r[k]) is bool, k)
    for k in ("styles", "roles", "page_mm", "repeat"):
        require(isinstance(r.get(k, {}), dict), k)
    for k in ("restarts", "image_exceptions", "anonymous_terms"):
        items = r.get(k, [])
        require(isinstance(items, list), k)
        for item in items:
            require(valid_string(item) if k == "anonymous_terms" else
                    type(item) is int and 1 <= item <= doc["总段数"], k)
    require(not r.get("image_exceptions") or r.get("no_images"), "image_exceptions")
    for i, role in r.get("roles", {}).items():
        require(re.fullmatch("[1-9][0-9]*", i) and int(i) <= doc["总段数"] and valid_string(role), "roles")
    for role, fields in r.get("styles", {}).items():
        require(valid_string(role) and isinstance(fields, dict) and fields, "styles")
        for k, v in fields.items():
            require(k in CHAR + PARA and (type(v) is bool if k in SWITCHES else valid_string(v)), "styles")
    for k, n in r.get("page_mm", {}).items():
        require(k in SIZES and type(n) in (int, float) and math.isfinite(n) and n >= 0, "page_mm")
    for i, n in r.get("repeat", {}).items():
        require(re.fullmatch("[1-9][0-9]*", i) and int(i) <= len(doc["表格"]) and
                type(n) is int and 0 <= n <= doc["表格"][int(i)-1]["行数"], "repeat")


def role_of(p):
    if "文本框" in p["位置"]:
        return "文本框"
    if p["位置"].startswith("表"):
        return "表格"
    labels = [(item[k] or "").lower().replace(" ", "") for item in p["段落样式继承"]
              if isinstance(item, dict) for k in ("ID", "名称")]
    if any(name.startswith(("toc", "目录")) for name in labels):
        return "目录"
    if any(name.startswith(("caption", "题注")) for name in labels):
        return "题注"
    if (p["分页与编号"].get("outlineLvl", "9") != "9" or
            any(name.startswith(("heading", "标题")) for name in labels)):
        return "标题"
    return "正文"


def same_value(expected, actual):
    if isinstance(expected, str) and isinstance(actual, str):
        # 属性明确时允许书写空白差异。主题颜色仍须单独复核。
        if "（主题 " in actual and "最终色未核" not in actual and "（主题 " not in expected:
            actual = actual.split("（主题 ")[0]
        return "".join(expected.split()).casefold() == "".join(actual.split()).casefold()
    return actual == expected


def check_style(p, role, fields, flag):
    for k, expected in fields.items():
        if k in PARA:
            values = {p[k]}
        else:
            values = {g[k] for g in p["文字格式"] if g.get(k+"字符数", g["字符数"])}
        for actual in sorted(values, key=str):
            if NA in str(actual) or not same_value(expected, actual):
                flag(f"节{p['节号']} 段{p['段号']} {role}", k, expected, actual)


def page_checks(doc, rules, flag):
    if rules.get("page_mm") and doc["节"] == NA:
        flag("文档", "分节设置", "按本包核纸张及版心", NA)
    for sec in doc["节"] if isinstance(doc["节"], list) else []:
        for k, expected in rules.get("page_mm", {}).items():
            v = sec.get(SIZES[k], sec["页边距"].get(k, NA))
            if v == NA or abs(float(v[:-2])-expected) > .1:
                flag(f"节{sec['节号']}", k, f"{expected}mm", v)
    for number, n in rules.get("repeat", {}).items():
        actual = doc["表格"][int(number)-1]["重复标题行"]
        expected = list(range(1, n+1))
        if expected != actual:
            flag("表"+number, "连续重复表头行", expected, actual)


def scan_parts(path, doc, rules, flag):
    """仅在本地匹配。命中报告词序号和部件，不回显身份词及文件名。"""
    terms = ["".join(term.split()).casefold() for term in rules.get("anonymous_terms", [])]
    images, breaks = [], []
    starts = set(rules.get("restarts", []))
    allowed = set(rules.get("image_exceptions", []))

    def scan_words(loc, content):
        if terms:
            compact = "".join(content.split()).casefold()
            for index, term in enumerate(terms, 1):
                if term in compact:
                    flag(loc, "身份词"+str(index), "不出现", "命中，需核查上下文")

    def one(loc, node, number=None):
        txt = "".join(t.text or "" for t in node.iter(W+"t"))
        if number in starts:
            controls = doc["取样段落"][number-1]["分页与编号"]
            prefix = re.match(r"^\s*(?:第\s*)?[（(]?\s*(?:0*1|一)(?:[)）.、．章节\s]|$)", txt)
            if controls.get("numPr") or not prefix:
                flag(loc, "评分点标题起号", "从首项起编", "自动序号待渲染" if controls.get("numPr") else "未见首项编号")
        if rules.get("no_page_number"):
            fields = "".join(t.text or "" for t in node.iter(W+"instrText"))
            fields += " " + " ".join(attr(f, "instr", "") for f in node.iter(W+"fldSimple"))
            if re.search(r"\b(PAGE|NUMPAGES|SECTIONPAGES)\b", fields, re.I) or node.find(".//"+W+"pgNum") is not None:
                flag(loc, "页码域", "禁用", "存在")
        if any(t.tag in (W+"drawing", W+"pict", W+"object") for t in node.iter()):
            images.append(loc)
            if rules.get("no_images") and number not in allowed:
                flag(loc, "图片或绘图对象", "禁用", "存在")
        if any(attr(t, "type") == "page" for t in node.iter(W+"br")):
            breaks.append(loc)

    scan_words("文件名", path.name)
    with ZipFile(path) as z:
        names = z.namelist()
        if rules.get("no_signature") and any(n.lower().startswith("_xmlsignatures/") for n in names):
            flag("文档包", "电子签名部件", "禁用", "存在")
        for name in names:
            if not (name.endswith((".xml", ".rels")) and name.startswith(("word/", "docProps/"))):
                continue
            if z.getinfo(name).file_size > 96*1024**2:
                raise ValueError("部件过大，请单独核查")
            part = ET.fromstring(z.read(name))
            if terms:
                scan_words(name, "".join(part.itertext())+" "+" ".join(v for t in part.iter() for v in t.attrib.values()))
            if name == "word/document.xml":
                for i, node in enumerate(part.iter(W+"p"), 1):
                    one(f"段{i}", node, i)
            elif re.fullmatch(r"word/(header|footer)[^/]*\.xml", name):
                tag = "header" if name.startswith("word/header") else "footer"
                if rules.get("no_"+tag) and (any((t.text or "").strip() for t in part.iter(W+"t"))
                        or any(t.tag in (W+"pict", W+"drawing", W+"object", W+"fldSimple", W+"instrText")
                               for t in part.iter())):
                    flag(name, "页眉" if tag == "header" else "页脚", "禁用", "有内容，核对各节引用")
                one(name, part)
            elif name in {"word/comments.xml", "word/footnotes.xml", "word/endnotes.xml"}:
                if rules.get("no_comments") and any(True for _ in part.iter(W+"comment")):
                    flag(name, "批注", "禁用", "存在")
                one(name, part)
    for number in sorted(allowed):
        if f"段{number}" not in images:
            flag(f"段{number}", "插图例外", "复核允许位置", "未找到图形，可能已换段")
    return images, breaks


def audit(path, rules):
    doc = inspect_doc(path, 1, 0)
    validate(rules, doc)
    findings, groups = [], defaultdict(list)
    headings, orphans = [], []

    def flag(loc, key, expected, actual):
        findings.append({"位置": loc, "项目": key, "要求": expected, "读值": actual})

    if not doc["取样段落"]:
        flag("文档", "无可读段落", "核对原件", NA)
    for p in doc["取样段落"]:
        if not any(g["字符数"] for g in p["文字格式"]):
            continue
        number = p["段号"]
        role = rules.get("roles", {}).get(str(number), role_of(p))
        groups[role].append(p)
        controls = p["分页与编号"]
        if role == "标题" and controls.get("keepNext") is not True:
            headings.append(number)
        if controls.get("widowControl") is False:
            orphans.append(number)
        check_style(p, role, rules.get("styles", {}).get(role, {}), flag)
    for role in rules.get("styles", {}):
        if role not in groups:
            flag("文档", "规则未覆盖", role, "未识别有文字的该类段落")
    page_checks(doc, rules, flag)
    images, breaks = scan_parts(path, doc, rules, flag)
    stats = {}
    for role, paragraphs in groups.items():
        counts = profile(paragraphs)
        atypical = defaultdict(list)
        for p in paragraphs:
            for key, record in profile([p]).items():
                if record["主值"] and set(record["主值"]) - set(counts[key]["主值"]):
                    atypical[key].append(p["段号"])
        stats[role] = {"段数": len(paragraphs), "按字符分布": counts, "偏离本组主值的段号": atypical}
    repeat = [{"表号": t["表号"], "行数": t["行数"], "重复表头": t["重复标题行"],
               "禁跨页断行": t["禁跨页断行"]} for t in doc["表格"]]
    return {"总段数": doc["总段数"], "已录规则": sorted(rules), "规则复核项": findings,
            "分节": doc["节"], "分组统计": stats, "实排复查": {
                "标题未明确与下段同页": headings, "显式关闭孤行控制": orphans,
                "手动分页": breaks, "图片或对象": images, "表格": repeat},
            "边界": "XML 段序含表格。统计提示不判违规。图中文字、自动序号、页眉页脚实际启用、手填页码、孤行、断表、空白页、签章和平台转换须看原件与最终预览。"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("docx", type=Path)
    p.add_argument("--rules", type=Path)
    args = p.parse_args()
    try:
        rules = json.loads(args.rules.read_text(encoding="utf-8-sig")) if args.rules else {}
        result = audit(args.docx, rules)
    except (KeyError, OSError, BadZipFile, ValueError, ET.ParseError, RuntimeError, OverflowError) as exc:
        p.error(str(exc) if type(exc) is ValueError and str(exc) else "无法读取 DOCX 或规则")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result["规则复核项"]))


if __name__ == "__main__":
    raise SystemExit(main())
