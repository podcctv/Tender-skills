#!/usr/bin/env python3
"""Build once, publish one GitHub subtree as an independent Gitee project."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import os
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SUBDIR = "workbuddy/low-altitude-policy"
BRANCH = "workbuddy-low-altitude-policy"
GITHUB = "https://github.com/podcctv/Tender-skills.git"
GITEE = "https://gitee.com/Flanker/low-altitude-policy.git"
INITIAL = "8220172cfd4b89a0cd40f72c1e95739c215f04a6"


def ensure(ok, message):
    if not ok:
        raise RuntimeError(message)


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                            encoding="utf-8", errors="replace", timeout=180)
    if result.returncode:
        error = re.sub(r"https?://[^/\s]+@", "https://[redacted]@", result.stderr)
        raise RuntimeError(f"git {args[0]} 失败。{error.strip()}")
    return result.stdout.strip()


def remote_head(repo, url, branch):
    ref = "refs/heads/" + branch
    pair = git(repo, "ls-remote", "--exit-code", url, ref).split()
    ensure(len(pair) == 2 and pair[1] == ref, "无法确认远程分支 " + ref)
    return pair[0]


def fetch(repo, url, branch):
    head = remote_head(repo, url, branch)
    git(repo, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules",
        "--no-write-fetch-head", url, "refs/heads/" + branch)
    ensure(git(repo, "rev-parse", "--verify", head + "^{commit}") == head,
           "读取期间远端已变化，请重新检查")
    return head


def sync(repo, version, gh_url, ge_url, *, initial_gitee, dry_run=False, mirror_only=False, plan_only=False):
    """Only use fast-forwards. A retry reuses the published tree on either side."""
    ensure(git(repo, "branch", "--show-current") == BRANCH, "当前分支不是指定发布分支")
    commit = git(repo, "rev-parse", "HEAD")
    tree = git(repo, "rev-parse", commit + ":" + SUBDIR)
    gh = fetch(repo, gh_url, BRANCH)
    ge = fetch(repo, ge_url, "main")
    ensure(git(repo, "merge-base", gh, commit) == gh, "GitHub 有新提交，请先整合再发布")
    if mirror_only or plan_only:
        ensure(gh == commit, "补发模式只允许使用 GitHub 已提交的最新版本")
    if gh != commit:
        names = git(repo, "log", "--format=", "--name-only", gh + ".." + commit).splitlines()
        ensure(all(n.startswith(SUBDIR + "/") for n in names if n),
               "待推送提交还包含其他项目，停止双发")
        ensure(not git(repo, "rev-list", "--merges", gh + ".." + commit),
               "待推送区间含合并提交，需人工核对")
    existing = git(repo, "rev-parse", ge + "^{tree}")
    if ge_url == GITEE:
        validate_history(repo, ge, commit)
    mirror = ge
    if existing != tree:
        # Reviewed merge of Gitee PR 1. Match both sides exactly, with no trust in later edits.
        if ge_url == GITEE and ge == "3267c3edbcab4b0f15850276a4107f904df6fa8f":
            previous = "ab0153e9519312e3210fd00f8711185762edd328"
            ensure(git(repo, "merge-base", previous, commit) == previous and
                   git(repo, "rev-parse", commit + ":" + SUBDIR + "/LICENSE") ==
                   git(repo, "rev-parse", ge + ":LICENSE") and
                   git(repo, "rev-parse", commit + ":" + SUBDIR + "/README.md") ==
                   "f5790aae99e8677d509013c70320f7386a722152",
                   "已复核的 Gitee 文档与合并内容不符，请重新核对")
        elif ge != initial_gitee:
            source = git(repo, "show", "-s", "--format=%B", ge)
            marker = re.search(r"^Policy-Source: ([0-9a-f]{40})$", source, re.M)
            ensure(marker, "Gitee 有独立提交，停止覆盖。请先核对并合并改动")
            prior = marker.group(1)
            ensure(git(repo, "merge-base", prior, commit) == prior and
                   git(repo, "rev-parse", prior + ":" + SUBDIR) == existing,
                   "Gitee 当前版本与上次发布记录不一致，停止覆盖")
        # Use a single Gitee parent. GitHub's unrelated projects and history stay out.
        mirror = git(repo, "commit-tree", tree, "-p", ge, "-m",
                     "Release low-altitude-policy " + version, "-m", "Policy-Source: " + commit)
    if plan_only:
        git(repo, "update-ref", "refs/policy-mirror/base", ge)
        git(repo, "update-ref", "refs/policy-mirror/ready", mirror)
        print("只生成本地同步计划", ge, mirror, flush=True)
        return commit, mirror
    plans = (("Gitee", ge_url, "main", ge, mirror),
             ("GitHub", gh_url, BRANCH, gh, commit))
    for name, url, branch, old, new in plans:
        if old != new:
            git(repo, "push", "--no-follow-tags", "--dry-run", url, new + ":refs/heads/" + branch)
    if not dry_run:
        for name, url, branch, old, new in plans:
            if old != new:
                ensure(remote_head(repo, url, branch) == old, name + " 已有新提交，请重新检查")
                git(repo, "push", "--no-follow-tags", url, new + ":refs/heads/" + branch)
            ensure(remote_head(repo, url, branch) == new, name + " 的分支回读不一致")
            print(name, branch, new, flush=True)
    return commit, mirror


def refresh_readme(before, after):
    path = ROOT / "README.md"
    doc = path.read_text(encoding="utf-8")
    start, end = "<!-- release:start -->", "<!-- release:end -->"
    ensure(doc.count(start) == doc.count(end) == 1, "README 缺少唯一发行区块")
    header, tail = doc.split(start)
    block, footer = tail.split(end)
    for item in ("version", "updater_sha256", "sha256"):
        block = block.replace(before[item], after[item])
        ensure(after[item] in block, "README 的版本或摘要未对齐 " + item)
    ensure("github." not in block.lower() and "githubusercontent." not in block.lower(),
           "用户下载说明必须只用 Gitee")
    content = header + start + block + end + footer
    if content != doc:
        path.write_bytes(content.encode("utf-8"))


def run_local(*args):
    subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", *args], cwd=ROOT, check=True)


def next_patch(root, old):
    path = root / "src/low-altitude-policy/SKILL.md"
    original = path.read_bytes()
    pattern = rb'(?m)^version: "' + re.escape(old.encode()) + rb'"(?=\r?$)'
    if re.search(pattern, original):
        major, minor, patch = old.split(".")
        version = f"{major}.{minor}.{int(patch) + 1}"
        content, count = re.subn(pattern, f'version: "{version}"'.encode(), original)
        ensure(count == 1, "技能版本字段不唯一")
        path.write_bytes(content)
        print("自动递增补丁版本", old, "→", version, flush=True)


def check_files(files):
    for name in sorted(files):
        path = ROOT / name
        ensure(path.is_file() and not path.is_symlink(), "发布文件缺失或指向链接 " + name)
        ensure(name in {"LICENSE", "README.md", "README.en.md", ".gitignore", ".gitattributes", "release.json"}
               or re.fullmatch(r"dist/(?:install-\d+\.\d+\.\d+\.py|low-altitude-policy-\d+\.\d+\.\d+\.zip)", name)
               or re.fullmatch(r"tests/test_[a-z_0-9]+\.py", name)
               or name in {"tools/PUBLISH.md", "tools/publish.py", "tools/release.py"}
               or name.startswith("src/low-altitude-policy/"), "超出公开范围 " + name)
        if path.suffix != ".zip":
            data = path.read_text(encoding="utf-8")
            ensure(not re.search(r"(?i)(?:[a-z]:\\users\\|gh[pousr]_[a-z0-9]{20,}|github_pat_[a-z0-9_]{20,}|"
                                 r"-----BEGIN [A-Z ]*PRIVATE KEY-----|https?://[^/\s]+:[^/\s]+@|"
                                 r"(?:access_token|password)\s*=\s*['\x22][^'\x22\s]{12,})", data),
                   "疑似敏感信息，请复核 " + name)


def load_updater():
    spec = importlib.util.spec_from_file_location("published", ROOT / "src/low-altitude-policy/scripts/update_skill.py")
    updater = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(updater)
    return updater


def expected_sources():
    spec = importlib.util.spec_from_file_location("builder", ROOT / "tools/release.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    return builder.packaged_sources()


def package_info():
    """Inspect already committed bytes. Never recompress a published ZIP."""
    u = load_updater()
    meta = json.loads((ROOT / "release.json").read_bytes())
    version = meta["version"]
    u.release_version(version)
    ensure(meta["name"] == u.NAME and u.REPO == "Flanker/low-altitude-policy" and
           u.BRANCH == "main", "技能名或更新源错误")
    dist = ROOT / "dist"
    payload = (dist / f"{u.NAME}-{version}.zip").read_bytes()
    script = (dist / f"install-{version}.py").read_bytes()
    ensure(len(payload) == meta["size"] and u.sha(payload) == meta["sha256"], "发布 ZIP 与清单不符")
    src = ROOT / "src" / u.NAME
    ensure(u.sha(script) == meta["updater_sha256"] and
           script == u.normalized((src / "scripts/update_skill.py").read_bytes()), "安装器与源码或清单不符")
    expected = expected_sources()
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / u.NAME
        ensure(u.extract(payload, meta["sha256"], stage) == version, "发行包版本与清单不符")
        for key in u.PUBLIC:
            ensure(expected[key] == (stage / key).read_bytes(),
                   "发布 ZIP 与源码不符 " + key)
        u.smoke(stage)
        # Exercise the embedded CLI after extraction, independently of the source tree.
        home = Path(tmp) / "profile"
        home.mkdir()
        test = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8",
                               str(stage / "scripts/batch.py"), "intake", "selftest"],
                              cwd=home, env=dict(os.environ, HOME=str(home), USERPROFILE=str(home)),
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        ensure(test.returncode == 0, "发行包批量归档自检失败")
        result = json.loads(test.stdout)
        ensure(result.get("离线通过") is True and result.get("虚构演练") is True,
               "发行包批量归档自检结果不符")
        for family, check in (("cycle","selftest"), ("reconcile","selftest"), ("cycle","newtest"),
                              ("cycle","citytest"), ("cycle","daytest"), ("briefing","selftest")):
            sample = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8",
                                     str(stage / "scripts/batch.py"), family, check],
                                    cwd=home, env=dict(os.environ, HOME=str(home), USERPROFILE=str(home)),
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=60, check=True)
            verdict = json.loads(sample.stdout)
            ensure(verdict.get("离线通过") is True and verdict.get("虚构演练") is True,
                   "发行包连续运行或在途恢复自检未通过")
    block = (ROOT / "README.md").read_text(encoding="utf-8").split("<!-- release:start -->")[-1]
    block = block.split("<!-- release:end -->")[0]
    ensure(all(meta[k] in block for k in ("version", "sha256", "updater_sha256")), "安装说明与发行清单不符")
    return meta


def validate_history(repo, ge, commit):
    """Do not replace any archived asset or roll back the public version."""
    old = json.loads(git(repo, "show", ge + ":release.json"))
    new = json.loads(git(repo, "show", commit + ":" + SUBDIR + "/release.json"))
    u = load_updater()
    ensure(u.release_version(new["version"]) >= u.release_version(old["version"]), "Gitee 版本更高，停止")
    ensure(new["version"] != old["version"] or new == old, "同一版本的清单不得更改")
    before = dict()
    for line in git(repo, "ls-tree", "-r", ge + ":dist").splitlines():
        obj, name = line.split("\t", 1)
        before[name] = obj
    after = {}
    for line in git(repo, "ls-tree", "-r", commit + ":" + SUBDIR + "/dist").splitlines():
        obj, name = line.split("\t", 1)
        after[name] = obj
    ensure(before.items() <= after.items(), "Gitee 已有发行文件被改写或移除")


def audit_existing(repo, *, tests=True):
    ensure((repo / SUBDIR).resolve() == ROOT and git(repo, "remote", "get-url", "origin") == GITHUB,
           "请在指定 GitHub 仓库运行")
    ensure(git(repo, "branch", "--show-current") == BRANCH, "需要完整的政策分支")
    ensure(not git(repo, "status", "--porcelain", "--", SUBDIR), "请在干净工作副本补发")
    ensure(git(repo, "rev-parse", "HEAD") == remote_head(repo, GITHUB, BRANCH),
           "当前提交不在 GitHub 分支顶端，先获取最新版本")
    check_files(set(git(ROOT, "ls-files").splitlines()))
    meta = package_info()
    if tests:
        run_local("-m", "unittest", "discover", "-s", "tests")
        ensure(not git(repo, "status", "--porcelain", "--", SUBDIR), "测试后工作副本已变化")
    return meta


def verify_upgrade(meta):
    """Exercise the deployed, unmodified 1.3.1 updater in a new, isolated OS profile."""
    u = load_updater()
    baseline = "1.3.1"
    old = (ROOT / "dist" / f"{u.NAME}-{baseline}.zip").read_bytes()
    with tempfile.TemporaryDirectory(prefix="policy-release-") as tmp:
        home = Path(tmp).resolve()
        live = home / ".workbuddy" / "skills" / u.NAME
        ensure(u.extract(old, "68a0d6723e0939c49d1211a5cc02b0c6189f579b894c1adb2188b81858e459ae",
                         live) == baseline, "旧版基线不一致")
        env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
        extra = live / "local-only.txt"
        extra.write_bytes(b"local-only")
        target = meta["version"]
        for expected in ("updated" if target != baseline else "current", "current"):
            result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8",
                                     str(live / "scripts/update_skill.py"), "preflight"],
                                    cwd=home, env=env, capture_output=True, timeout=130)
            ensure(result.returncode == 0, "旧版自动升级执行失败")
            data = json.loads(result.stdout)
            ensure(data["status"] == expected and data["active_version"] == target and
                   data["remote"] == target and data["selftest"] == "passed" and
                   extra.read_bytes() == b"local-only", "自动升级未通过，期望 " + expected +
                   "，实际 " + str(data.get("status")))
            print("WorkBuddy preflight", expected, target, "passed", flush=True)
        ensure(u.inventory(live)[0] == target, "最终安装版本有误")
        expected_files = expected_sources()
        ensure(all((live / key).read_bytes() == expected_files[key]
                   for key in u.PUBLIC), "自动升级后的有效文件与源码不一致")


def verify_live(repo, meta):
    head = git(repo, "rev-parse", "HEAD")
    ensure(remote_head(repo, GITHUB, BRANCH) == head, "GitHub 版本已变动")
    ge = fetch(repo, GITEE, "main")
    ensure(git(repo, "rev-parse", ge + "^{tree}") == git(repo, "rev-parse", head + ":" + SUBDIR),
           "GitHub 子目录与 Gitee main 内容不一致")
    verify_public(meta)
    verify_upgrade(meta)
    ensure(remote_head(repo, GITHUB, BRANCH) == head and remote_head(repo, GITEE, "main") == ge,
           "验收期间远端有新提交，请重新检查")
    print("双平台发布与自动升级验收通过", meta["version"], meta["sha256"], flush=True)



def prepare(repo, auto_patch):
    ensure((repo / SUBDIR).resolve() == ROOT, "请在 Tender-skills 的政策技能目录运行")
    ensure(git(repo, "branch", "--show-current") == BRANCH, "请先切换到政策技能发布分支")
    ensure(git(repo, "remote", "get-url", "origin") == GITHUB, "源仓库不匹配")
    ensure(not git(repo, "diff", "--cached", "--name-only"), "请先处理已有暂存内容")
    before = json.loads(git(repo, "show", f"HEAD:{SUBDIR}/release.json"))
    if auto_patch and git(ROOT, "diff", "--name-only", "HEAD", "--", "src/"):
        next_patch(ROOT, before["version"])
    run_local("tools/release.py")
    meta = json.loads((ROOT / "release.json").read_bytes())
    version = meta["version"]
    ensure(tuple(map(int, version.split("."))) >= tuple(map(int, before["version"].split("."))),
           "禁止降级发布")
    refresh_readme(before, meta)
    run_local("-m", "unittest", "discover", "-s", "tests")
    added = {f"dist/low-altitude-policy-{version}.zip", f"dist/install-{version}.py"}
    tracked = set(git(ROOT, "ls-files").splitlines())
    new = set(git(ROOT, "ls-files", "--others", "--exclude-standard").splitlines())
    ensure(new <= added, "有未审核的新文件，请先检查并单独提交 " + str(sorted(new - added)))
    changed = set(git(ROOT, "diff", "--relative", "--name-only", "HEAD", "--", ".").splitlines())
    ensure(not any(name.startswith("dist/") for name in changed), "既有发行文件不可覆盖")
    check_files(tracked | new)
    print("待提交文件", sorted(changed | new), flush=True)
    return meta, sorted(changed | new)


def verify_public(meta):
    updater = load_updater()
    version = meta["version"]
    installer = f"dist/install-{version}.py"
    for delay in (0, 3, 8, 15):
        time.sleep(delay)
        try:
            ensure(updater.latest() == meta, "Gitee 公开清单版本未生效")
            payload = updater.get(f"dist/low-altitude-policy-{version}.zip", updater.MAX_ZIP)
            ensure(len(payload) == meta["size"] and hashlib.sha256(payload).hexdigest() == meta["sha256"],
                   "Gitee 公开 ZIP 校验失败")
            api = f"https://gitee.com/api/v5/repos/{updater.REPO}/contents/{installer}?ref=main"
            agent = updater.urllib.request.build_opener(updater.NoRedirect())
            try:
                script = updater.contents(updater.read_public(agent, api, 1024 * 1024, 15), installer, 512 * 1024)
            except OSError:
                raw = f"/{updater.REPO}/raw/main/{installer}"
                script = updater.read_public(agent, "https://gitee.com" + raw, 512 * 1024, 15, raw_path=raw)
            ensure(hashlib.sha256(script).hexdigest() == meta["updater_sha256"], "Gitee 安装器校验失败")
            print("Gitee 匿名访问已核验。安装器、清单和 ZIP 一致。")
            return
        except (OSError, ValueError, RuntimeError) as exc:
            reason = type(exc).__name__
    raise RuntimeError(f"两边 Git 已同步，Gitee 匿名下载未通过验证（{reason}），请稍后重试")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--sync-existing", action="store_true", help="复用 GitHub 现有发行包，仅补发 Gitee 并验收")
    modes.add_argument("--plan-mirror", action="store_true", help="在干净副本验证现有版本与同步计划，不推送")
    modes.add_argument("--verify-only", action="store_true", help="只验证两端与真实旧版升级，不推送")
    modes.add_argument("--publish", action="store_true", help="完成自检后提交并推送两端")
    parser.add_argument("--auto-patch", action="store_true", help="源码有改动且仍为旧版本时自动增加补丁号")
    args = parser.parse_args()
    repo = ROOT.parents[1]
    if args.sync_existing or args.plan_mirror or args.verify_only:
        ensure(not args.auto_patch, "已发布版本不允许重新打包")
        meta = audit_existing(repo, tests=not args.verify_only)
        if not args.verify_only:
            sync(repo, meta["version"], GITHUB, GITEE, initial_gitee=INITIAL,
                 mirror_only=True, plan_only=args.plan_mirror)
        if not args.plan_mirror:
            verify_live(repo, meta)
        return
    meta, paths = prepare(repo, args.auto_patch)
    if not args.publish:
        print("本地构建、检查和测试通过。未创建提交，未推送。")
        return
    if paths:
        git(ROOT, "add", "--", *paths)
        git(ROOT, "diff", "--cached", "--check")
        ensure(set(git(ROOT, "diff", "--cached", "--relative", "--name-only").splitlines()) == set(paths),
               "暂存清单变化，请复核")
        git(ROOT, "commit", "-m", "Release WorkBuddy low-altitude-policy " + meta["version"], "--", *paths)
    ensure(not git(ROOT, "status", "--porcelain", "--", "."), "构建后文件又有变化，请复核")
    sync(repo, meta["version"], GITHUB, GITEE, initial_gitee=INITIAL)
    git(repo, "fetch", "--no-tags", "origin", BRANCH)
    verify_live(repo, meta)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print("发布未完成。", exc, file=sys.stderr)
        sys.exit(1)
