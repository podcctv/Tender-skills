"""按项目、包和版本作分章交接。只读材料，记录时另存一个新计划。"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

from bid_quality_check import extract
from source_library import run as inspect_library


def need(value, why):
    if not value:
        raise ValueError(why)


def check(obj, required, optional=""):
    keys = set(required.split())
    need(isinstance(obj, dict) and keys <= obj.keys() <= keys | set(optional.split()),
         "字段有误，请核 " + required)


def text(value):
    need(isinstance(value, str) and value.strip() and value == value.strip(), "需要非空且无首尾空格的文字")
    return value


def distinct(values):
    need(isinstance(values, list) and len(set(map(text, values))) == len(values), "清单须为无重复的字符串数组")
    return values


def index(rows):
    need(isinstance(rows, list), "应为数组")
    out = {}
    for row in rows:
        key = text(row["id"])
        need(key not in out, "重复编号 " + key)
        out[key] = row
    return out


def load(path):
    def pairs(items):
        obj = dict(items)
        need(len(items) == len(obj), "JSON 字段重复")
        return obj
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=pairs)


def signature(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def file_hash(path):
    if not path.is_file() or not path.stat().st_size:
        return None
    h = hashlib.sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda: src.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def compact(s):
    return "".join(unicodedata.normalize("NFKC", s).split())


def local(root, name):
    path = root
    for part in text(name).split("/"):
        need(part not in ("", ".", "..") and ":" not in part and "\\" not in part, "使用目录内正斜杠相对路径")
        path = path / part
        need(not path.is_symlink(), "不可使用符号链接")
    return path


def outline(data, root):
    check(data, "project package baseline requirements chapters", "records previous legacy")
    patterns = data.get("legacy", {})
    need(isinstance(patterns, dict), "旧项目特征须用代号和文字")
    for code, phrase in patterns.items():
        need(re.fullmatch(r"[A-Za-z0-9._-]{1,40}", code), "旧资料请用匿名编号")
        text(phrase)
    items = data["requirements"]
    need(isinstance(items, dict) and items, "请从原文登记应覆盖的要求")
    for key, desc in items.items():
        text(key)
        text(desc)
    chapters = index(data["chapters"])
    need(chapters, "请登记章节")
    records = data.get("records", {})
    need(isinstance(records, dict) and records.keys() <= chapters.keys(), "记录中含已取消的章节，先归档旧版")
    claims, files = {}, set()
    for key, ch in chapters.items():
        check(ch, "id title file owner answers needs", "after inputs")
        text(ch["title"])
        text(ch["owner"])
        distinct(ch["needs"])
        distinct(ch.get("inputs", []))
        path = local(root, ch["file"])
        need(path.suffix.lower() in (".txt", ".md", ".docx"), "分章工作稿只支持 DOCX、TXT 和 MD")
        token = unicodedata.normalize("NFC", str(path)).casefold()
        need(token not in files, "两项写入同一工作稿，请拆分写入位置")
        files.add(token)
        answers = ch["answers"]
        need(isinstance(answers, dict) and answers, "每章至少对应一项独立要求")
        for rid, fields in answers.items():
            need(rid in items and rid not in claims, "未知或重复主答 " + rid)
            claims[rid] = key
            need(isinstance(fields, dict) and set(fields) in (
                {"condition", "workload", "verify", "failure"}, {"fixed"}), "原表用 fixed，方案分列条件、工作量、验证和异常")
            for phrase in fields.values():
                if phrase is not None:
                    text(phrase)
    levels, left = [], set(chapters)
    for ch in chapters.values():
        need(set(distinct(ch.get("after", []))) <= chapters.keys(), "未知前置章节")
    while left:
        wave = [key for key, ch in chapters.items() if key in left and not left.intersection(ch.get("after", []))]
        need(wave, "章节前置关系存在循环")
        levels.append(wave)
        left.difference_update(wave)
    return chapters, levels, sorted(items.keys() - claims.keys())


def lookup(library, name):
    if not library:
        return None
    matches, sources = library
    hit = matches.get(name)
    if not hit or hit["issues"] != [] or len(distinct(hit["candidates"])) != 1:
        return None
    row = sources.get(hit["candidates"][0])
    if (not row or row["type"] not in ("enterprise", "product") or row["issues"] != []
            or not re.fullmatch("[a-f0-9]{64}", row.get("sha256", ""))):
        return None
    return [row["id"], row["version"], row["sha256"], hit["scope"]]


def locate(path, answers, issues, patterns):
    rows, exact = [], {}
    if path.is_file():
        try:
            for loc, body, aux in extract(path, lambda *a: None):
                if not aux:
                    rows.append((loc, compact(body)))
                    exact.setdefault(body, []).append(loc)
        except Exception:
            issues.append("工作稿解析失败，核原件")
    for code, value in patterns.items():
        hits = [loc for loc, body in rows if compact(value).casefold() in body.casefold()]
        if hits:
            issues.append("疑似历史内容 " + code + " " + "、".join(hits[:4]))
    positions = {}
    for rid, targets in answers.items():
        positions[rid] = {}
        for field, phrase in targets.items():
            normalized = compact(phrase or "")
            if normalized in ("", "待核", "待填写", "待补", "待确认", "同上", "满足", "详见附件", "略"):
                issues.append(rid + " 未明确 " + field)
                continue
            # Do not match a numerical anchor inside a different quantity.
            pattern = (r"(?<![0-9.])" if normalized[0].isdigit() else "") + re.escape(normalized)
            if normalized[-1].isdigit():
                pattern += r"(?![0-9.])"
            hits = [loc for loc, body in rows if re.search(pattern, body)]
            if field == "fixed":
                hits = exact.get(phrase, [])
            positions[rid][field] = hits[:4]
            if not hits:
                issues.append(rid + " 正文未定位 " + field)
        if len(set(compact(x or "") for x in targets.values())) != len(targets):
            issues.append(rid + " 重复使用同一文字，请分别核对判据")
    return positions

def run(data, root, impact=None, catalog=None, record=None, impact_root=None):
    context = {k: text(data[k]) for k in ("project", "package", "baseline")}
    chapters, waves, missing = outline(data, root)
    for auxiliary in (catalog, impact):
        if auxiliary is not None:
            need(all(auxiliary[k] == v for k, v in context.items()), "辅助报告不属于本项目、本包或本版")
    library = None if catalog is None else (index(catalog["matches"]), index(catalog["index"]))
    if "previous" in data:
        need(impact is not None and impact["previous"] == text(data["previous"]), "换版计划须附对应的 --impact 报告")
    if impact is not None:
        impacted = set(distinct(impact["impacted"]))
        reopen = set(distinct(impact["reopen"]))
        need(reopen <= impacted and isinstance(impact["issues"], list), "变更报告不完整")
        text(impact["previous"])
        observed = {}
        for item in impact["tasks"]:
            for name, recorded in item["files"].items():
                if name not in observed:
                    observed[name] = file_hash(local(impact_root or root, name))
                need(observed[name] == recorded, "补遗关联文件已变化，请重新核对变更并刷新影响报告")
    if record:
        cid, by, _, note = record
        need(cid in chapters and text(by) == chapters[cid]["owner"], "核实唯一主笔和章号")
        text(note)
    results, signatures, digests = {}, {}, {}
    pending, ready = [], []
    for wave in waves:
        for key in wave:
            ch = chapters[key]
            path = local(root, ch["file"])
            draft = file_hash(path)
            issues = []
            if not draft:
                issues.append("未见非空工作稿")
            materials = {}
            for name in ch.get("inputs", []):
                material = local(root, name)
                if material not in digests:
                    digests[material] = file_hash(material)
                materials[name] = digests[material]
                if not materials[name]:
                    issues.append("缺少所列输入 " + name)
            depends = ch.get("after", [])
            blocked = [k for k in depends if results[k]["state"] != "ready"]
            missing_proofs = []
            proofs = {}
            for name in ch["needs"]:
                proofs[name] = lookup(library, name)
                if not proofs[name]:
                    missing_proofs.append(name)
            if missing_proofs:
                issues.append("缺证或适用性待核 " + "、".join(missing_proofs))
            positions = locate(path, ch["answers"], issues, data.get("legacy", {}))
            basis = {rid: data["requirements"][rid] for rid in ch["answers"]}
            sig = signature([data["project"], data["package"], ch, basis, draft, materials,
                             proofs, {k: signatures[k] for k in depends}])
            signatures[key] = sig
            if blocked:
                issues.append("依赖章节待交接 " + "、".join(blocked))
            if record and key == cid:
                _, by, state, note = record
                need(draft, "检查点必须对应实际工作稿")
                need(state != "ready" or not issues, "交接条件未齐，请先记录 writing，或补齐 " + "、".join(issues))
                data.setdefault("records", {})[key] = {
                    "state": state, "by": by, "note": note, "signature": sig, "baseline": data["baseline"]}
            rec = data.get("records", {}).get(key)
            state, note = "new", None
            if not rec and draft:
                state = "unrecorded"
            if rec is not None:
                check(rec, "state by note signature baseline")
                state, note = rec["state"], text(rec["note"])
                need(state in ("writing", "ready"), "进度值不正确")
                old = text(rec["baseline"])
                carry = (impact is not None and impact["previous"] == old and key not in impacted
                         and not impact["unmapped"] and not set(ch["answers"]).intersection(impact["changes"]))
                if rec["signature"] != sig or rec["by"] != ch["owner"] or (old != data["baseline"] and not carry):
                    issues.append("工作稿、依据、分工或版本已变，复查旧记录")
                    state = "reopen"
                    if rec["by"] != ch["owner"]:
                        note = None
            if impact is not None and key in reopen:
                issues.append("补遗关联待复验")
                state = "reopen"
            if issues and state == "ready":
                state = "reopen"
            results[key] = {"id": key, "owner": ch["owner"], "file": ch["file"], "state": state,
                            "last_note": note, "blocked_by": blocked, "locations": positions,
                            "missing_proof": missing_proofs, "issues": issues}
            if state == "ready":
                ready.append(key)
            elif not blocked:
                pending.append(key)
    amendment = bool(impact is not None and (impact["issues"] or impact["reopen"] or impact["unmapped"]))
    response = dict(context, waves=waves, unassigned=missing, next=pending, ready=ready,
                    amendment_pending=amendment, chapters=[results[k] for k in chapters],
                    scope="ready 仅表示分章交接。定位不判语义、证据效力、授权或可提交性。")
    return response, bool(missing or amendment or len(ready) != len(chapters))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--library", type=Path, help="本项目证据需求清单，使用原始输入而非旧检查报告")
    parser.add_argument("--library-root", type=Path, help="实际私有库目录")
    parser.add_argument("--catalog", type=Path, help="独立保存的 sources 数组")
    parser.add_argument("--impact", type=Path, help="本包本版变更复查报告")
    parser.add_argument("--impact-root", type=Path, help="补遗核查实件目录，默认同 --root")
    parser.add_argument("--packet", help="只显示指定主笔的单章任务")
    parser.add_argument("--checkpoint", help="要记录进度的章号")
    parser.add_argument("--by")
    parser.add_argument("--state", choices=("writing", "ready"))
    parser.add_argument("--note")
    parser.add_argument("--save-as", type=Path)
    args = parser.parse_args()
    try:
        root = args.root.resolve(strict=True)
        need(root.is_dir(), "工作目录不存在")
        data = load(args.plan)
        fields = [args.checkpoint, args.by, args.state, args.note, args.save_as]
        record = None
        if any(v is not None for v in fields):
            need(all(fields) and not args.packet and args.save_as.suffix == ".json",
                 "记录须同时提供 --checkpoint --by --state --note --save-as 新计划.json")
            record = fields[:4]
        need(bool(args.library) == bool(args.library_root) and (not args.catalog or args.library),
             "--library 须配套 --library-root")
        catalog = None
        if args.library:
            manifest = load(args.library)
            if args.catalog:
                need("sources" not in manifest, "材料库重复指定")
                manifest["sources"] = load(args.catalog)
            catalog = inspect_library(manifest, args.library_root)
        need(not args.impact_root or (args.impact and args.impact_root.is_dir()
             and not args.impact_root.is_symlink()), "指定有效的补遗报告与成稿目录")
        report, pending = run(data, root, load(args.impact) if args.impact else None,
                              catalog, record, args.impact_root)
        if args.packet is not None:
            ch = index(data["chapters"])[args.packet]
            status = index(report["chapters"])[args.packet]
            uncertain = report["amendment_pending"]
            report = {k: data[k] for k in ("project", "package", "baseline")}
            report.update(chapter=ch, status=status, amendment_pending=uncertain,
                          requirements={k: data["requirements"][k] for k in ch["answers"]})
            pending = status["state"] != "ready"
        if record:
            with args.save_as.open("x", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.write("\n")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return int(pending)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError) as exc:
        parser.error("无法处理计划或关联文件 " + str(exc))


if __name__ == "__main__":
    sys.exit(main())
