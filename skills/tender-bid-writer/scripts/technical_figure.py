"""Create editable DOT and optionally SVG from verified figure labels and references."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from xml.etree import ElementTree

from bid_quality_check import compact, extract


def ensure(test, reason):
    if not test:
        raise ValueError(reason)


def text(value):
    ensure(isinstance(value, str) and value.strip() and len(value) <= 500
           and not any(ord(c) < 32 and c != "\n" for c in value), "标签为空、过长或有控制字符")
    return value


def quote(value):
    return json.dumps(text(value), ensure_ascii=False)


def make(obj):
    def rows(name):
        v = obj[name]
        ensure(isinstance(v, list) and v, name + " 不得为空")
        return v

    ensure(isinstance(obj, dict) and set("allowed facts nodes edges".split()) <= set(obj)
           <= set("allowed facts nodes edges font size direction".split()), "请核对图纸字段")
    ensure(obj["allowed"] is True, "未确认允许插图，不生成文件")
    direction = obj.get("direction", "TB")
    size = obj.get("size", 12)
    font = text(obj.get("font", "Noto Sans CJK SC"))
    ensure(direction in ("TB", "LR") and type(size) in (float, int) and 0 < size <= 150, "方向或字号错误")
    ensure(re.fullmatch(r"[\w .-]+", font), "请指定单个本地字体名称")
    facts = {}
    for f in rows("facts"):
        ensure(isinstance(f, dict) and set(f) == {"id", "label", "source"}, "事实须有 id、label、source")
        k = text(f["id"])
        ensure(k not in facts, "事实编号重复")
        text(f["source"])
        facts[k] = text(f["label"])
    style = f'fontname={quote(font)},fontsize={size},color="black",fontcolor="black"'
    lines = ["digraph technical {", f"  graph [rankdir={direction},bgcolor=white,nodesep=0.45,ranksep=0.52];",
             f"  node [shape=box,margin=\"0.18,0.11\",{style}];", f"  edge [arrowsize=0.72,{style}];"]
    nodes, used, linked, arcs = {}, set(), set(), set()

    def label(entry):
        ref = text(entry["fact"])
        ensure(ref in facts, "引用未知事实 " + ref)
        used.add(ref)
        return quote(facts[ref])

    for i, row in enumerate(rows("nodes")):
        ensure(isinstance(row, dict) and set(row) == {"id", "fact"}, "节点须有 id、fact")
        k = text(row["id"])
        ensure(k not in nodes, "节点编号重复")
        nodes[k] = "n" + str(i)
        lines.append(f'  {nodes[k]} [label={label(row)}];')
    for e in rows("edges"):
        ensure(isinstance(e, dict) and set(e) == {"from", "to", "fact"}, "连线须有 from、to、fact")
        a, b, f = text(e["from"]), text(e["to"]), text(e["fact"])
        ensure(a in nodes and b in nodes and a != b, "端点缺失或自环")
        ensure((a, b, f) not in arcs, "连线重复")
        arcs.add((a, b, f))
        linked.update((a, b))
        lines.append(f'  {nodes[a]} -> {nodes[b]} [label={label(e)}];')
    ensure(linked == nodes.keys(), "有孤立节点，请核用途")
    return "\n".join(lines + ["}", ""]), {k: facts[k] for k in sorted(used)}


def check_body(path, expected):
    flags = []
    pieces = [compact(line) for _, line, _ in extract(path, lambda *a: flags.append(str(a[0])))]
    return {"未在文字中找到的事实编号": [k for k, s in expected.items()
                                      if not any(compact(s) in line for line in pieces)],
            "提取复核数量": len(flags)}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--dot", type=Path, required=True)
    cli.add_argument("--svg", type=Path)
    cli.add_argument("--body", type=Path)
    args = cli.parse_args()
    try:
        ensure(args.dot.suffix.lower() == ".dot" and not args.dot.exists(), "请提供未占用的 .dot 路径")
        graph, facts = make(json.loads(args.source.read_text(encoding="utf-8-sig")))
        report = {"范围": "标签取自台账。需复核方向、型号、授权和成图可读性。"}
        if args.body:
            ensure(args.body.is_file(), "正文文件不存在")
            result = check_body(args.body, facts)
            if any(result.values()):
                print(json.dumps({**report, **result}, ensure_ascii=False))
                return 1
        if args.svg:
            ensure(args.svg.suffix.lower() == ".svg" and not args.svg.exists(), "请提供未占用的 .svg 路径")
            tool = shutil.which("dot")
            ensure(tool, "缺少 Graphviz，可省略 --svg 生成可编辑的 DOT 源稿")
            svg = subprocess.run([tool, "-Tsvg"], input=graph.encode(), capture_output=True,
                                 check=True, timeout=30).stdout
            ensure(ElementTree.fromstring(svg).tag.endswith("svg"), "图形输出格式异常")
        with args.dot.open("x", encoding="utf-8") as f:
            f.write(graph)
        if args.svg:
            with args.svg.open("xb") as f:
                f.write(svg)
        print(json.dumps({**report, "已引用事实": list(facts), "检查正文": bool(args.body)}, ensure_ascii=False))
        return 0
    except (ValueError, OSError, subprocess.SubprocessError, ElementTree.ParseError) as e:
        print(f"图纸输入或生成错误：{e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
