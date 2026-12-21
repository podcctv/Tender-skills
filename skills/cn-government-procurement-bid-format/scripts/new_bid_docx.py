#!/usr/bin/env python3
"""在无指定模板时创建传统黑白标书的空白 DOCX。依赖 python-docx。"""
import argparse
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm


def add(parent, tag, **attrs):
    node = OxmlElement("w:" + tag)
    for key, value in attrs.items():
        node.set(qn("w:" + key), str(value))
    parent.append(node)
    return node


def clear_props(style, *names):
    for name in names:
        for old in style.findall(qn("w:" + name)):
            style.remove(old)


def run_style(parent, size, font="宋体", bold=False):
    # 重建属性，去掉内置标题的主题字体、蓝色和斜体。
    r = add(parent, "rPr")
    latin = "Times New Roman"
    add(r, "rFonts", ascii=latin, hAnsi=latin, cs=latin, eastAsia=font)
    if bold:
        add(r, "b")
        add(r, "bCs")
    add(r, "color", val="000000")
    add(r, "sz", val=int(size * 2))
    add(r, "szCs", val=int(size * 2))
    add(r, "lang", val="en-US", eastAsia="zh-CN")


def paragraph_props(parent, align, line, before=0, after=0, indent=False, level=None,
                    keep=False, toc=None):
    p = add(parent, "pPr")
    if keep:
        add(p, "keepNext")
        add(p, "keepLines")
    if toc is not None:
        add(add(p, "tabs"), "tab", val="right", pos=Cm(15.7).twips, leader="dot")
    add(p, "spacing", before=before * 20, after=after * 20, line=line, lineRule="auto")
    # 同时给出两字符缩进和不识别字符单位时的 24 磅回退值。
    add(p, "ind", firstLineChars=200 if indent else 0, firstLine=480 if indent else 0,
        left=(toc or 0) * 240)
    add(p, "jc", val=align)
    if level is not None:
        add(p, "outlineLvl", val=level)


def paragraph(styles, name, size=12, font="宋体", bold=False, align="left", line=360, **props):
    style = styles[name] if name in styles else styles.add_style(
        name, WD_STYLE_TYPE.PARAGRAPH, builtin=name.startswith("TOC "))
    if name != "Normal":
        style.base_style = styles["Normal"]
        style.next_paragraph_style = styles["Normal"]
    style.hidden = False
    style.quick_style = True
    node = style.element
    clear_props(node, "pPr", "rPr")
    paragraph_props(node, align, line, **props)
    run_style(node, size, font, bold)
    link = node.find(qn("w:link"))
    if link is not None:
        linked = styles.element.get_by_id(link.get(qn("w:val")))
        if linked is not None:
            clear_props(linked, "rPr")
            run_style(linked, size, font, bold)


def table_style(style):
    node = style.element
    clear_props(node, "pPr", "rPr", "tblPr", "tcPr", "tblStylePr")
    paragraph_props(node, "left", 288)
    run_style(node, 10.5)
    table = add(node, "tblPr")
    borders = add(table, "tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        add(borders, side, val="single", sz=4, space=0, color="000000")
    add(table, "shd", val="clear", fill="FFFFFF")
    margins = add(table, "tblCellMar")
    for side, width in (("top", 60), ("left", 100), ("bottom", 60), ("right", 100)):
        add(margins, side, w=width, type="dxa")
    add(add(node, "tcPr"), "vAlign", val="center")
    header = add(node, "tblStylePr", type="firstRow")
    paragraph_props(header, "center", 288, keep=True)
    run_style(header, 10.5, bold=True)


def build(page_number=False):
    doc = Document()
    doc.core_properties.author = doc.core_properties.comments = ""
    section = doc.sections[0]
    section.orientation = WD_ORIENT.PORTRAIT
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = Cm(2.8)
    section.top_margin = section.bottom_margin = section.right_margin = Cm(2.5)
    styles = doc.styles
    for name in ("Normal", "Body Text"):
        paragraph(styles, name, align="both", indent=True)
    for level, size in enumerate((16, 15, 14, 12, 12, 12, 12, 12, 12)):
        paragraph(styles, f"Heading {level+1}", size, "黑体", True,
                  before=12 if level < 2 else 6, after=6, keep=True, level=level)
    for name in ("Title", "封面标题"):
        paragraph(styles, name, 22, "黑体", True, "center", after=12)
    paragraph(styles, "Subtitle", 16, "黑体", False, "center")
    paragraph(styles, "封面信息", 14, align="center")
    paragraph(styles, "落款", align="right")
    paragraph(styles, "TOC Heading", 16, "黑体", True, "center", after=12, level=9, keep=True)
    for i in range(3):
        paragraph(styles, f"TOC {i+1}", toc=i)
    paragraph(styles, "Caption", 10.5, align="center", line=288, before=3, after=3)
    paragraph(styles, "表头", 10.5, bold=True, align="center", line=288, keep=True)
    paragraph(styles, "表内文字", 10.5, line=288)
    paragraph(styles, "Footer", 10.5, align="center", line=240)
    for name in ("Normal Table", "Table Grid"):
        table_style(styles[name])
    for elem in doc.settings.element.xpath("./w:themeFontLang"):
        elem.set(qn("w:eastAsia"), "zh-CN")
    if page_number:
        footer = section.footer.paragraphs[0]
        footer.style = "Footer"
        add(footer._p, "fldSimple", instr="PAGE")
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="尚不存在的 .docx 文件名")
    parser.add_argument("--page-number", action="store_true", help="在页脚居中插入动态页码")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".docx":
        parser.error("输出文件须使用 .docx 扩展名")
    buffer = BytesIO()
    build(args.page_number).save(buffer)
    try:
        with args.output.open("xb") as out:
            out.write(buffer.getbuffer())
    except FileExistsError:
        parser.error("目标已存在，请指定新的文件名")
    except OSError as error:
        parser.error(f"无法新建文档，{error}")
    print(f"已新建空白标书底稿 {args.output}")


if __name__ == "__main__":
    main()
