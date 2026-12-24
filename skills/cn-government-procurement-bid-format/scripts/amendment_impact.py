"""按项目、包和两个版本，检查原条款变更及依赖任务。仅输出内部复查记录。"""
import argparse
from collections import deque
import hashlib
import json
from pathlib import Path
import sys


def require(ok, why):
    if not ok:
        raise ValueError(why)


def label(v):
    require(isinstance(v, str) and v and v.strip() == v, "必须为非空字符串，首尾不能有空白")
    return v


def fields(obj, required, optional=""):
    require(isinstance(obj, dict) and not set(required.split()) - obj.keys()
            and not obj.keys() - set((required + " " + optional).split()), "字段缺失或未知")
    for k in required.split():
        if k not in ("packages", "old", "new", "tasks", "ids"):
            label(obj[k])


def unique(d):
    require(isinstance(d, list), "需填写编号数组")
    require(len({label(v) for v in d}) == len(d), "编号重复")
    return d


def rows(data, required, optional=""):
    require(isinstance(data, list), "需填写记录数组")
    out = {}
    for v in data:
        fields(v, "id " + required, optional)
        require(v["id"] not in out, "编号冲突，先合并同条款的不同说法并标记冲突")
        out[v["id"]] = v
    return out


def snapshot(data, prior=False):
    items = rows(data, "source text packages", "status")
    for row in items.values():
        scope = unique(row["packages"])
        require(scope and ("*" not in scope or len(scope) == 1), "标包范围不明确")
        row["packages"] = sorted(scope)
        state = row.setdefault("status", "effective")
        require(state in ("effective", "pending", "conflict", "withdrawn"), "未知生效状态")
        require(not prior or state == "effective", "旧版应使用上次核准的有效快照")
    return items


def affected(package, row):
    return row and ("*" in row["packages"] or package in row["packages"])


def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def file_digest(path):
    if not path.is_file() or path.stat().st_size == 0:
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        for piece in iter(lambda: f.read(1024 * 1024), b""):
            h.update(piece)
    return h.hexdigest()


def inspect(data, root=None):
    fields(data, "project package previous baseline old new tasks", "reviews patch")
    if root is not None:
        require(root.is_dir() and not root.is_symlink(), "应指定实际文件根目录")
        root = root.resolve()
    require(data["previous"] != data["baseline"] and data["package"] != "*",
            "须指定一个实际标包及两个不同版本")
    out = {key: data[key] for key in ("project", "package", "previous", "baseline")}
    package = out["package"]
    old, new = snapshot(data["old"], True), snapshot(data["new"])
    require(old or new, "不能比较两个空快照")
    changes, uncertain, issues = {}, set(), []
    keys = old.keys() | new.keys()
    if "patch" in data:
        patch = data["patch"]
        fields(patch, "package ids")
        ids = set(unique(patch["ids"]))
        require(patch["package"] != "*" and ids and new.keys() <= ids,
                "单包补遗须明确一个标包及所有补遗条款号")
        require(all(row["packages"] == [patch["package"]] for row in new.values()),
                "补遗条款与本次单包范围不符")
        out["patch"] = patch
        keys = ids if package == patch["package"] else set()
    for key in sorted(keys):
        a, b = old.get(key), new.get(key)
        if "patch" in data and b is None:
            pass  # 按补遗原件登记的变更条款即使在两版都漏录，仍需提示。
        elif a == b or not (affected(package, a) or affected(package, b)):
            continue
        state = b["status"] if b else "missing"
        if state in ("withdrawn", "pending", "conflict") and not affected(package, b):
            continue  # 单包补遗或待澄清事项不改变其他包的旧条款
        if state in ("conflict", "pending", "missing"):
            kind = {"conflict": "冲突", "pending": "生效待核", "missing": "新版缺项，删除未证实"}[state]
            uncertain.add(key)
            issues.append(key + " " + kind + "，先澄清")
        elif state == "withdrawn":
            require(affected(package, a) and affected(package, b), "撤销范围与旧版不符，需按包另列")
            kind = "撤销"
        elif not affected(package, b):
            kind = "移出本包"
        elif not affected(package, a):
            kind = "新增或移入"
        elif a["text"] == b["text"]:
            kind = "来源或适用范围变化"
        else:
            kind = "内容变化"
        changes[key] = {"kind": kind, "before": a and a["source"], "after": b and b["source"]}

    tasks = rows(data["tasks"], "", "refs after files")
    reviews = rows(data.get("reviews", []), "ticket reviewer action location")
    require(not reviews.keys() - tasks.keys(), "复验记录引用未知任务")
    links = {key: [] for key in tasks}
    count, covered, digests = {}, set(), {}
    for key, row in tasks.items():
        refs = unique(row.setdefault("refs", []))
        after = unique(row.setdefault("after", []))
        require(refs or after, "任务须有条款或前置任务")
        if "files" in row:
            require(root and unique(row["files"]), "登记成稿后须提供非空 files 和 --root")
            for name in row["files"]:
                parts = name.split("/")
                require(not any(x in ("", ".", "..") for x in parts)
                        and not any(c in name for c in (":", chr(92), chr(0))), "须使用根目录内的相对路径")
                p = root
                for part in parts:
                    p = p / part
                    require(not p.is_symlink(), "拒绝成稿路径中的链接")
                p.resolve().relative_to(root)
                if name not in digests:
                    digests[name] = file_digest(p)
        for ref in refs:
            require(ref in uncertain or affected(package, old.get(ref)) or affected(package, new.get(ref)),
                    "任务引用未知或其他标包的条款 " + ref)
        covered.update(refs)
        for other in after:
            require(other in tasks, "未知前置任务 " + other)
            links[other].append(key)
        count[key] = len(after)
    unmapped = sorted(changes.keys() - covered)
    issues.extend(key + " 缺主答或复核任务" for key in unmapped)
    # 按依赖顺序迭代，前置任务全部完成后才允许复验。
    queue = deque(k for k in tasks if not count[k])
    reasons, receipts, reopen, detail = {}, {}, [], []
    while queue:
        key = queue.popleft()
        row = tasks[key]
        parents = row["after"]
        causes = changes.keys() & set(row["refs"])
        for parent in parents:
            causes.update(reasons[parent])
        reasons[key] = causes
        if causes:
            prior = {p: receipts.get(p) for p in parents if reasons[p]}
            files = {name: digests[name] for name in row.get("files", [])}
            missing = [name for name, value in files.items() if not value]
            ticket = fingerprint([out, row, prior, {k: [old.get(k), new.get(k)] for k in causes}, files])
            record = reviews.get(key)
            if causes & uncertain:
                state = "待澄清"
            elif missing:
                state = "缺失或空文件 " + "、".join(missing)
            elif None in prior.values():
                state = "前置任务待复验"
            elif not record:
                state = "待修改或复核"
            elif record["ticket"] != ticket:
                state = "复验已过期"
            else:
                state = "已登记复验，文件版本一致" if files else "已登记复验，未绑定实件"
                receipts[key] = fingerprint(record)
            if key not in receipts:
                reopen.append(key)
                issues.append(key + " " + state)
            detail.append({"id": key, "causes": sorted(causes), "after": list(prior), "state": state,
                           "files": files,
                           "ticket": ticket if not (causes & uncertain or None in prior.values() or missing) else None})
        elif key in reviews:
            issues.append(key + " 复验记录与本次变更无关，核对范围")
        for child in links[key]:
            count[child] -= 1
            if not count[child]:
                queue.append(child)
    require(len(reasons) == len(tasks), "任务依赖成环，拆分初稿、合稿和复验")
    out.update(changes=changes, unmapped=unmapped, impacted=[d["id"] for d in detail],
               reopen=reopen, tasks=detail, issues=issues,
               unbound=[d["id"] for d in detail if not d["files"]],
               limit="只比所录快照、依赖和受影响任务绑定的文件版本。未绑定任务仅核登记。复验登记不证明实物合格，须复查正文、签章和递交凭证。")
    return out


def distinct_pairs(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "JSON 字段重复")
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("manifest", type=Path)
    cli.add_argument("--root", type=Path, help="成稿根目录，使用 tasks.files 时必填")
    args = cli.parse_args()
    try:
        data = json.loads(args.manifest.read_text(encoding="utf-8-sig"), object_pairs_hook=distinct_pairs)
        report = inspect(data, args.root)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return int(bool(report["issues"]))
    except (ValueError, OSError) as e:
        cli.error(str(e))


if __name__ == "__main__":
    sys.exit(main())
