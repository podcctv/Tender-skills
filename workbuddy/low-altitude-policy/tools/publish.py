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


def sync(repo, version, gh_url, ge_url, *, initial_gitee, dry_run=False):
    """Only use fast-forwards. A retry reuses the published tree on either side."""
    ensure(git(repo, "branch", "--show-current") == BRANCH, "当前分支不是指定发布分支")
    commit = git(repo, "rev-parse", "HEAD")
    tree = git(repo, "rev-parse", commit + ":" + SUBDIR)
    gh = fetch(repo, gh_url, BRANCH)
    ge = fetch(repo, ge_url, "main")
    ensure(git(repo, "merge-base", gh, commit) == gh, "GitHub 有新提交，请先整合再发布")
    if gh != commit:
        names = git(repo, "log", "--format=", "--name-only", gh + ".." + commit).splitlines()
        ensure(all(n.startswith(SUBDIR + "/") for n in names if n),
               "待推送提交还包含其他项目，停止双发")
        ensure(not git(repo, "rev-list", "--merges", gh + ".." + commit),
               "待推送区间含合并提交，需人工核对")
    existing = git(repo, "rev-parse", ge + "^{tree}")
    mirror = ge
    if existing != tree:
        if ge != initial_gitee:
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
    for name in sorted(tracked | new):
        path = ROOT / name
        ensure(path.is_file() and not path.is_symlink(), "发布文件缺失或指向链接 " + name)
        ensure(name in {"README.md", "README.en.md", ".gitignore", ".gitattributes", "release.json"}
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
    print("待提交文件", sorted(changed | new), flush=True)
    return meta, sorted(changed | new)


def verify_public(meta):
    spec = importlib.util.spec_from_file_location("published", ROOT / "src/low-altitude-policy/scripts/update_skill.py")
    updater = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(updater)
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
            script = updater.contents(updater.read_public(agent, api, 1024 * 1024, 15), installer, 512 * 1024)
            ensure(hashlib.sha256(script).hexdigest() == meta["updater_sha256"], "Gitee 安装器校验失败")
            print("Gitee 匿名访问已核验。安装器、清单和 ZIP 一致。")
            return
        except (OSError, ValueError, RuntimeError) as exc:
            reason = type(exc).__name__
    raise RuntimeError(f"两边 Git 已同步，Gitee 匿名下载未通过验证（{reason}），请稍后重试")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", help="完成自检后提交并推送两端")
    parser.add_argument("--auto-patch", action="store_true", help="源码有改动且仍为旧版本时自动增加补丁号")
    args = parser.parse_args()
    repo = ROOT.parents[1]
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
    verify_public(meta)
    print("发布完成", meta["version"], meta["sha256"])


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print("发布未完成。", exc, file=sys.stderr)
        sys.exit(1)
