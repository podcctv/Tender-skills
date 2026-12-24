#!/usr/bin/env python3
"""只读投标文本预检。Python 3.9+，PDF 文本层可选 pypdf。"""
from __future__ import annotations

import argparse
import filecmp
from bisect import bisect_right
from collections import Counter, defaultdict
from decimal import Decimal
from html import unescape
import json
from pathlib import Path
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

TITLE = "# 投标文件文本预检"
SOURCE = re.compile(
    r"^(?:00_source|01_requirements|02_outline|05_qc|07_client_feedback|sources?|"
    r"requirements?|reports?|templates?|原始文件|采购需求|评标办法|格式模板)$|"
    r"招标文件|招标公告|采购文件|磋商文件|询价通知书|谈判文件|更正公告|澄清公告|"
    r"资料清单|标书组织说明|检查报告|预检报告|复核清单|评分标准|需求台账|"
    r"qc_report|delivery_checklist|expert_review|投标文档格式|(?:^|[_-])tender(?:$|[_-])", re.I
)
PENDING = re.compile(
    r"(?<![A-Za-z])(?:TODO|TBD|FIXME)(?![A-Za-z])|待(?:补充|确认|提供|填写|核实|替换|补证|签章|填报)|"
    r"【(?:需投标人确认|占位)|\{\{[^}]+\}\}|[$]\{[^}]+\}|"
    r"(?:项目名称|公司名称|投标人名称|客户名称)\s*[:：]?\s*(?:×{2,}|X{2,}|_{3,}|请填写)|"
    r"(?:×{2,}|X{2,})(?:公司|有限公司|项目)|第\s*[X×]{2,}\s*页", re.I
)
PRICE = re.compile(
    r"[¥￥]\s*\d|人民币\s*(?:[（(]?[大小]写[）)]?)?\s*[:：]?\s*[\d零壹贰叁肆伍陆柒捌玖拾佰仟]|"
    r"\d[\d,.]*\s*(?:万|亿)?元(?!素|件|组)|[壹贰叁肆伍陆柒捌玖拾佰仟万亿零]{2,}[圆元]|"
    r"(?:报价|总价|单价|折扣率?|下浮率|费率)[^\n。；]{0,14}\d|"
    r"开标一览表|报价明细表|分项报价表|投标总价|含税单价"
)
NEGATIVE = re.compile(r"不满足|未满足|不响应|无法(?:提供|响应|满足)|负偏离|不支持|不能提供|不具备|未提供|不接受|不符合|部分满足|未支持")
STYLE = re.compile(r"本节围绕|本章节?将从|从以往经验看|建立健全.{0,18}机制|(?:细化核查|控制要点)\s*\d+")
CHAT = re.compile(
    r"作为(?:一个|一名)?(?:AI|人工智能|语言模型)|以下是?为您(?:生成|整理|撰写|提供)|"
    r"(?:如需|如果您需要).{0,18}(?:我可以|我会|请告诉我)|根据您(?:的要求|提供的)|"
    r"我(?:可以|将)为您|请根据(?:实际|具体)情况(?:自行)?(?:修改|填写|调整)|"
    r"本章自查|预估得分|内部评审意见|待客户提供|待外包方确认|"
    r"\ue200(?:cite|genui)|turn\d+(?:search|view)\d+", re.I
)
SOURCE_NOTE = re.compile(
    r"(?:会务手册|报名表|会议日程|团队介绍|演示脚本|旧标书|旧项目|申报材料).{0,65}(?:节选|摘录|截取|截图)"
    r"|(?:摘录|节选|截取|截图)(?:自|于|如下)|(?:日期|金额)按.{0,14}落款填写"
    r"|(?:以上|上述)为原计划列示的分工|合同第.{1,6}页列明.{0,50}盖章页"
)
PERSONNEL_TITLE = re.compile(
    r"^(?:[一二三四五六七八九十0-9.、()]+)?(?:拟派|项目|主要|拟投入)?人员"
    r"(?:证明材料|履历及岗位证明|履历表|简历表|岗位证明)"
)


def personnel_layout(root, issue):
    """只标记含图但未见文字表格的人员页候选。独立证件由人工判断。"""
    body = next((node for node in root if tag(node) == "body"), None)
    if body is None:
        return
    start, drawing, table = None, False, False
    for pos, node in enumerate(list(body) + [None], 1):
        kind = tag(node) if node is not None else ""
        title = False
        if kind == "p":
            label = compact("".join(x.text or "" for x in node.iter() if tag(x) == "t"))
            title = bool(len(label) <= 42 and PERSONNEL_TITLE.match(label) and "..." not in label
                         and not any(tag(x) in ("instrText", "fldSimple") for x in node.iter()))
        if start and (title or node is None or (kind == "p" and any(
                tag(x) == "pageBreakBefore" and all(v not in ("0", "false", "off") for v in x.attrib.values())
                for x in node.iter()))):
            if drawing and not table:
                issue("复核", f"word/document.xml 正文块{start}",
                      "人员材料含图且未识别到可编辑文字表格。核查是否以截图代写履历，独立证照依采购要求处理")
            start = None
        if title:
            start, drawing, table = pos, False, False
        if start and node is not None:
            drawing |= any(tag(x) in ("blip", "imagedata") for x in node.iter())
            if kind == "tbl":
                table |= any(tag(x) == "t" and (x.text or "").strip() for x in node.iter())


SALES = re.compile(
    r"数智赋能|智能化赋能|赋能.{0,14}(?:升级|提质|闭环)|"
    r"一站式.{0,12}(?:全链路|全方位)|全场景.{0,12}闭环|"
    r"全(?:流程|链路|周期|场景)[、，\s]+全(?:链路|过程|场景|角色|方位|周期)|"
    r"打造.{0,12}(?:新格局|新标杆|新生态)|行业领先|遥遥领先|重新定义.{0,10}未来"
)
MARKUP = re.compile(r"^\s*(?:#{1,6}\s|\x60{3}|\|\s*[-:]+\s*\|)|\*\*[^*\n]{1,80}\*\*")
PARTS = re.compile(r"word/(?:document|header\d*|footer\d*|comments\d*|footnotes|endnotes|styles)\.xml|docProps/[^/]+\.xml")
AUXILIARY = {"vanish", "webHidden", "specVanish", "ins", "del", "moveFrom", "moveTo",
             "rPrChange", "pPrChange", "tblPrChange", "commentRangeStart", "commentReference"}


def compact(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).casefold()


def tag(node):
    return node.tag.rsplit("}", 1)[-1]


def docx(path, issue):
    """返回 (定位, 文本, 是否仅查风险而不作正文比对)。"""
    with zipfile.ZipFile(path) as archive:
        names = [n for n in archive.namelist() if PARTS.fullmatch(n)]
        if "word/document.xml" not in names:
            raise ValueError("无正文")
        if sum(archive.getinfo(n).file_size for n in names) > 96 * 1024**2:
            raise ValueError("XML 过大")
        for name in names:
            root = ET.fromstring(archive.read(name))
            if name.startswith("docProps/"):
                yield name, " ".join(root.itertext()), True
                continue
            if name == "word/styles.xml":
                if any(tag(n) in AUXILIARY for n in root.iter()):
                    issue("复核", name, "样式含隐藏或修订标记，核对启用状态及适用段落")
                continue
            authors = {v for node in root.iter() for k, v in node.attrib.items()
                       if k.rsplit("}", 1)[-1] in {"author", "initials"}}
            if authors:
                yield name + " 批注或修订作者", " ".join(sorted(authors)), True
            comments = "comments" in name
            if comments:
                issue("复核", name, "存在批注部件，核对内容与批注人")
            for i, para in enumerate((p for p in root.iter() if tag(p) == "p"), 1):
                loc = f"{name} 第{i}段"
                flags = {tag(n) for n in para.iter()} & AUXILIARY
                if flags:
                    issue("复核", loc, "批注、修订或隐藏标记 " + " / ".join(sorted(flags)))
                # 包含表格单元格中的段落。同一段跨运行拼接，修订内容不计入正文复现。
                text = "".join(n.text or "" for n in para.iter() if tag(n) in {"t", "delText"})
                yield loc, text, comments or bool(flags)
                fields = " ".join(n.text or "" for n in para.iter() if tag(n) == "instrText")
                if fields:
                    yield loc + " 域代码", fields, True
            # 分列报价可能跨单元格，例如“折扣率 | 88%”。
            for i, row in enumerate((n for n in root.iter() if tag(n) == "tr"), 1):
                cells = ["".join(n.text or "" for n in cell.iter() if tag(n) in {"t", "delText"})
                         for cell in row if tag(cell) == "tc"]
                if len(cells) > 1:
                    yield f"{name} 表格行{i}", " | ".join(cells), True


def pdf(path, issue):
    try:
        from pypdf import PdfReader
    except ImportError:
        issue("未核", "PDF", "缺少可选 pypdf，未读文本层")
        return
    reader = PdfReader(str(path))
    if reader.is_encrypted:
        issue("未核", "PDF", "已加密，改用获准的可读副本")
        return
    if reader.metadata:
        yield "PDF 属性", " ".join(map(str, reader.metadata.values())), True
    for i, page in enumerate(reader.pages, 1):
        loc = f"PDF 物理页{i}"
        try:
            text = page.extract_text() or ""
        except Exception:
            issue("未核", loc, "本页文本提取失败")
            continue
        if not compact(text):
            issue("未核", loc, "无可提取文字，可能为空白或扫描页，需目检或 OCR")
        elif len(compact(text)) < 20 or "\ufffd" in text:
            issue("复核", loc, "文字稀少或有乱码，核查页面图像")
        yield loc, text, False


def flatten_json(obj):
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield key
            yield from flatten_json(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from flatten_json(value)
    elif obj is not None:
        yield str(obj)


def extract(path, issue):
    ext = path.suffix.lower()
    if ext == ".docx":
        yield from docx(path, issue)
        return
    if ext == ".pdf":
        yield from pdf(path, issue)
        return
    if ext not in {".md", ".markdown", ".txt", ".html", ".htm", ".json", ".csv", ".tsv"}:
        issue("未核", "文件", "格式不支持，另行复核")
        return
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = path.read_text(encoding="gb18030")
    if text.lstrip().startswith((TITLE, "# Bid Quality Check Report")):
        issue("排除", "文件", "已生成的预检报告")
        return
    if ext in {".html", ".htm"}:
        text = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", text)
        text = re.sub(r"(?i)</?(?:p|div|br|tr|li|h[1-6])\b[^>]*>", "\n", text)
        text = unescape(re.sub(r"<[^>]+>", "", text))
    elif ext == ".json":
        text = "\n".join(flatten_json(json.loads(text)))
    for i, line in enumerate(text.splitlines(), 1):
        yield f"{'解析' if ext in {'.html', '.htm', '.json'} else ''}行{i}", line, False


# 只在包、项和标签明确同现的行上提取冲突候选，不推断表头、组合或计时起点。
PACK = re.compile(r"(?:标包|采购包|合同包|包号|标段)[:|]?([a-z0-9.-]+|[一二三四五六七八九十]+)|"
                  r"第([a-z0-9.-]+|[一二三四五六七八九十]+)(?:包|标段)")
ITEM = re.compile(r"(?:序号|项号|清单编号|货物编号|产品编号|货物项)[:|]?([a-z0-9.-]+)")
CONFIG = re.compile(r"(?:配置|选配|工况|起算点|起算日|生效日|版本)[:|]?([^,。;|、]{1,48})")
LABELS = {
    "型号": re.compile(r"型号(?:为)?[:|]?([a-z0-9][a-z0-9.+/_-]{0,63})"),
    "数量": re.compile(r"数量(?:为)?[:|]?(\d{1,12}(?:\.\d{1,6})?)(套|台|组|件|个|项|架|处|人|份|批|块|辆|座)"),
    "质保": re.compile(r"(?:质保|保修)(?:期限|期)?(?:为)?[:|]?(\d{1,6})(个月|月|年|天|日)")
}
ATT_ID = r"附件[:：]?([一二三四五六七八九十百零〇]+|[0-9]{1,6}(?:[-.][0-9]{1,6})*|[a-z])(?![0-9a-z])"
REF = re.compile(r"(?:参见|详见|见|见本册|附于|详载于)" + ATT_ID + r"(?:[,、:]*第?(\d{1,6})页)?")
ATT = re.compile("^" + ATT_ID)


class CrossCheck:
    def __init__(self):
        self.fields = defaultdict(dict)
        self.refs = []
        self.attachments = defaultdict(set)
        self.pdf_pages = Counter()

    def tables(self, ident, root, issue):
        """仅拼接单层明示表头，空白、合并、修订、重复字段留给逐项核对。"""
        body = next((n for n in root if tag(n) == "body"), [])
        tags = {"包号": "标包", "标包": "标包", "采购包": "标包", "标段": "标包",
                "序号": "序号", "项号": "序号", "货物序号": "序号", "清单编号": "序号",
                "规格型号": "型号", "型号": "型号", "产品型号": "型号",
                "数量": "数量", "采购数量": "数量", "单位": "单位", "计量单位": "单位",
                "质保": "质保", "质保期": "质保", "保修期": "质保", "质保期限": "质保",
                "配置": "配置", "版本": "版本", "起算点": "起算点"}
        unsafe = AUXILIARY | {"vMerge", "gridSpan", "tbl"}

        def cells(row):
            return [compact("".join(t.text or "" for t in cell.iter() if tag(t) == "t"))
                    for cell in row if tag(cell) == "tc"]

        for k, table in enumerate((n for n in body if tag(n) == "tbl"), 1):
            loc = f"word/document.xml 表{k}"
            rows = [n for n in table if tag(n) == "tr"]
            if not rows:
                continue
            labels = [tags.get(value, "") for value in cells(rows[0])]
            if not {"标包", "序号"} <= set(labels) or not LABELS.keys() & set(labels):
                continue
            if (len(set(labels) - {""}) != len([v for v in labels if v])
                    or any(tag(n) in unsafe for n in table.iter() if n is not table)):
                issue("复核", loc, "重复表头、合并、嵌套或修订，逐项核查三册原表")
                continue
            for i, row in enumerate(rows[1:], 2):
                vals = cells(row)
                if len(vals) != len(labels):
                    continue
                data = {name: value for name, value in zip(labels, vals) if name and value}
                if "标包" not in data or "序号" not in data:
                    continue
                if "数量" in data and re.fullmatch(r"\d+(?:\.\d+)?", data["数量"]):
                    data["数量"] += data.get("单位", "")
                pairs = [v if a == "标包" and PACK.fullmatch(v) else a + ":" + v for a, v in data.items()]
                self.row(ident, f"{loc} 第{i}行", ",".join(pairs))

    def row(self, ident, loc, raw):
        m = ATT.match(compact(raw))
        if m and len(raw) <= 64 and not re.search(r"\.{3}|…", raw):
            self.attachments[m[1]].add(ident)
        for line in raw.splitlines():
            line = compact(line)
            for match in REF.finditer(line):
                self.refs.append((match[1], int(match[2] or 0), f"{ident} {loc}"))
            packs = [a or b for a, b in PACK.findall(line)]
            items = ITEM.findall(line)
            if len(packs) != 1 or len(items) != 1:
                continue
            scope = (packs[0], items[0], tuple(CONFIG.findall(line)))
            for field, pat in LABELS.items():
                hits = list(pat.finditer(line))
                if len(hits) != 1:
                    continue
                hit = hits[0]
                if line[hit.end():].startswith(("以上", "以下", "以内", "至", "~", "或")):
                    continue
                value = hit[1]
                if field == "数量":
                    value = (Decimal(value), hit[2])
                if field == "质保":
                    value = ((int(value), "日") if hit[2] in ("日", "天") else
                             (int(value) * (12 if hit[2] == "年" else 1), "月"))
                self.fields[scope, field].setdefault(value, f"{ident} {loc}")

    def finish(self, record):
        for (_, field), positions in self.fields.items():
            if len(positions) > 1:
                record("复核", " ↔ ".join(positions.values()),
                       f"同包同项{field}疑似冲突，核实配置、单位、起算条件和签认值")
        for number, page, location in self.refs:
            ids = self.attachments[number]
            if not ids:
                record("复核", location, "附件引用未定位，核对是否缺件、错号、错册或图像附件")
            elif len(ids) > 1:
                record("复核", location, "同号附件有多个候选，核对范围和版本")
            elif page:
                target = next(iter(ids))
                limit = self.pdf_pages[target]
                if not limit:
                    record("复核", location, f"附件候选为{target}，按终稿实排核页码")
                elif page > limit:
                    record("复核", location, f"附件引用页码超出{target}所读 PDF 页数，核对印刷页与物理页")


def main():
    parser = argparse.ArgumentParser(description="本地投标文本预检，不作合规判定。")
    parser.add_argument("--workspace", required=True, type=Path, help="工作区或单份响应文件")
    parser.add_argument("--requirements", type=Path, help="逐条台账文件或目录，默认工作区的 01_requirements")
    parser.add_argument("--proposal", type=Path, help="建议指定本次响应单册或仅含当前版的目录")
    parser.add_argument("--out", type=Path, help="新报告路径，拒绝覆盖已有文件，默认标准输出")
    parser.add_argument("--blind-term", action="append", default=[], help="指定一个身份词，可重复传入")
    parser.add_argument("--no-price", action="store_true", help="仅在禁止报价的分册启用金额与费率提示")
    args = parser.parse_args()
    proposal = (args.proposal or args.workspace).resolve()
    requirements = (args.requirements or args.workspace / "01_requirements").resolve()
    terms = [compact(t) for t in args.blind_term]
    if "" in terms:
        parser.error("身份词不能为空")
    if args.out and (args.out.exists() or args.out.is_symlink()):
        parser.error("输出路径已有文件，拒绝覆盖，请指定新路径")
    findings = []
    counts = Counter()
    lines, locations, ledger = [], [], []
    style_hits = []
    file_list = []
    source_sizes = {}
    cross = CrossCheck()

    def record(level, loc, message):
        counts[level] += 1
        findings.append(f"- **{level}** {loc}　{message}")

    def scan(root, is_req):
        kind = "需求" if is_req else "响应"
        if not root.exists():
            record("未核" if not is_req or args.requirements else "复核", kind, "未找到输入，无法执行该项")
            return
        paths = [root] if root.is_file() else sorted(root.rglob("*"))
        for path in paths:
            if not path.is_file():
                continue
            rel = path.relative_to(root) if path != root else Path(path.name)
            # 仅输出定位，不回显原文或匹配词。报告勿放入投标文件。
            label = re.sub(r"\d(?:[- .]?\d){5,}[Xx]?", "[数字已隐去]", str(rel))
            if any(term in compact(str(rel)) for term in terms):
                label = "[身份词已隐去]" + path.suffix
            label = re.sub(r"[\r\n<>\x60]", "_", label)
            ident = f"{kind}{len(file_list)+1}"
            file_list.append(f"- {ident}　{label}")

            def issue(level, loc, message):
                record(level, f"{ident} {loc}", message)

            if path.is_symlink() or any(part.startswith((".", "~$")) for part in rel.parts):
                issue("排除", "文件", "隐藏项、临时文件或链接")
                continue
            if not is_req and (path == requirements or requirements in path.parents or
                               (root.is_dir() and any(SOURCE.search(Path(s).stem) for s in rel.parts))):
                issue("排除", "文件", "疑似需求、模板或内部资料，若为响应请单独指定文件")
                continue
            if not is_req and terms and any(term in compact(str(rel)) for term in terms):
                issue("复核", "文件名", "命中指定身份词")
            readable = False
            start = len(findings)
            try:
                size = path.stat().st_size
                if is_req:
                    source_sizes.setdefault(size, []).append(path)
                elif size and any(filecmp.cmp(path, src, shallow=False) for src in source_sizes.get(size, [])):
                    issue("排除", "文件", "与需求输入逐字节相同，单独核实是否误用原件")
                    continue
                if not is_req and path.suffix.lower() == ".docx":
                    with zipfile.ZipFile(path) as pkg:
                        if pkg.getinfo("word/document.xml").file_size <= 96 * 1024**2:
                            document = ET.fromstring(pkg.read("word/document.xml"))
                            personnel_layout(document, issue)
                            cross.tables(ident, document, issue)
                            del document
                if not is_req:
                    m = ATT.match(compact(path.stem))
                    if m:
                        cross.attachments[m[1]].add(ident)
                for loc, text, aux in extract(path, issue):
                    if not is_req and loc.startswith("PDF 物理页"):
                        cross.pdf_pages[ident] = int(loc.split("页")[-1])
                    key = compact(text)
                    if not key:
                        continue
                    if not aux:
                        readable = True
                    if is_req:
                        if not aux:
                            for j, item in enumerate(re.split(r"[\n。；;]", text), 1):
                                k = compact(item)
                                if k and re.search(r"\w", k):
                                    ledger.append((f"{ident} {loc} 第{j}项", k))
                        continue
                    if not aux and (not loc.startswith("word/") or loc.startswith("word/document.xml")):
                        cross.row(ident, loc, text)
                    if not aux and SOURCE_NOTE.search(key):
                        issue("复核", loc, "疑似资料摘录或编制说明。核对是否应改写为正式内容，保留规定原文与必要索引")
                    if PENDING.search(text) or PENDING.search(key):
                        issue("待处理", loc, "疑似占位或未决标记，核对是否为固定原文")
                    if any(term in key for term in terms):
                        issue("复核", loc, "命中指定身份词")
                    if args.no_price and PRICE.search(unicodedata.normalize("NFKC", text)):
                        issue("复核", loc, "疑似金额、费率或报价表述，区分报价与项目原文")
                    if not aux:
                        if NEGATIVE.search(key):
                            issue("复核", loc, "存在否定或偏离字样，辨别引文和实际响应")
                        if CHAT.search(text):
                            issue("待处理", loc, "疑似对话或内部编制提示，回看原文，正式自写内容须清理")
                        if SALES.search(text):
                            issue("建议", loc, "疑似宣传或口号，按事实、执行动作和验收记录改写自拟文字")
                        if path.suffix.lower() in {".docx", ".pdf"} and MARKUP.search(text):
                            issue("复核", loc, "疑似未渲染的标记语法，检查成稿版面")
                        if STYLE.search(text):
                            style_hits.append(f"{ident} {loc}")
                        lines.append(key)
                        locations.append(f"{ident} {loc}")
            except Exception as exc:
                issue("未核", "文件", f"提取异常（{type(exc).__name__}），不可依赖局部结果")
            if not readable and len(findings) == start:
                issue("未核", "文件", "未读到可比对正文")
            if readable:
                counts[kind] += 1

    scan(requirements, True)
    scan(proposal, False)
    cross.finish(record)
    if proposal.is_dir() and not args.proposal:
        record("复核", "目录", "按工作区扫描，可能混入旧稿或原件，请核对范围或用 --proposal 指定当前版")
    if not lines:
        record("未核", "响应", "没有可比对正文，检查所选文件、格式和排除清单")
    if not ledger and requirements.exists():
        record("未核", "需求", "没有可比对条目")
    # 仅按同一文件中的长段定位，固定原文和跨表重复由人工判断。
    seen = {}
    for key, loc in zip(lines, locations):
        if len(key) >= 60:
            first = seen.setdefault((loc.split(" ", 1)[0], key), loc)
            if first != loc:
                record("建议", loc, f"较长内容重复，首见 {first}。核实是否为规定原文或必填项")
    if len(style_hits) >= 3:
        record("建议", "、".join(style_hits[:8]), f"共 {len(style_hits)} 处可能有重复套话，抽查具体执行人、记录和验收依据")

    matches = []
    if ledger and lines:
        corpus = "\n".join(lines)
        offsets, pos = [], 0
        for line in lines:
            offsets.append(pos)
            pos += len(line) + 1
        for loc, key in ledger:
            # 不删除“不得”“不支持”、数值或比较符，不以词频或原文命中推断满足。
            pos = corpus.find(key)
            result = ("仅文字复现，首次见 " + locations[bisect_right(offsets, pos)-1]
                      if pos >= 0 else "未逐字复现，核对改写、实测值或漏项")
            matches.append(f"- {loc}　{result}")

    report = [
        TITLE, "",
        "本报告仅供内部复核，不判定有效性、评分、实质响应或可提交性。无提示也不代表通过。",
        f"已提取响应 {counts['响应']} 份，需求 {counts['需求']} 份，需求文本片段 {len(ledger)} 个，实际比对 {len(matches)} 个。",
        f"建议 {counts['建议']}，待处理 {counts['待处理']}，未核 {counts['未核']}，复核 {counts['复核']}，排除 {counts['排除']}。",
        f"指定身份词 {len(terms)} 个，禁价提示{'已启用' if args.no_price else '未启用'}。",
        "", "## 输入范围", *file_list,
        "", "## 定位与待办", *findings,
        "", "## 需求文本定位",
        "按行、句号和分号拆分，表头等也可能入列。仅作字符检索，逐条回看原文、响应、偏离和证明页。"
        "原文复制、否定句中包含原文都可能命中。未复现不等于漏项。", *matches,
        "", "## 仍须人工核对",
        "- 核对所列输入、排除项、文件实际版本和分册。指定当前版单册重跑可避免其他版本干扰。",
        "- DOCX 段号按对应 XML 顺序含表格段落，不是页码。PDF 只查文字层，图像、扫描、印章和混排页需另核。",
        "- 身份词与报价仅做提示，可能漏掉图片、跨段文字、纯数字单元格、特殊域、元数据或附件。",
        "- 同段带标注字段、简单表格同包同项、编号附件只作线索。跨行、复杂表、缺册、适用配置和评审可见范围另用 evidence_check.py 或手工核查。",
        "- 复核资格、签署权限、参数与条件、证据、报价计算、时间、格式、加密、上传及回执。", ""
    ]
    output = "\n".join(report)
    if args.out:
        try:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8") as f:
                f.write(output)
        except OSError:
            parser.error("无法创建新报告，请检查输出路径及权限")
    else:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        sys.stdout.write(output)
    return 2 if counts["未核"] or counts["待处理"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
