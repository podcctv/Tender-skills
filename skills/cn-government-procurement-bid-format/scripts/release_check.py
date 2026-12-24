"""Check actual submission files, PDF anchors and timed demonstration evidence locally."""
import argparse
import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as ET


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def fields(obj, required, optional=""):
    require(isinstance(obj, dict), "应为对象")
    missed = set(required.split()) - obj.keys()
    extra = obj.keys() - set((required + " " + optional).split())
    require(not missed and not extra, f"缺少字段 {sorted(missed)} 或未知字段 {sorted(extra)}")


def nonblank(v):
    require(isinstance(v, str) and v.strip() and "\x00" not in v, "字符串不得为空")
    return v


def number(v, integer=False, zero=False):
    require(type(v) in ((int,) if integer else (float, int)) and math.isfinite(v)
            and (v >= 0 if zero else v > 0), "无效的数值、页序或时长")
    return v


def array(v, needed=False):
    require(isinstance(v, list) and (not needed or len(v)), "需要有效数组")
    return v


def clean_name(v):
    v = nonblank(v)
    require(not any(p in ("", ".", "..") for p in v.split("/")) and ":" not in v
            and "\\" not in v, "请用目录内相对路径和正斜杠")
    return v


def local(root, name):
    p = root
    for part in clean_name(name).split("/"):
        p = p / part
        require(not p.is_symlink(), "不读取符号链接")
    return p


def normalized(t):
    return "".join(unicodedata.normalize("NFKC", t).split())


def digest(p):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def pdf_text(p):
    try:
        from pypdf import PdfReader
        reader = PdfReader(p)
        return [normalized(page.extract_text() or "") for page in reader.pages]
    except ImportError:
        import fitz
        with fitz.open(p) as pdf:
            if pdf.needs_pass:
                raise ValueError("加密文件")
            return [normalized(page.get_text()) for page in pdf]


def audit_pdf(p, spec, base, flag, report):
    for a in spec.get("anchors", []):
        fields(a, "page text")
        number(a["page"], True)
        nonblank(a["text"])
    sources = [("送检", p)]
    if "preview" in spec:
        sources.append(("预览", local(base, spec["preview"])))
    for name, file in sources:
        if not file.is_file():
            flag(name + "文件缺失")
            continue
        if name == "预览" and file.samefile(p):
            flag("预览与送检为同一文件，未作独立对照")
        try:
            pages = pdf_text(file)
        except Exception as e:
            flag(f"{name} PDF 未核，请检查解析依赖、文件或加密情况 ({type(e).__name__})")
            continue
        report[name + "页数"] = len(pages)
        if not pages:
            flag(name + "无页面")
        if "pages" in spec and len(pages) != number(spec["pages"], True):
            flag(name + "总页数与记录不同")
        if name == "预览" and report.get("送检页数") != len(pages):
            flag("预览页数变化或缺少基准，重核手填索引与限页")
        unread = [i for i, t in enumerate(pages, 1) if not t.strip("0123456789/-—")]
        if unread:
            report[name + "无正文文字页"] = unread
            flag(name + "含无可检索正文的页面，目检空页、扫描件或图纸")
        if any("未找到引用源" in t or "未定义书签" in t or
               "referencesourcenotfound" in t.lower() for t in pages):
            flag(name + "可能存在断开的交叉引用")
        for i, a in enumerate(spec.get("anchors", []), 1):
            n = a["page"]
            key = normalized(a["text"])
            found = [j for j, line in enumerate(pages, 1) if key in line]
            report.setdefault(name + "定位", []).append({"序": i, "应在": n, "候选页": found})
            if n not in found:
                flag(f"{name}第 {i} 个索引未在物理页 {n} 命中，候选页 {found}")
            elif len(found) != 1:
                flag(f"{name}第 {i} 个索引多处命中，请核实目录与实际正文")


def audit_word(p, flag):
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    try:
        with zipfile.ZipFile(p) as f:
            if "word/document.xml" not in f.namelist():
                flag("缺少 Word 主文档")
            for n in f.namelist():
                if n.startswith("word/") and n.endswith(".xml"):
                    if f.getinfo(n).file_size > 32 * 1024**2:
                        flag(n + " 过大，内容未核")
                        continue
                    root = ET.fromstring(f.read(n))
                    if any(t.tag in {ns + a for a in ("ins", "del", "moveFrom", "moveTo", "comment")}
                           for t in root.iter()):
                        flag(n + " 有批注或修订痕迹")
                    if any(t.get(ns+"val", "1") not in ("0", "false", "off")
                           for t in root.iter(ns + "vanish")):
                        flag(n + " 有隐藏文字设置")
    except (OSError, RuntimeError, ET.ParseError, zipfile.BadZipFile, KeyError):
        flag("Word 结构未核，检查文件或加密情况")


def probe(p, flag):
    tool = shutil.which("ffprobe")
    if not tool:
        flag("未安装 ffprobe，未核视频轨道和实测时长")
        return None
    try:
        args = [tool, "-v", "error", "-protocol_whitelist", "file",
                "-format_whitelist", "mov,matroska,avi,asf,flv,mpegts,mpeg",
                "-show_entries", "format=duration:stream=codec_type,duration:stream_disposition=attached_pic",
                "-of", "json", str(p.resolve())]
        r = subprocess.run(args, capture_output=True, timeout=45, check=True)
        data = json.loads(r.stdout)
        videos = [s for s in data["streams"] if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")]
        if not videos:
            flag("未发现可播放视频轨道")
            return None
        length = number(float(data["format"]["duration"]))
        return length, max((number(float(s["duration"])) for s in videos
                           if s.get("duration") not in (None, "N/A")), default=length)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        flag("无法检测视频时长或格式，需人工回放核实")
        return None


def inspect_demo(p, spec, flag, report):
    fields(spec, "required method", "segments member allowed_methods max_seconds playback prerequisites factors base_score")
    # An illustration only. Never infer a disqualification, full score or zero.
    conditions = spec.get("prerequisites", {})
    require(isinstance(conditions, dict), "prerequisites 须按前提逐项登记")
    for key, state in conditions.items():
        require(state is None or type(state) is bool, "前提须为布尔值或 null")
        if not state:
            flag("整项前提" + ("未核 " if state is None else "未满足 ") + nonblank(key))
    selected = nonblank(spec["method"])
    if "factors" in spec:
        factors = spec["factors"]
        require(isinstance(factors, dict) and factors, "须按原评分表登记演示方式和系数")
        for mode, ratio in factors.items():
            require(nonblank(mode) and number(ratio, zero=True) <= 1, "折算系数须在 0 到 1 之间")
        if selected not in factors:
            flag("演示方式无对应折算系数")
        else:
            report["方式系数"] = factors[selected]
    if "base_score" in spec:
        require("factors" in spec, "试算需提供方式系数")
        number(spec["base_score"], zero=True)
    if "allowed_methods" in spec and selected not in [
            nonblank(m) for m in array(spec["allowed_methods"], True)]:
        flag("申报的演示方式不在本项目清单内，复核资格或折算")
    if "playback" in spec:
        require(isinstance(spec["playback"], bool), "playback 须为布尔值")
    if not spec.get("playback"):
        flag("缺少人工解压回放确认")
    required = [nonblank(k) for k in array(spec["required"], True)]
    require(len(set(required)) == len(required), "重复的演示项")
    seen = set()
    spans = array(spec.get("segments", []))
    for seg in spans:
        fields(seg, "id start end action expect")
        ident = nonblank(seg["id"])
        seen.add(ident)
        nonblank(seg["action"])
        nonblank(seg["expect"])
        require(number(seg["start"], zero=True) < number(seg["end"]), "时间码顺序错误")
    if set(required) - seen:
        flag("缺演示时间码 " + "、".join(sorted(set(required) - seen)))
    if seen - set(required):
        flag("出现未登记的演示项")
    if "max_seconds" in spec:
        number(spec["max_seconds"])
    if not p.is_file():
        flag("演示实件缺失，成员、视频轨道、实测时长及回放未核")
        return
    if p.suffix.lower() == ".zip":
        if not spec.get("member"):
            flag("未指定 ZIP 内演示成员，轨道与时长未核")
            return
        member = clean_name(spec["member"])
        try:
            with zipfile.ZipFile(p) as z, tempfile.TemporaryDirectory() as td:
                names = [f.filename for f in z.infolist() if not f.is_dir()]
                if names.count(member) != 1:
                    flag("演示文件缺失或同名重复")
                    return
                if len(names) > 1:
                    flag("演示压缩包另有文件，其他成员和总时长未核")
                item = z.getinfo(member)
                if item.file_size > 2 * 1024**3 or item.flag_bits & 1:
                    flag("演示成员加密或超过本机预检容量，需另行检查")
                    return
                movie = Path(td) / "video.bin"
                with z.open(item) as src, movie.open("xb") as dest:
                    shutil.copyfileobj(src, dest)
                timing = probe(movie, flag)
        except (OSError, RuntimeError, zipfile.BadZipFile, EOFError):
            flag("演示压缩文件不可读或校验出错")
            return
    else:
        require("member" not in spec, "只有 ZIP 支持 member")
        timing = probe(p, flag)
    if timing:
        total, video = timing
        report["实测秒数"] = total
        if "max_seconds" in spec and max(total, video) > spec["max_seconds"]:
            flag("演示超过规定时长")
        for seg in spans:
            if seg["end"] > min(total, video):
                flag(seg["id"] + " 时间码超出视频时长")


def run(data, root, base):
    fields(data, "files", "max_total_bytes")
    require(root.is_dir(), "送检目录不存在")
    specs = array(data["files"], True)
    issues, reports, used = [], [], set()
    total = 0
    for spec in specs:
        fields(spec, "file slot", "sha256 max_bytes pages anchors preview demo")
        name, slot = clean_name(spec["file"]), nonblank(spec["slot"])
        require(name not in used, "同一文件重复列入，请按提交槽位分目录")
        used.add(name)
        p = local(root, name)
        def flag(reason):
            issues.append({"file": name, "slot": slot, "复核": reason})
        if not p.is_file():
            flag("清单文件缺失")
            if "demo" in spec:
                inspect_demo(p, spec["demo"], flag, {})
            continue
        size = p.stat().st_size
        total += size
        item = {"file": name, "slot": slot, "bytes": size, "sha256": digest(p)}
        reports.append(item)
        if not size:
            flag("文件为空")
        if "max_bytes" in spec and size > number(spec["max_bytes"], True):
            flag("单件容量超限")
        if "sha256" in spec:
            val = nonblank(spec["sha256"]).lower()
            require(len(val)==64 and all(c in "0123456789abcdef" for c in val), "校验值格式错误")
            if val != item["sha256"]:
                flag("与冻结版本不一致，重核关联内容和签章")
        if p.suffix.lower() == ".docx":
            audit_word(p, flag)
        if {"anchors", "pages", "preview"} & spec.keys():
            require(p.suffix.lower() == ".pdf", "物理页核对只接受实际 PDF")
        if p.suffix.lower() == ".pdf":
            array(spec.get("anchors", []))
            audit_pdf(p, spec, base, flag, item)
        if "demo" in spec:
            demo = spec["demo"]
            inspect_demo(p, demo, flag, item)
            if "base_score" in demo:
                if any(i.get("file") == name for i in issues):
                    flag("该演示件仍有待核项，暂不折算")
                elif "方式系数" in item and "实测秒数" in item:
                    item["折算试算"] = str(Decimal(str(demo["base_score"])) * Decimal(str(item["方式系数"])))
    for p in sorted(root.rglob("*")):
        if p.is_symlink() or (p.is_file() and p.relative_to(root).as_posix() not in used):
            issues.append({"file": p.relative_to(root).as_posix(), "复核": "未列文件或链接，检查错版及内部件"})
    if "max_total_bytes" in data and total > number(data["max_total_bytes"], True):
        issues.append({"复核": "清单内文件总容量超限"})
    return {"清单文件数": len(specs), "实查": reports, "已找到清单文件字节": total,
            "问题": issues, "边界": "仅本地文件及提供的页码和时间码。复核表意、图像、签章、平台预览、演示内容与实际回执。"}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("manifest", type=Path)
    cli.add_argument("--root", required=True, type=Path)
    args = cli.parse_args()
    try:
        data = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
        result = run(data, args.root.resolve(), args.manifest.resolve().parent)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(bool(result["问题"]))
    except (OSError, ValueError, OverflowError, TypeError) as e:
        print(f"清单或文件错误：{e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
