#!/usr/bin/env python3
"""WorkBuddy public skill updater. Python 3.10+, standard library only."""
import argparse
import base64
import contextlib
import datetime
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import zipfile

NAME = 'low-altitude-policy'
REPO = 'Flanker/low-altitude-policy'
BRANCH = 'main'
LOCAL = 'references/cases-zj.json'
INVENTORY = 'references/release-files.json'
LEGACY = frozenset('''SKILL.md references/batch.md references/evidence.md references/metrics.md
references/qa.md references/recheck.md references/regions-zj.md references/rules.md
references/search.md references/sources.md scripts/air_policy_extract.py scripts/batch.py
scripts/legacy_audit.py scripts/zj_cases.py templates/brief.md'''.split())
BASELINE = 'bb21aa620cae8e0b363f96976dcdf504b7785e935a6e90daad45f2098cd7dd7d'
PUBLIC = LEGACY | {'scripts/update_skill.py', 'references/updates.md'}
MAX_ZIP = 4 * 1024 * 1024
MAX_TOTAL = 12 * 1024 * 1024
TASK_MARKER = '<!-- POLICY_TASK -->'

class Unavailable(OSError):
    """Both public endpoints were unreachable. Never used for integrity errors."""

def require(test, message):
    if not test:
        raise ValueError(message)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def normalized(data):
    return data.replace(b'\r\n', b'\n')

def release_version(s):
    require(isinstance(s, str) and re.fullmatch(r'(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}', s), '无效版本号')
    return tuple(map(int, s.split('.')))

def parse_info(data):
    parts = normalized(data).decode('utf-8-sig').split('---\n', 2)
    require(len(parts) == 3 and not parts[0], '技能文件头缺失')
    meta = parts[1]
    def one(key):
        found = re.findall('^' + key + r':\s*([^\n]+)$', meta, re.M)
        require(len(found) == 1, '无法识别元数据 ' + key)
        return found[0].strip().strip('"\'')
    require(one('name') == NAME, '目标不是指定技能，停止')
    version = one('version')
    release_version(version)
    return version

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def read_public(agent, url, limit, timeout, *, raw_path=None):
    """Only Gitee's Raw endpoint may redirect, once, to its signed same-path file."""
    headers = {'User-Agent':'WorkBuddy-Low-Altitude-Policy', 'Cache-Control':'no-cache'}
    try:
        response = agent.open(urllib.request.Request(url, headers=headers), timeout=timeout)
    except urllib.error.HTTPError as exc:
        with exc:
            if not 300 <= exc.code < 400:
                raise
            location = exc.headers.get('Location', '')
            require(raw_path and exc.code == 302 and re.fullmatch(
                    re.escape('https://raw.giteeusercontent.com' + raw_path) +
                    r'\?signature=[A-Za-z0-9_+%./=-]{1,4096}', location), '拒绝非预期的 Gitee 跳转')
        return read_public(agent, location, limit, timeout)
    with response as r:
        require(r.status == 200 and r.geturl() == url, '响应异常')
        body = r.read(limit + 1)
        require(0 < len(body) <= limit, '响应为空或过大')
        return body

def contents(raw, relative, limit):
    """Decode the Contents API response without following any embedded URL."""
    data = json.loads(raw)
    require(isinstance(data, dict) and data.get('type') == 'file'
            and data.get('path') == relative and data.get('encoding') == 'base64'
            and type(data.get('size')) is int and 0 < data['size'] <= limit
            and isinstance(data.get('content'), str), 'Gitee 文件信息异常')
    body = base64.b64decode(data['content'], validate=True)
    require(len(body) == data['size'], 'Gitee 文件大小与内容不一致')
    return body

def get(relative, limit, *, automatic=False):
    """Read only the manifest and versioned ZIP from the public Gitee repository."""
    require(relative == 'release.json' or re.fullmatch(
            rf'dist/{re.escape(NAME)}-[0-9]{{1,6}}\.[0-9]{{1,6}}\.[0-9]{{1,6}}\.zip', relative),
            '发行文件路径无效')
    api = f'https://gitee.com/api/v5/repos/{REPO}/contents/{relative}?ref={BRANCH}'
    raw_path = f'/{REPO}/raw/{BRANCH}/{relative}'
    agent = urllib.request.build_opener(NoRedirect())
    timeout = 7 if automatic else 25
    errors = []
    for url in (api, 'https://gitee.com' + raw_path):
        try:
            if url == api:
                wire_limit = 4 * ((limit + 2) // 3) + 8192
                body = contents(read_public(agent, url, wire_limit, timeout), relative, limit)
            else:
                body = read_public(agent, url, limit, timeout, raw_path=raw_path)
            if relative.endswith('.zip'):
                require(body[:4] == b'PK\x03\x04', '未取得 ZIP')
            else:
                require(isinstance(json.loads(body), dict), '未取得版本信息')
            return body
        except (OSError, http.client.HTTPException) as exc:
            # A transport error may include a short-lived signed download URL.
            errors.append(f'HTTP {exc.code}' if isinstance(exc, urllib.error.HTTPError)
                          else type(exc).__name__)
    raise Unavailable('无法读取 Gitee 公开文件，保留原版。' + ' / '.join(errors))

def latest(*, automatic=False):
    meta = json.loads(get('release.json', 16384, automatic=automatic))
    require(meta.get('name') == NAME, '发行清单技能名称错误')
    v = meta.get('version')
    release_version(v)
    require(type(meta.get('size')) == int and 0 < meta['size'] <= MAX_ZIP, '发行包大小无效')
    for field in ('sha256', 'updater_sha256'):
        require(isinstance(meta.get(field), str) and re.fullmatch('[0-9a-f]{64}', meta[field]),
                '无效的发行摘要 ' + field)
    return meta

def task_body(root, expected=None):
    """Return only the versioned task body, never re-enter the bootstrap."""
    data = normalized((root/'SKILL.md').read_bytes())
    if expected:
        index=json.loads((root/INVENTORY).read_bytes())
        require(index['version']==parse_info(data)==expected and sha(data)==index['files']['SKILL.md'],
                '任务正文或版本已变化，请重新调用')
    skill = data.decode('utf-8-sig')
    require(skill.count(TASK_MARKER) == 1, '缺少唯一的任务正文标记')
    body = skill.partition(TASK_MARKER)[2].strip()
    require(body, '技能任务正文为空')
    return body

def linklike(p):
    try:
        info = p.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & 0x400)

def tree_paths(root):
    require(not linklike(root) and root.is_dir(), '目标目录异常')
    for p in root.rglob('*'):
        require(not linklike(p) and (p.is_file() or p.is_dir()), '目录中含链接或非常规文件，请先核对 ' + str(p))
        yield p

def inventory(root):
    seen = {x.relative_to(root).as_posix() for x in tree_paths(root) if x.is_file()}
    require('SKILL.md' in seen, '未识别到原技能，拒绝覆盖')
    v = parse_info((root/'SKILL.md').read_bytes())
    if v == '1.0.0':
        require(LEGACY <= seen, '原技能缺少文件，停止自动更新')
        check = sha(b''.join((f+'\n').encode()+normalized((root/f).read_bytes())+b'\0' for f in sorted(LEGACY)))
        require(check == BASELINE, '原版受管文件有本地修改，已保留原目录')
        managed = LEGACY
    else:
        require(INVENTORY in seen, '缺失受管文件清单，停止自动更新')
        index = json.loads((root/INVENTORY).read_bytes())
        require(index['version'] == v and index['name'] == NAME and set(index['files']) == PUBLIC,
                '文件清单或版本不匹配')
        managed = PUBLIC | {INVENTORY}
        require(managed <= seen, '缺少受管文件')
        for key, expected in index['files'].items():
            require(sha(normalized((root/key).read_bytes())) == expected, '文件已改动，停止覆盖 ' + key)
    return v, seen-managed

def extract(body, expected, stage):
    require(len(body) <= MAX_ZIP and sha(body) == expected, 'ZIP 摘要不符，停止安装')
    allowed = {NAME+'/'+key for key in PUBLIC | {INVENTORY}}
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        infos = z.infolist()
        require(len(infos) == len(allowed) and set(z.namelist()) == allowed, '包内文件缺失、重名或超出发布清单')
        require(sum(t.file_size for t in infos) <= MAX_TOTAL, '解压尺寸超限')
        for info in infos:
            require(not (info.flag_bits & 1) and stat.S_IFMT(info.external_attr >> 16) in (0,stat.S_IFREG),
                    '压缩包含非常规条目')
            file = stage / info.filename.split('/',1)[1]
            file.parent.mkdir(parents=True, exist_ok=True)
            with file.open('xb') as out:
                out.write(z.read(info))
    version, extras = inventory(stage)
    require(not extras and version != '1.0.0', '发行包内容异常')
    if release_version(version) >= (1, 1, 0):
        task_body(stage)
    return version

def smoke(root):
    proc = subprocess.run([sys.executable, '-I', '-B', str(root/'scripts/zj_cases.py'), '--selftest'],
            cwd=str(root.parent), timeout=45, capture_output=True, stdin=subprocess.DEVNULL)
    require(proc.returncode == 0, '离线自检失败 ' + proc.stderr.decode('utf8','replace')[:360])

def extras_copy(old, stage, extras):
    # Local-only files never participate in a release, even during rollback.
    for p in tree_paths(old):
        name = p.relative_to(old).as_posix()
        if '__pycache__' in p.parts or p.suffix.lower() in ('.pyc','.pyo'):
            continue
        dest = stage/name
        if p.is_dir():
            dest.mkdir(exist_ok=True, parents=True)
        elif name in extras:
            require(not dest.exists(), '新版本文件与本地文件冲突 ' + name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)

def unique_backup(base):
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    return base / (stamp + '-' + uuid.uuid4().hex[:8])

def fingerprint(root):
    def digest(path):
        h = hashlib.sha256()
        with path.open('rb') as f:
            for block in iter(lambda:f.read(1024*1024),b''):
                h.update(block)
        return h.hexdigest()
    return {p.relative_to(root).as_posix():digest(p) for p in tree_paths(root)
            if p.is_file() and '__pycache__' not in p.parts and p.suffix.lower() not in ('.pyc','.pyo')}

def switch(live, stage, backups, expected_version, before):
    backup = unique_backup(backups) if live.exists() else None
    pending = backups/'.pending'
    require(not pending.exists() and not linklike(pending), '发现中断记录，请先运行 recover')
    if backup:
        with pending.open('x',encoding='ascii') as f:
            f.write(backup.name)
            f.flush()
            os.fsync(f.fileno())
        try:
            live.rename(backup)
        except BaseException:
            pending.unlink()
            raise
    installed = False
    try:
        if backup:
            require(fingerprint(backup)==before, '更新过程中本机文件有变化，停止切换')
        stage.rename(live)
        installed = True
        require(inventory(live)[0] == expected_version, '安装后的版本核对失败')
        smoke(live)
        if backup:
            pending.unlink()
    except BaseException as err:
        try:
            if installed:
                live.rename(stage)
            if backup:
                backup.rename(live)
                pending.unlink()
        except OSError as restore:
            raise ValueError(f'恢复受阻。关闭占用文件的程序后执行 recover。备份 {backup}。{restore}') from err
        raise
    return backup

@contextlib.contextmanager
def locked(base):
    path = base/'.update-lock'
    require(not linklike(path), '锁文件路径异常')
    with path.open('a+b') as lock:
        if not lock.seek(0,os.SEEK_END):
            lock.write(b'0')
            lock.flush()
        lock.seek(0)
        deadline = time.monotonic() + 30
        while True:
            try:
                if os.name=='nt':
                    import msvcrt
                    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise ValueError('另一更新正在执行，请等待完成') from None
                time.sleep(0.1)
        yield

def recover(live,backups):
    require(backups.is_dir(), '未发现备份')
    pending=backups/'.pending'
    with locked(backups):
        require(pending.is_file() and not linklike(pending), '没有待恢复的更新')
        name=pending.read_text(encoding='ascii')
        require(re.fullmatch(r'\d{8}T\d{12}Z-[a-f0-9]{8}', name), '中断记录无效')
        backup=backups/name
        saved=None
        if live.exists():
            try:
                version=inventory(live)[0]
                smoke(live)
                status='verified_after_interruption'
            except (ValueError,KeyError,TypeError,subprocess.SubprocessError):
                # Do not destroy an interrupted installation or any local edits.
                inventory(backup)
                smoke(backup)
                saved=backups/('interrupted-'+uuid.uuid4().hex)
                live.rename(saved)
        if not live.exists():
            version=inventory(backup)[0]
            smoke(backup)
            backup.rename(live)
            require(inventory(live)[0]==version,'恢复后版本不一致')
            smoke(live)
            status='restored'
        pending.unlink()
        return dict(status=status,installed=version,target=str(live),preserved=str(saved) if saved else None)

def execute(action, home, archive=None, expected=None, *, offline=False):
    require(action in ('preflight','update','status','check','rollback','recover'), '未知操作')
    require(action=='update' or not (archive or expected), '只有 update 接受文件参数')
    require(not offline or action=='preflight', '只有 preflight 接受 --offline')
    wb = home/'.workbuddy'
    skills = wb/'skills'
    live = skills/NAME
    backups = wb/'skill-backups'/NAME
    for p in (home,wb,skills,live,backups.parent,backups):
        require(not linklike(p), '路径是链接或重解析点，拒绝写入 '+str(p))
    if action == 'recover':
        return recover(live,backups)
    # Take the lock BEFORE comparing versions. A second task rechecks the
    # active directory after the first finishes. Read-only modes need no writes.
    writing = action in ('update','rollback','preflight') and not offline
    if writing:
        require(action != 'preflight' or live.is_dir() or backups.is_dir(), '请先安装技能')
        backups.mkdir(parents=True,exist_ok=True)
    with locked(backups) if writing else contextlib.nullcontext():
        require(not (backups/'.pending').exists() and not linklike(backups/'.pending'),
                '有中断记录，请执行 recover')
        if action != 'preflight':
            return operate(action, live, backups, archive, expected)
        require(live.is_dir(), '未安装技能，无法启动任务')
        try:
            result = operate(action, live, backups, None, None, offline=offline)
        except Unavailable:
            result = operate('status', live, backups, None, None)
            result.update(status='unavailable', warning='无法取得 Gitee 版本或安装包，本次使用已核验的本机版本')
        active = inventory(live)[0]
        require(active == result.get('installed', result['local']), '运行过程中技能发生变化，请重新调用')
        instructions = task_body(live, active)
        require(not (backups/'.pending').exists(), '正在切换版本，请稍后重新调用')
        return {**result, 'active_version':active, 'selftest':'passed',
                'instructions_path':str(live/'SKILL.md'), 'instructions':instructions}

def operate(action, live, backups, archive, expected, *, offline=False):
    old, extras = inventory(live) if live.exists() else (None,set())
    info = dict(skill=NAME, local=old, target=str(live))
    automatic = action == 'preflight'
    hold = backups/'.rollback-hold'
    if automatic:
        require(old and release_version(old) >= (1,1,0), '请先升级到支持自动检查的版本')
        if offline:
            smoke(live)
            return {**info, 'status':'offline'}
    if action == 'status':
        if old:
            smoke(live)
        return {**info, 'status':'verified' if old else 'not_installed','local_cases':LOCAL in extras}
    if action != 'rollback':
        if archive:
            require(expected and archive.is_file() and archive.stat().st_size <= MAX_ZIP, '离线包及其 SHA-256 缺失或过大')
            meta = None
        else:
            meta = latest(automatic=automatic)
            newer = meta['version']
            info.update(remote=newer, sha256=meta['sha256'])
            require(not expected or expected == meta['sha256'], '目标摘要与当前发行版不符')
            if action == 'check':
                return {**info, 'status':'available' if not old or release_version(newer)>release_version(old) else
                       ('current' if old==newer else 'local_newer')}
            if old and release_version(newer) <= release_version(old):
                smoke(live)
                return {**info,'status':'current' if old==newer else 'local_newer', 'selftest':'passed'}
            if automatic:
                require(not linklike(hold), '回退记录路径异常')
                if hold.exists():
                    skipped = hold.read_text(encoding='ascii')
                    if release_version(newer) <= release_version(skipped):
                        smoke(live)
                        return {**info, 'status':'held', 'skipped_through':skipped}
    else:
        require(old and backups.is_dir(), '没有可用的历史版本')
    live.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='stage-',dir=backups) as tmp:
        stage = Path(tmp)/NAME
        stage.mkdir()
        if action=='rollback':
            choices=sorted(p for p in backups.iterdir() if re.fullmatch(r'\d{8}T\d{12}Z-[a-f0-9]{8}', p.name))
            for prior in reversed(choices):
                new, excluded=inventory(prior)
                if release_version(new)<release_version(old):
                    break
            else:
                raise ValueError('没有可回退的更早版本')
            for item in tree_paths(prior):
                rel=item.relative_to(prior)
                if item.is_file() and rel.as_posix() not in excluded:
                    (stage/rel).parent.mkdir(parents=True,exist_ok=True)
                    shutil.copy2(item,stage/rel)
        else:
            if meta:
                body = get('dist/'+NAME+'-'+meta['version']+'.zip', MAX_ZIP, automatic=automatic)
                require(len(body)==meta['size'], '发行包大小与清单不符')
                expected=meta['sha256']
            else:
                body=archive.read_bytes()
            new=extract(body,expected,stage)
            require(not meta or new==meta['version'], '版本与发行清单不一致')
            if meta:
                require(sha((stage/'scripts/update_skill.py').read_bytes()) == meta['updater_sha256'],
                        '更新器摘要与发行清单不一致')
            if old and release_version(new)<=release_version(old):
                smoke(live)
                return {**info,'status':'current' if new==old else 'local_newer','selftest':'passed'}
        require((inventory(live) if live.exists() else (None,set())) == (old,extras), '安装期间本地目录发生变化')
        before=fingerprint(live) if old else {}
        if old:
            extras_copy(live,stage,extras)
            after=fingerprint(stage)
            require(all(after.get(key)==before[key] for key in extras if key in before), '本地文件复制未完整')
        if new=='1.0.0':
            require((stage/LOCAL).is_file(), '旧版自检需要本地案例，保留当前版本')
        smoke(stage)
        if action=='rollback' and release_version(new)<release_version(old):
            # Persist before switching so an interruption cannot silently re-enable a bad release.
            require(not linklike(hold), '回退记录路径异常')
            record=Path(tmp)/'hold'
            skipped=max(old,hold.read_text(encoding='ascii'),key=release_version) if hold.exists() else old
            record.write_text(skipped,encoding='ascii')
            record.replace(hold)
        backup=switch(live,stage,backups,new,before)
        return {**info,'installed':new, 'status':'rolled_back' if action=='rollback' else ('updated' if old else 'installed'),
                'backup':str(backup) if backup else None,'selftest':'passed','local_cases':LOCAL in extras}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['preflight','check','update','status','rollback','recover'])
    p.add_argument('--offline',action='store_true',help='仅验证本机版本并返回任务正文，不联网')
    p.add_argument('--archive',type=Path,help='用户指定的本地 ZIP，必须同时给出 --sha256')
    p.add_argument('--sha256',help='限定发行包 SHA-256')
    args=p.parse_args()
    try:
        require(sys.version_info>=(3,10), '需要 Python 3.10 或更新版本')
        if args.action=='preflight':
            installed=Path.home()/'.workbuddy'/'skills'/NAME/'scripts'/'update_skill.py'
            require(Path(__file__).absolute()==installed, '当前不是默认个人安装位置，停止以免更新其他副本')
            os.chdir(Path.home())
        result=execute(args.action,Path.home(),args.archive,args.sha256,offline=args.offline)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except (ValueError,OSError,TypeError,KeyError,RuntimeError,zipfile.BadZipFile,subprocess.SubprocessError) as e:
        print('操作未完成，请核实本机目录和备份。'+str(e),file=sys.stderr)
        return 1
    return 0

if __name__=='__main__':
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,'reconfigure'):
            stream.reconfigure(encoding='utf-8',errors='replace')
    sys.exit(main())
