#!/usr/bin/env python3
"""定位 DOCX 中的对象、动作和成果词组。默认仅给段号和提示，可选脱敏片段，不判定响应。"""
import argparse
from collections import deque
import json
from pathlib import Path
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

from chapter_coverage import NUMBER, content, is_body


def term(s):
    value = unicodedata.normalize("NFKC", s).strip().casefold()
    # 短缩写须独立于其他英文单词，可与汉字相连。允许中文字符间断行。
    value = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", value)
    return re.sub(r"\s+", " ", value)


def literal(s):
    t = term(s)
    left = r"(?<![a-z0-9])" if re.match("[a-z0-9]", t) else ""
    right = r"(?![a-z0-9])" if re.search("[a-z0-9]$", t) else ""
    return left + re.escape(t) + right


def load_checks(path):
    checks = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(checks, list) or not checks:
        raise ValueError("请提供非空的条目数组")
    seen = set()
    for x in checks:
        if not isinstance(x, dict) or set(x) - {"id", "section", "groups"}:
            raise ValueError("条目仅接受 id、section、groups")
        name, scope, groups = x.get("id"), x.get("section", ""), x.get("groups")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,48}", name) or name in seen:
            raise ValueError("每项须给唯一的简短字母数字编号")
        seen.add(name)
        if not isinstance(scope, str) or (scope and not NUMBER.fullmatch(scope)):
            raise ValueError("section 应为正文标题已显示的编号")
        if not isinstance(groups, list) or not groups:
            raise ValueError("groups 应为非空数组")
        for g in groups:
            if not isinstance(g, list) or not g or any(not isinstance(v, str) or not term(v) for v in g):
                raise ValueError("每组至少含一个非空检索词")
        yield name, scope, [re.compile("|".join(map(literal, g))) for g in groups]


RECHECK = {
    "否定或偏离": re.compile(r"不(?:支持|满足|接受|提供|具备|能|符合|包含|适用|可用|响应|承诺)|"
                         r"未(?:能|有|支持|满足|提供|实现|通过)|无法|尚无|负偏离|部分满足|不予"),
    "条件或未来安排": re.compile(r"如需|仅(?:限|在|当|适用)|条件下|前提|若|另购|选配|经.{1,16}后|"
                               r"需(?:要|另|由|经|配备)|拟(?:于|提供|开发|支持)|将(?:于|支持)|后续版本"),
    "需求或引文": re.compile(r"(?:技术|采购|招标|文件|原文)(?:要求|条款|需求|规定)|原文|须(?:能|支持|提供)"),
}


def excerpt(text, normal, phrases):
    """只返回命中位置附近片段，缩减敏感内容暴露。"""
    start = min((m.start() for pat in phrases if (m := pat.search(normal))), default=0)
    text = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"[^\s@]{1,96}@[^\s@]{1,128}|(?:\d[- ]?){7,}[xX]?", lambda m: "×" * len(m[0]), text)
    lo, hi = max(0, start - 30), start + 66
    return ("…" if lo else "") + text[lo:hi] + ("…" if hi < len(text) else "")


def collect(path):
    headings, rows, parents = set(), [], {}
    block = 0
    for pos, table, text, lvl, _ in content(path):
        if lvl > 0 and not table and text:
            block = pos
            parents = {l: v for l, v in parents.items() if l < lvl}
            m = NUMBER.match(text)
            if m:
                key = m.group()
                parents[lvl] = key
                headings.add(key)
        if is_body(text, lvl):
            rows.append((pos, block, tuple(parents.values()), term(text), text))
    return headings, rows


def locate(name, scope, patterns, headings, rows, width, show=False):
    result = {"id": name, "section": scope}
    if scope and scope not in headings:
        return dict(result, 状态="未识别指定标题")
    first, outside, hits = {}, {}, deque()
    found_at = None
    reviews, snippets = [], {}
    for n, (pos, block, owners, t, raw) in enumerate(rows):
        inside = not scope or scope in owners
        matches = {j for j, pat in enumerate(patterns, 1) if pat.search(t)}
        if not matches:
            continue
        for j in matches:
            (first if inside else outside).setdefault(j, pos)
        if inside:
            flags = [k for k, pat in RECHECK.items() if pat.search(t)]
            if flags:
                reviews.append({"段号": pos, "提示": flags})
            if show and (not found_at or flags):
                snippets[pos] = excerpt(raw, t, patterns)
        if not inside or found_at:
            continue
        while hits and (block != hits[0][1] or n - hits[0][0] >= width):
            hits.popleft()
        hits.append((n, block, pos, matches))
        if len(set().union(*(h[3] for h in hits))) == len(patterns):
            found_at = [h[2] for h in hits]
    missing = sorted(set(range(1, len(patterns)+1)) - first.keys())
    if found_at:
        state = "近邻定位"
    elif not missing:
        state = "分散定位"
    elif first:
        state = "部分定位"
    else:
        state = "仅章外定位" if outside else "未定位"
    result["语境复核"] = reviews
    if show:
        relevant = set(found_at or first.values()) | {r["段号"] for r in reviews}
        result["命中片段"] = [{"段号": p, "文本": snippets[p]} for p in sorted(relevant)]
    return dict(result, 状态=state, 近邻段号=found_at or [], 组别首段=first,
                范围内未定位组=missing, 范围外线索={j: outside[j] for j in missing if j in outside})


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("docx", type=Path)
    cli.add_argument("checklist", type=Path)
    cli.add_argument("--window", type=int, default=3, help="同一小节内的有效段落窗口，表内每段单计")
    cli.add_argument("--excerpt", action="store_true", help="本地显示命中附近文本，含敏感资料时禁用")
    args = cli.parse_args()
    if args.window < 1:
        cli.error("窗口须为正整数")
    try:
        checks = list(load_checks(args.checklist))
        headings, rows = collect(args.docx)
        reports = [locate(*check, headings, rows, args.window, args.excerpt) for check in checks]
    except (ValueError, OSError, RuntimeError, AttributeError, KeyError, ET.ParseError, zipfile.BadZipFile) as e:
        cli.error(str(e) if type(e) is ValueError else "文件或格式错误，请检查 DOCX 与清单")
    print(json.dumps({"定位": reports,
                      "说明": "段序沿用 chapter_coverage。可见编号与大纲须同时存在才能限定章节。仅检索正文和表格文字，须核对引用、否定、术语、实际证明和附件图。语境提示仅按命中段内关键词筛查，需查原文和前后段。命中不证明满足，未命中不等于缺项。"},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
