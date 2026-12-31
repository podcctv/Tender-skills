"""仅在本机对账兼容格式历史包的三张 CSV 与落盘文件。Python 3.10+。"""
import argparse
import csv
import errno
import hashlib
import io
import json
import re
import stat
import sys
from collections import Counter, defaultdict
from pathlib import Path, PureWindowsPath

SCHEMA = {
    '01_政策清单.csv': '资料ID 标题 效力状态 效力核验 正文状态 正文文件 附件数 已下载附件 归档目录',
    '02_政策线索清单.csv': '标题 类型 URL',
    '05_附件核验记录.csv': '资料ID 政策标题 状态 文件路径 SHA256',
}


def parts(value):
    seq = value.replace('\\', '/').split('/')
    if any(s in ('', '.', '..') or s.endswith((' ', '.')) or
           re.search(r'[:\x00-\x1f]', s) or PureWindowsPath(s).is_reserved() for s in seq):
        raise ValueError('拒绝不安全的相对路径')
    return tuple(seq)


def safe_file(root, name):
    path = root
    for segment in parts(name):
        path = path / segment
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('拒绝链接或重解析点')
    if not stat.S_ISREG(info.st_mode) or not path.resolve(strict=True).is_relative_to(root):
        raise ValueError('非包内普通文件')
    return path


def table(root, name):
    try:
        raw = safe_file(root, name).read_bytes()
    except FileNotFoundError:
        raise ValueError(f'缺少必需文件 {name}。请指定三张表所在的已解压目录。') from None
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = raw.decode('gb18030')
    reader = csv.DictReader(io.StringIO(text, newline=''), strict=True)
    fields = reader.fieldnames or []
    missing = set(SCHEMA[name].split()) - set(fields)
    if missing or len(set(fields)) != len(fields):
        raise ValueError(f'{name} 列名重复或缺失 {sorted(missing)}')
    rows = []
    for row in reader:
        if None in row or None in row.values():
            raise ValueError(f'{name} 第 {reader.line_num} 行列数异常')
        rows.append({k: v.strip() for k, v in row.items()})
    return rows


def digest(root, name):
    if not name:
        return '未列路径', ''
    try:
        path = safe_file(root, name)
        h = hashlib.sha256()
        with path.open('rb') as f:
            data = f.read(65536)
            if not data or not data.strip():
                return '空文件或开头全空白待核', ''
            if data.lstrip().lower().startswith((b'<!doctype html', b'<html')):
                return '疑似网页须复查', ''
            h.update(data)
            for chunk in iter(lambda: f.read(1024 * 1024), b''):
                h.update(chunk)
        return '可读', h.hexdigest()
    except FileNotFoundError:
        return '本目录未找到', ''
    except ValueError:
        return '不安全路径', ''
    except OSError as e:
        return ('路径过长' if e.errno == errno.ENAMETOOLONG or
                getattr(e, 'winerror', None) == 206 else '读取错误'), ''


def audit(root):
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError('请提供已解压的目录，不接受压缩文件')
    csv.field_size_limit(16 * 1024 * 1024)
    policies, leads, files = [table(root, n) for n in SCHEMA]
    if not policies:
        raise ValueError('主表只有表头，无资料可核查')
    ids, owners, bodies, validity, issues = defaultdict(list), defaultdict(list), Counter(), Counter(), []

    def note(sheet, i, row, reason):
        issues.append([sheet, i, row.get('资料ID', ''), reason])

    for i, r in enumerate(policies, 1):
        key, title = r['资料ID'], r['标题']
        if key:
            ids[key].append([i, title])
        if not key or not title:
            note('01', i, r, '资料ID或标题为空')
        else:
            owners[key, title].append(i)
        state, _ = digest(root, r['正文文件'])
        bodies[state] += 1
        if state != '可读' or r['正文状态'] != 'extracted':
            note('01', i, r, '正文 ' + state + ' / ' + r['正文状态'])
        flag = r['效力核验'] or '空白'
        validity[flag] += 1
        if flag != '已核' or '未标示废止' in r['效力状态']:
            note('01', i, r, '效力复核 ' + flag + ' / ' + r['效力状态'])

    repeats = {k: v for k, v in ids.items() if len(v) > 1}
    registered, downloaded, local, pairing = Counter(), Counter(), Counter(), Counter()
    digests, paths, cache = set(), set(), {}
    files_status = Counter()
    for i, r in enumerate(files, 1):
        key, title, path = r['资料ID'], r['政策标题'], r['文件路径']
        ok = r['状态'] == 'downloaded'
        files_status[r['状态'] or '空白'] += 1
        matched = owners.get((key, title), [])
        if len(matched) != 1:
            reason = ('ID与标题对应多行' if matched else
                      'ID与标题不匹配' if key in ids else '无对应主表ID')
        else:
            n = matched[0]
            registered[n] += 1
            downloaded[n] += int(ok)
            reason = ''
            if path:
                try:
                    folder = parts(policies[n-1]['归档目录'])
                    if parts(path)[:len(folder)] != folder:
                        reason = '文件路径与归档目录不符'
                except ValueError:
                    reason = '路径或归档目录不安全'
        if reason:
            pairing[reason] += 1
            note('05', i, r, reason)
        if not ok:
            note('05', i, r, '未登记下载成功 ' + r.get('字节级核验/备注', r['状态']))
            continue
        if path not in cache:
            cache[path] = digest(root, path)
        state, sha = cache[path]
        if sha:
            expected = r['SHA256'].lower()
            if not re.fullmatch('[0-9a-f]{64}', expected):
                state = '缺少合法SHA256'
            elif sha != expected:
                state = '摘要不符'
            else:
                state = '摘要相符'
                paths.add(parts(path))
                digests.add(sha)
        local[state] += 1
        if state != '摘要相符':
            note('05', i, r, state)

    differences = 0
    for i, r in enumerate(policies, 1):
        if (str(registered[i]), str(downloaded[i])) != (r['附件数'], r['已下载附件']):
            differences += 1
            note('01', i, r, f'附件登记数/已下载数与05表不一致，按ID和标题关联得到 {registered[i]}/{downloaded[i]}')
    report = {
        '范围': '本地历史包。仅对账，不判政策效力、语义完整性或全网召回。序号按表头后的数据记录计，起始为1。',
        '主表行': len(policies), '非空资料ID数': len(ids), '重复ID及序号标题': repeats,
        '同ID不同标题': [k for k, rows in repeats.items() if len({v[1] for v in rows}) > 1],
        '线索行': len(leads), '线索非空URL去重数': len({r['URL'] for r in leads if r['URL']}),
        '正文登记': Counter(r['正文状态'] or '空白' for r in policies), '正文文件实查': bodies,
        '效力核验登记': validity,
        '待核却标现行有效': sum(r['效力核验'] == '待核' and r['效力状态'].startswith('现行有效') for r in policies),
        '已核但含未标示废止': sum(r['效力核验'] == '已核' and '未标示废止' in r['效力状态'] for r in policies),
        '附件登记行': len(files), '附件登记状态': files_status, '归属异常行': sum(pairing.values()),
        '归属问题': pairing, '附件数量不符主表行': differences,
        '登记下载成功非空路径数': len({p.replace('\\', '/') for p in cache if p}),
        '登记下载成功合法摘要数（去重）': len({r['SHA256'].lower() for r in files
                                      if r['状态'] == 'downloaded' and re.fullmatch('[a-fA-F0-9]{64}', r['SHA256'])}),
        '登记下载成功行实查': local, '摘要相符路径数': len(paths), '摘要相符内容数': len(digests),
        '待核事项数（可重叠，另见重复ID）': len(issues),
    }
    return report, issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--out', type=Path, help='附逐项待核清单，仅新建 JSON，父目录须已存在')
    args = parser.parse_args()
    try:
        report, issues = audit(args.directory)
        if args.out:
            if args.out.suffix.lower() != '.json' or args.out.is_reserved() or ':' in args.out.name:
                raise ValueError('输出文件应为普通 .json 文件')
            with args.out.open('x', encoding='utf-8') as stream:
                json.dump({**report, '待核明细（表号、数据序号、资料ID、事项）': issues},
                          stream, ensure_ascii=False, indent=2)
        print(json.dumps(report, ensure_ascii=False, separators=(',', ':')))
    except FileExistsError:
        parser.error('输出文件已存在，未覆盖，请更换文件名')
    except (OSError, ValueError, csv.Error) as e:
        parser.error(str(e))


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='backslashreplace')
    main()
