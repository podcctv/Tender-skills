#!/usr/bin/env python3
"""只读提取一至两份 DOCX 的排版样本。标准输出 JSON，不输出文件名、段落正文或批注。"""
import argparse
from collections import Counter
import unicodedata
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
import zipfile

NA = "未核"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ON = {"true", "1", "on"}
OFF = {"false", "0", "off"}


def attr(node, key="val", default=None):
    return node.get(W + key, default) if node is not None else default


def value(node, tag):
    return attr(node.find(W + tag)) if node is not None else None


def scaled(raw, divisor, unit):
    try:
        return f"{int(raw)/divisor:.3f}".rstrip("0").rstrip(".") + unit
    except (TypeError, ValueError):
        return NA


def chain(styles, sid):
    """从基样式到所用样式，遇未定义或循环引用就停止。"""
    stack = []
    while sid:
        if sid in stack or sid not in styles:
            stack.append(sid + "（继承未核）")
            break
        stack.append(sid)
        sid = value(styles[sid], "basedOn")
    return stack[::-1]


def style_info(styles, ids):
    return [{"ID": i, "名称": value(styles.get(i), "name") or NA} for i in ids]


def theme_fonts(theme, settings):
    fonts = {}
    lang = attr(settings.find(W+"themeFontLang"), "eastAsia")
    script = {"zh-CN": "Hans", "zh-SG": "Hans", "zh-TW": "Hant", "zh-HK": "Hant",
              "zh-MO": "Hant", "ja-JP": "Jpan", "ko-KR": "Hang"}.get(lang)
    for family in ("major", "minor"):
        node = theme.find(f".//{{*}}fontScheme/{{*}}{family}Font")
        if node is None:
            continue
        names = {child.get("script", child.tag.split("}")[-1]): child.get("typeface")
                 for child in node}
        for key in ("Ascii", "HAnsi"):
            fonts[family + key] = names.get("latin")
        fonts[family+"EastAsia"] = names.get("ea") or names.get(script)
    return fonts


def char_format(layers, fonts):
    result = {k: NA for k in ("中文", "西文", "高位西文", "字号", "粗体", "倾斜", "下划线", "颜色")}
    for node, is_style in layers:
        if node is None:
            continue
        family = node.find(W+"rFonts")
        for key, lang in (("eastAsia", "中文"), ("ascii", "西文"), ("hAnsi", "高位西文")):
            theme = attr(family, key+"Theme")
            if theme:
                result[lang] = f"{fonts.get(theme) or NA}（主题 {theme}）"
            elif attr(family, key):
                result[lang] = attr(family, key)
        if value(node, "sz"):
            result["字号"] = scaled(value(node, "sz"), 2, "磅")
        for tag, key in (("b", "粗体"), ("i", "倾斜")):
            mark = node.find(W+tag)
            if mark is None:
                continue
            flag = attr(mark, "val", "1")
            # 样式中的“开”是切换，直接设置是绝对值。
            if flag in ON:
                result[key] = not (is_style and result[key] is True)
            elif flag in OFF:
                if not is_style:
                    result[key] = False
            else:
                result[key] = NA
        underline = node.find(W+"u")
        if underline is not None:
            kind = attr(underline)
            if kind == "none" or kind in OFF:
                result["下划线"] = False
            elif kind in {"single", "words", "double", "thick", "dotted", "dottedHeavy",
                          "dash", "dashedHeavy", "dashLong", "dashLongHeavy", "dotDash",
                          "dashDotHeavy", "dotDotDash", "dashDotDotHeavy", "wave",
                          "wavyHeavy", "wavyDouble"}:
                result["下划线"] = True
            else:
                result["下划线"] = NA
        color = node.find(W+"color")
        if color is not None:
            result["颜色"] = attr(color, "val", NA)
            if attr(color, "themeColor"):
                result["颜色"] += f"（主题 {attr(color, 'themeColor')}，最终色未核）"
    return result


def char_counts(run):
    chars = Counter()
    for item in run.findall(W + "t"):
        for ch in item.text or "":
            if not ch.isspace():
                script = ("西文" if ch.isascii() else "中文" if unicodedata.east_asian_width(ch)
                          in {"W", "F", "H"} else "高位西文")
                chars[script] += 1
    return chars


def profile(paragraphs):
    """按非空白字符计算。语言字段只统计其实际使用字符。"""
    result = {key: Counter() for key in ("中文", "西文", "高位西文", "字号", "行距")}
    for p in paragraphs:
        for group in p["文字格式"]:
            for key, counts in result.items():
                n = group.get(key + "字符数", group["字符数"])
                if n:
                    counts[p["行距"] if key == "行距" else str(group[key])] += n
    summary = {}
    for key, counts in result.items():
        total = sum(counts.values())
        top = max(counts.values(), default=0)
        summary[key] = {"主值": sorted(k for k, n in counts.items() if n == top),
                        "字符数": total, "分布": [{"值": k, "字符数": n, "占比%": round(100*n/total, 2)}
                                               for k, n in counts.most_common()]}
    return summary


def para_format(layers):
    spacing, indent = {}, {}
    align = NA
    controls = {}
    for node in layers:
        if node is None:
            continue
        align = value(node, "jc") or align
        for tag in ("keepNext", "widowControl", "keepLines", "pageBreakBefore"):
            mark = node.find(W+tag)
            if mark is not None:
                controls[tag] = attr(mark, "val", "1") in ON
        if value(node, "outlineLvl") is not None:
            controls["outlineLvl"] = value(node, "outlineLvl")
        if node.find(W+"numPr") is not None:
            controls["numPr"] = value(node.find(W+"numPr"), "numId") != "0"
        for name, dest in (("spacing", spacing), ("ind", indent)):
            part = node.find(W+name)
            if part is not None:
                attrs = {k.split("}")[-1]: v for k, v in part.attrib.items()}
                if name == "ind" and any(k.startswith(("hanging", "firstLine")) for k in attrs):
                    for k in ("hanging", "hangingChars", "firstLine", "firstLineChars"):
                        dest.pop(k, None)
                dest.update(attrs)
    def space(side):
        if spacing.get(side+"Autospacing") in ON:
            return "自动"
        if side+"Lines" in spacing:
            return scaled(spacing[side+"Lines"], 100, "行")
        return scaled(spacing.get(side), 20, "磅")

    line, mode = spacing.get("line"), spacing.get("lineRule")
    if mode == "auto":
        height = "多倍 " + scaled(line, 240, "倍")
    elif mode in ("exact", "atLeast"):
        height = ("固定 " if mode == "exact" else "最小 ") + scaled(line, 20, "磅")
    else:
        height = f"模式未核，原值 {line}" if line else NA
    ind = {k: scaled(v, 100, "字符") if k.endswith("Chars") else scaled(v, 20, "磅")
           for k, v in indent.items()}
    return {"分页与编号": controls, "对齐": align, "缩进": ind or NA, "行距": height, "段前": space("before"), "段后": space("after")}


def section_info(node):
    size, margins = node.find(W+"pgSz"), node.find(W+"pgMar")
    return {"纸宽": scaled(attr(size, "w"), 1440/25.4, "mm"),
            "纸高": scaled(attr(size, "h"), 1440/25.4, "mm"),
            "方向标记": attr(size, "orient", NA),
            "页边距": {k: scaled(attr(margins, k), 1440/25.4, "mm")
                       for k in ("top", "bottom", "left", "right", "header", "footer", "gutter")}}


def table_info(table, props):
    tr = table.findall(W+"tr")
    grid = [scaled(attr(col, "w"), 20, "磅") for col in table.findall(W+"tblGrid/"+W+"gridCol")]
    headers = []
    for i, row in enumerate(tr, 1):
        mark = row.find(W+"trPr/"+W+"tblHeader")
        if mark is not None and attr(mark, "val", "1") in ON:
            headers.append(i)
    out = {"行数": len(tr), "列宽": grid or NA, "宽度": NA, "对齐": NA, "布局": NA,
           "重复标题行": headers, "禁跨页断行": [
               i for i, row in enumerate(tr, 1)
               if attr(row.find(W+"trPr/"+W+"cantSplit"), "val", "1") in ON
               and row.find(W+"trPr/"+W+"cantSplit") is not None]}
    borders = {}
    for node in props:
        out["对齐"] = value(node, "jc") or out["对齐"]
        out["布局"] = attr(node.find(W+"tblLayout"), "type") or out["布局"]
        width = node.find(W+"tblW")
        if width is not None:
            mode = attr(width, "type")
            out["宽度"] = (scaled(attr(width,"w"), 20, "磅") if mode == "dxa" else
                          scaled(attr(width,"w"), 50, "%") if mode == "pct" else mode or NA)
        for b in node.findall(W+"tblBorders/*"):
            borders[b.tag.split("}")[-1]] = [attr(b, "val", NA), scaled(attr(b, "sz"), 8, "磅"),
                                           attr(b, "color", NA)]
    out["边框（线型、宽度、颜色）"] = borders or NA
    return out


def inspect_doc(path, start, limit, selected=None):
    with zipfile.ZipFile(path) as z:
        def read(name, required=False):
            name = "word/" + name + ".xml"
            if not required and name not in z.namelist():
                return ET.Element("empty")
            if z.getinfo(name).file_size > 96 * 1024**2:
                raise ValueError
            return ET.fromstring(z.read(name))

        doc, style_doc = read("document", True), read("styles")
        if doc.find(W+"body") is None:
            raise ValueError
        fonts = theme_fonts(read("theme/theme1"), read("settings"))

    styles = {attr(s, "styleId"): s for s in style_doc.findall(W+"style")}
    defaults = {attr(s, "type"): k for k, s in styles.items() if attr(s, "default") in ON}

    def style_chain(node, stype, selector):
        return chain(styles, value(node, selector) or defaults.get(stype))

    def get_props(ids, prop):
        return [styles[i].find(W+prop) for i in ids if i in styles and styles[i].find(W+prop) is not None]

    default_p = style_doc.find(W+"docDefaults/"+W+"pPrDefault/"+W+"pPr")
    default_r = style_doc.find(W+"docDefaults/"+W+"rPrDefault/"+W+"rPr")
    sections, tables, samples = [], [], []
    table_chain, positions = {}, {}
    for idx, tbl in enumerate(doc.iter(W+"tbl"), 1):
        tp = tbl.find(W+"tblPr")
        ids = style_chain(tp, "table", "tblStyle")
        table_chain[tbl] = ids
        props = get_props(ids, "tblPr") + ([tp] if tp is not None else [])
        tables.append({"表号": idx, "样式继承": style_info(styles, ids) or NA, **table_info(tbl, props)})
        for r, row in enumerate(tbl.findall(W+"tr"), 1):
            for c, cell in enumerate(row.findall(W+"tc"), 1):
                positions[cell] = f"表{idx} 行{r} 单元格{c}"

    parents = {node: parent for parent in doc.iter() for node in parent}

    def nearest(node, kind):
        while node in parents:
            node = parents[node]
            if node.tag == W+kind:
                return node
        return None

    count = 0
    for count, p in enumerate(doc.iter(W+"p"), 1):
        pp = p.find(W+"pPr")
        section = len(sections)+1
        boundary = p.find(W+"pPr/"+W+"sectPr")
        if boundary is not None:
            sections.append({"节号": section, "末段": count, **section_info(boundary)})
        if selected and count not in selected:
            continue
        if not selected and (count < start or (limit and count >= start + limit)):
            continue
        tbl, cell = nearest(p, "tbl"), nearest(p, "tc")
        context = positions.get(cell, "正文" if tbl is None else "表格")
        if nearest(p, "txbxContent") is not None:
            context += " 文本框"
        ids = style_chain(pp, "paragraph", "pStyle")
        layers = table_chain.get(tbl, []) + ids
        props = para_format([default_p] + get_props(layers, "pPr") + [pp])
        runs = [r for r in p.iter(W+"r") if nearest(r, "p") is p and
                any(n.text for n in r.findall(W+"t"))]
        formats = {}
        for i, run in enumerate(runs or [pp], 1):
            rp = run.find(W+"rPr") if run is not None else None
            chars = style_chain(rp, "character", "rStyle")
            layers_r = ([(default_r, False)] + [(n, True) for n in get_props(layers + chars, "rPr")]
                        + [(rp, False)])
            fmt = char_format(layers_r, fonts)
            key = (tuple(chars), tuple(fmt.values()))
            group = formats.setdefault(key, {"首次文字段序": i if runs else "仅段落标记",
                        "字符样式继承": style_info(styles, chars) or NA, "出现次数": 0, **fmt})
            group["出现次数"] += 1
            counts = char_counts(run) if runs else Counter()
            group["字符数"] = group.get("字符数", 0) + sum(counts.values())
            for script in ("中文", "西文", "高位西文"):
                key = script+"字符数"
                group[key] = group.get(key, 0) + counts[script]
        samples.append({"段号": count, "节号": section, "位置": context,
                        "段落样式继承": style_info(styles, ids) or NA, **props,
                        "文字格式": list(formats.values())})
    last = doc.find(W+"body/"+W+"sectPr")
    if last is not None:
        sections.append({"节号": len(sections)+1, "末段": count, **section_info(last)})
    return {"总段数": count, "节": sections or NA, "表格": tables, "取样段落": samples, "取样分布": profile(samples)}


def pair_spec(spec):
    try:
        a, b = map(int, spec.split(":"))
        if min(a,b) < 1:
            raise ValueError
        return (a, b)
    except ValueError:
        raise argparse.ArgumentTypeError("按 模板段号:成稿段号 输入，段号从1开始")


def compare_pair(src, dst, pair):
    def fields(doc, idx):
        para = next((p for p in doc["取样段落"] if p["段号"] == idx), None)
        if para is None:
            return {}
        result = {k: para[k] for k in ("对齐","缩进","段前","段后","行距")}
        for k in ("中文", "西文", "高位西文", "字号", "粗体", "倾斜", "下划线", "颜色"):
            result[k] = sorted({str(group[k]) for group in para["文字格式"]})
        for key, data in profile([para]).items():
            if key != "行距":
                result["主"+key] = data["主值"]
                result[key+"占比%"] = sorted((x["值"], x["占比%"]) for x in data["分布"])
        section = next((s for s in doc["节"] if isinstance(s,dict) and s["节号"] == para["节号"]), {})
        for k in ("纸宽","纸高","页边距"):
            result[k] = section.get(k, NA)
        return result

    a, b = fields(src, pair[0]), fields(dst, pair[1])
    if not a or not b:
        return {"段号对": pair, "错误": "超出段落范围，请核对源稿和成稿段号"}
    diff, unknown = {}, []
    for key in a:
        if NA in str(a[key]) or NA in str(b[key]):
            unknown.append(key)
        if a[key] != b[key]:
            diff[key] = {"源稿": a[key], "成稿": b[key]}
    return {"段号对": pair, "格式值差异": diff, "含未核值": unknown}


def main():
    parser = argparse.ArgumentParser(description="只读提取 DOCX 样式，逐份输出中文 JSON，不输出正文。")
    parser.add_argument("source", type=Path, help="模板或单独取样的 DOCX")
    parser.add_argument("draft", type=Path, nargs="?", help="可选成稿 DOCX")
    parser.add_argument("--start", type=int, default=1, help="起始 XML 段号，含表内段落，从 1 开始")
    parser.add_argument("--limit", type=int, default=40, help="每份取样段数，0 表示全部")
    parser.add_argument("--pair", action="append", type=pair_spec, help="比对模板段号:成稿段号，可重复，仅取指定段")
    args = parser.parse_args()
    if args.pair and (not args.draft or args.limit != 40 or args.start != 1):
        parser.error("--pair 需要两份文档，不能另选取样范围")
    if args.start < 1 or args.limit < 0:
        parser.error("起点至少为 1，段数不得为负")
    output = {"说明": [
        "按主文档 XML 顺序编号，位置不是页码。样式继承由基到子。先取文档默认，再取表格、段落、字符样式和直接格式。",
        "不输出正文。保留格式名称，报告仅供内部比对。表格和节独立列全，两份段号不自动对应。",
        "未核项不得按默认值认定。未解析条件表样式、列表编号、网格影响、修订显隐、页眉页脚和字体替换。请渲染核对。"
    ]}
    status = 0
    for label, path in (("源稿", args.source), ("成稿", args.draft)):
        if path is not None:
            try:
                selected = {pair[0 if label == "源稿" else 1] for pair in args.pair or []}
                output[label] = inspect_doc(path, args.start, args.limit, selected)
            except (OSError, KeyError, ValueError, ET.ParseError, zipfile.BadZipFile, RuntimeError):
                output[label] = "未核，无法读取标准 DOCX。请检查文件、加密、XML 大小与格式。"
                status = 2
    if args.pair and not status:
        output["说明"].append("按指定段号比较文字格式取值集合、主值、非空白字符占比和段、节属性。分语言按实际字符粗分，不比文字顺序。差异含未核线索，不能判断合规。")
        output["指定段落比对"] = [compare_pair(output["源稿"], output["成稿"], p) for p in args.pair]
        if any("错误" in row for row in output["指定段落比对"]):
            status = 2
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
