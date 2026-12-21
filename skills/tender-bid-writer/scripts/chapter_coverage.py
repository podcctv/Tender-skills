#!/usr/bin/env python3
"""只读 DOCX 正文篇幅检查。Python 3.9+，不显示正文、标题或文件名。"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
UNIT = re.compile(r"[A-Za-z0-9]+|[^\W_]")
NUMBER = re.compile(r"^(第[一二三四五六七八九十百零〇两0-9]+[编篇章节目卷]|\d{1,3}(?:[.．]\d{1,3}){0,8})(?!\d|[.．]\d)")
SKIP = re.compile(r"toc\d*|tocheading|目录\d*|caption|题注|图表目录|tableoffigures|title|subtitle|[副主]?标题|封面")
LABEL = re.compile(r"^(?:图|表|附图|附表)\s*[0-9一二三四五六七八九十]+(?:[.－—-]\d+)*(?:$|\s|[：、])")
LIMIT = 60


def value(node, path):
    hit = node.find(path, {"w": W[1:-1]})
    return hit.get(W + "val", "") if hit is not None else ""


def kind(p, styles):
    """显式大纲优先，随后查样式继承链。0 为普通段，-1 为目录、题注等。"""
    outline = value(p, "w:pPr/w:outlineLvl")
    style = value(p, "w:pPr/w:pStyle")
    seen = set()
    heading = 0
    while style and style not in seen:
        seen.add(style)
        name, level, base = styles.get(style, ("", "", ""))
        outline = outline or level
        for raw in (name, style):
            label = re.sub(r"\s", "", raw).lower()
            if SKIP.fullmatch(label):
                return -1
            match = re.fullmatch(r"(?:heading|标题)([1-9])", label)
            if match and not heading:
                heading = int(match[1])
        style = base
    if outline.isdigit():
        return int(outline) + 1 if int(outline) < 9 else 0
    return heading


def paragraphs(node, table=False):
    if node.tag in (W + "del", W + "moveFrom", W + "txbxContent"):
        return
    if node.tag == W + "p":
        yield node, table
    else:
        for child in node:
            yield from paragraphs(child, table or node.tag == W + "tbl")


def read_xml(z, name):
    if z.getinfo(name).file_size > 64 * 1024**2:
        raise ValueError("主文档或样式 XML 过大")
    return ET.fromstring(z.read(name))


def content(path):
    """按原段序返回可见候选段。目录域、删除的段落及文本框除外。"""
    with zipfile.ZipFile(path) as z:
        root = read_xml(z, "word/document.xml")
        styles = {}
        if "word/styles.xml" in z.namelist():
            for s in read_xml(z, "word/styles.xml").findall(W + "style"):
                styles[s.get(W + "styleId")] = (value(s, "w:name"), value(s, "w:pPr/w:outlineLvl"), value(s, "w:basedOn"))
    toc_depth = 0
    for i, (p, table) in enumerate(paragraphs(root.find(W + "body")), 1):
        fields = "".join(e.text or "" for e in p.iter(W + "instrText"))
        if toc_depth or re.search(r"\bTOC\b", fields, re.I):
            marks = [e.get(W + "fldCharType") for e in p.iter(W + "fldChar")]
            toc_depth = max(0, toc_depth + marks.count("begin") - marks.count("end"))
            continue
        if any(re.search(r"\bTOC\b", e.get(W + "instr", ""), re.I) for e in p.iter(W + "fldSimple")):
            continue
        text = unicodedata.normalize("NFKC", "".join(e.text or "" for e in p.iter(W + "t"))).strip()
        lvl = kind(p, styles)
        yield i, table, text, lvl, p


def is_body(text, lvl):
    return not lvl and bool(text) and not LABEL.match(text) and text.replace(" ", "") not in ("目录", "附图目录", "附表目录")


def scan(path, depth, density):
    sections, repeated = [], defaultdict(list)
    keys = ("正文", "净正文", "表内", "图片")
    def section(i, level, number):
        row = {"起始段": i, "级别": level, "编号": number, **dict.fromkeys(keys, 0)}
        sections.append(row)
        return row

    row = section(1, 0, "")
    for i, table, text, lvl, p in content(path):
        if text and not table and 0 < lvl <= depth:
            match = NUMBER.match(text)
            row = section(i, lvl, match.group() if match else "")
        row["图片"] += sum(e.tag.rsplit("}", 1)[-1] in ("blip", "imagedata") for e in p.iter())
        if not is_body(text, lvl):
            continue
        n = len(UNIT.findall(text))
        if table:
            row["表内"] += n
            continue
        row["正文"] += n
        if n >= LIMIT:
            hits = repeated[re.sub(r"\s+", "", text)]
            hits.append(i)
            if len(hits) > 1:
                continue
        row["净正文"] += n
    total = {key: sum(r[key] for r in sections) for key in keys}
    if density:
        for r in [total] + sections:
            r["净正文折合页"] = round(r["净正文"] / density, 2)
    return {
        "口径": "主文档段序，级别0为首标题前或无分章。按指定级及其上级切分，各段只归一处。汉字逐字，连续英数计一，标点与空白不计。净正文仅扣除全文中60单位起的重复长段后次。",
        "边界": "按大纲、样式及常见标记排除标题、目录和题注。手排封面、附件、修订、隐藏文本和图像回退须另核。折合页不含图表、留白及分页，不代表实排页数、质量或得分。",
        "每页单位": density, "合计": total, "分段": sections,
        "重复长段段号": [v for v in repeated.values() if len(v) > 1]
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog="例：python3 chapter_coverage.py 技术册.docx --level 2 --chars-per-page 650")
    parser.add_argument("docx", type=Path)
    parser.add_argument("--level", type=int, choices=range(1, 10), default=2, help="最细分段层级，默认2")
    parser.add_argument("--chars-per-page", type=int, help="同模板样章实测每页净正文单位数，正整数")
    args = parser.parse_args()
    if args.chars_per_page is not None and args.chars_per_page <= 0:
        parser.error("每页净正文单位数须为正整数")
    try:
        result = scan(args.docx, args.level, args.chars_per_page)
    except (OSError, KeyError, ET.ParseError, zipfile.BadZipFile, ValueError, RuntimeError, AttributeError):
        parser.error("无法读取主文档或样式，请检查 DOCX 完整性、加密状态和 XML 大小")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
