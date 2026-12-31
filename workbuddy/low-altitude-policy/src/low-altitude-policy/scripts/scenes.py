"""Local review of scene lists. Never emit a quotation, filename, URL or contact to reports."""
def _scenes_parser(sub):
    modes = sub.add_parser('scenes', help='本机逐页定位场景清单，复核并脱敏分流').add_subparsers(
        dest='scenes_cmd', required=True)
    for name in ('extract', 'review', 'demo', 'selftest'):
        p = modes.add_parser(name)
        if name == 'extract':
            p.add_argument('source', type=Path, help='授权的本机 PDF 或 UTF-8 分页文本')
            p.add_argument('--join', action='append', default=[], help='同条跨行，例如 25:4-7，可多次给出')
            for switch in ('supply', 'demand', 'opportunity'):
                p.add_argument('--' + switch, default='', help='页码范围，例如 1-24,26')
        if name == 'review':
            p.add_argument('manifest', type=Path)
        if name != 'selftest':
            p.add_argument('--out', required=True, type=Path)


def _scenes_text(source):
    """Hash and read the same bytes. PDF content never goes on the command line."""
    import subprocess
    _board_check(source.suffix.lower() in ('.pdf', '.txt') and _guard_path(source).is_file()
                 and 0 < source.stat().st_size <= 256 * 1024**2, '仅处理 256 MiB 内的本地 PDF 或分页 TXT')
    data = source.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if source.suffix.lower() == '.pdf':
        _board_check(data.startswith(b'%PDF-'), '非 PDF，核对是否下载到拦截页')
        try:
            result = subprocess.run(['pdftotext', '-enc', 'UTF-8', '-layout', '-', '-'],
                                    input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    check=True, timeout=90)
        except (OSError, subprocess.SubprocessError):
            raise ValueError('本机 pdftotext 不可用或解析失败，请改用授权的分页 TXT 并核原页') from None
        data = result.stdout
    _board_check(len(data) <= 16 * 1024**2 and b'\0' not in data, '文本内容异常或过长，须分册复核')
    try:
        text = data.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
    except UnicodeError:
        raise ValueError('转写需要 UTF-8 文本') from None
    pages = text.removesuffix('\f').split('\f')
    _board_check(len(pages) <= 2000 and text.count('\n') <= 100000, '请先按册拆分')
    return sha, [page.split('\n') for page in pages]


def _scenes_sections(total, supply, demand, opportunity):
    assigned = {}
    for spec, label in ((supply, '能力清单'), (demand, '需求清单'), (opportunity, '城市机会清单')):
        if not spec:
            continue
        for item in spec.split(','):
            _board_check(re.fullmatch(r'[1-9]\d{0,3}(?:-[1-9]\d{0,3})?', item), '页码须为正整数或起止区间')
            bounds = list(map(int, item.split('-')))
            _board_check(bounds[0] <= bounds[-1] <= total, '页码区间越界或倒置')
            for page in range(bounds[0], bounds[-1] + 1):
                _board_check(page not in assigned, '页码分区重叠，混排请留空后逐条判读')
                assigned[page] = label
    return [assigned.get(i, '待判') for i in range(1, total + 1)]


def _scenes_signal(text, section):
    compact = re.sub(r'\s+', '', text)
    tags = list(_priority_matches(dict(标题=compact)))
    sell = re.search(r'能力清单|供应商|产品推介|宣传手册|可提供|专业提供|主营|解决方案供应|服务商|供给方|供应能力', compact)
    buy = re.search(r'需求方|需求单位|项目需求|需求内容|需求描述|拟(?:采购|建设|引入|购置)|需(?:采购|配置|引进|建设)|征集方案', compact)
    if re.search(_priority_negative + r'|无需求|暂无需求|需求取消|停止征集|已终止|已完成采购|已中标|已成交', compact):
        kind = '待判'
    elif section == '能力清单' or sell:
        kind = '待判' if buy else '能力'
    elif (section == '需求清单' or buy) and not re.fullmatch(r'.{0,32}(?:需求|机会)清单', compact):
        kind = '需求'
    else:
        kind = '待判'
    return kind, tags


def _scenes_extract(source, folder, supply='', demand='', opportunity='', join=()):
    source, folder = Path(source), Path(folder)
    _board_check(folder.parent.resolve() == source.parent.resolve(), '请在原件同级新建私有草稿目录')
    sha, pages = _scenes_text(source)
    sections = _scenes_sections(len(pages), supply, demand, opportunity)
    spans = {}
    for spec in join:
        m = re.fullmatch(r'([1-9]\d{0,3}):([1-9]\d{0,5})-([1-9]\d{0,5})', spec)
        _board_check(m, '合并行请用 页:起行-末行')
        page, start, end = map(int, m.groups())
        _board_check(page <= len(pages) and start < end <= len(pages[page - 1])
                     and pages[page - 1][start - 1].strip() and pages[page - 1][end - 1].strip(),
                     '合并行首尾须有内容且在同一页内')
        for n in range(start, end + 1):
            _board_check((page, n) not in spans, '合并行重复')
            spans[page, n] = end if n == start else 0
    rows = []
    blanks = []
    for page, lines in enumerate(pages, 1):
        if not any(line.strip() for line in lines):
            blanks.append(page)
        for n, line in enumerate(lines, 1):
            end = spans.get((page, n), n)
            if not line.strip() or not end:
                continue
            segment = lines[n - 1:end]
            kind, tags = _scenes_signal(' '.join(segment), sections[page - 1])
            rows.append(dict(页码=page, 行号=n, 末行=end, 定位摘要=_fp(segment), 建议分类=kind,
                             方向=tags, 条目号='', 分类='待判', 行政代码='', 实施地区='', 原文已核=False,
                             实施地已核=False, 需求方已核=False, 核验日=''))
    demo = any('【虚构演练】' in line for page in pages for line in page)
    private = dict(格式='policy-scene-input-1', 虚构示例=demo, 文件名=source.name, 原件摘要=sha,
                   清单号='', 日期='', 区划年=2026, 来源已核=False, 页区=sections, 空白或待识别页=blanks, 条目=rows)
    folder.mkdir(mode=0o700, exist_ok=False)
    path = folder / '场景清单.json'
    write(path, private)
    return path


def _scenes_date(value):
    try:
        return iso(value)
    except ValueError:
        return None


def _scenes_review(path):
    path = _guard_path(Path(path))
    try:
        obj = read(path)
    except (ValueError, OSError):
        raise ValueError('场景清单 JSON 不可读或有重复键') from None
    _board_check(isinstance(obj, dict) and obj.get('格式') == 'policy-scene-input-1'
                 and type(obj.get('虚构示例')) is bool and isinstance(obj.get('条目'), list),
                 '需要本地场景清单和明确的演练标记')
    name = obj.get('文件名')
    _board_check(isinstance(name, str) and name and not re.search(r'[/\\:\x00-\x1f]', name)
                 and name == Path(name).name, '仅接受原件文件名')
    source = path.parent.parent / name
    sha, pages = _scenes_text(source)
    _board_check(sha == obj.get('原件摘要'), '原件摘要变更，先对新版重新提取复核')
    demo = obj['虚构示例']
    _board_check(demo or not any('【虚构演练】' in line for page in pages for line in page),
                 '演练清单不得改作真实输入')
    sections = obj.get('页区')
    _board_check(isinstance(sections, list) and len(sections) == len(pages)
                 and all(s in ('能力清单', '需求清单', '城市机会清单', '待判') for s in sections),
                 '页区缺失或与原件不符')
    year = obj.get('区划年')
    _board_check(type(year) is int and 2023 <= year <= 2026, '区划年份不支持')
    nodes, lookup = _marketarea_locations(year)
    published = _scenes_date(obj.get('日期'))
    result = dict(格式='policy-scenes-1', 虚构示例=demo, 需求=[], 能力=[], 待核=[],
                  空白或待识别页=[i for i, lines in enumerate(pages, 1) if not any(line.strip() for line in lines)],
                  允许对外=False, 原件摘要=sha, 页数=len(pages))
    seen, used = set(), set()
    for row in obj['条目']:
        _board_check(isinstance(row, dict), '条目须为对象')
        page, start = row.get('页码'), row.get('行号')
        end = row.get('末行', start)
        _board_check(all(type(x) is int for x in (page, start, end)) and 1 <= page <= len(pages)
                     and 1 <= start <= end <= len(pages[page - 1]), '原件页行定位越界')
        lines = pages[page - 1][start - 1:end]
        loc = f'第{page}页第{start}行' + (f'至{end}行' if end != start else '')
        _board_check(not any((page, n) in used for n in range(start, end + 1)), '条目页行重叠，禁止重复计入')
        used.update((page, n) for n in range(start, end + 1))
        _board_check(any(line.strip() for line in lines) and row.get('定位摘要') == _fp(lines),
                     '定位摘要与实际行不符，重新核验原页')
        kind, tags = _scenes_signal(' '.join(lines), sections[page - 1])
        issues = []
        if obj.get('来源已核') is not True or row.get('原文已核') is not True:
            issues.append('待核来源或原文')
        if not tags:
            issues.append('未匹配低空产品方向')
        if kind == '待判' or kind != row.get('分类'):
            issues.append('供需不明、否定表述或分类冲突')
        if kind == '需求' and row.get('需求方已核') is not True:
            issues.append('待核买方及需求性质')
        code, note = _marketarea_resolve(row, nodes, lookup)
        if (row.get('实施地已核') is not True or note or code in ('UNPLACED', _CAT_ROOT)
                or code != row.get('行政代码') or nodes[code]['路径'] != row.get('实施地区')):
            issues.append('待核实施地区及代码')
        checked = _scenes_date(row.get('核验日'))
        if not published or not checked or checked < published:
            issues.append('待核发布日期与核验日')
        keys = [obj.get('清单号'), row.get('条目号')]
        if not all(isinstance(x, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,64}', x) for x in keys):
            issues.append('待补稳定清单号及条目号')
        else:
            _board_check(tuple(keys) not in seen, '同册条目号冲突，先核对版本')
            seen.add(tuple(keys))
        if issues:
            result['待核'].append(dict(定位=loc, 建议分类=kind, 方向=tags, 问题=issues, 已核=False,
                                      可信度='C 待核', 虚构示例=demo))
            continue
        item = dict(线索号='SC' + _fp([demo, *keys])[:24], 标题='低空' + kind + ' · ' + ' / '.join(tags),
                    行政代码=code, 实施地区=nodes[code]['路径'], 日期=published.isoformat(),
                    核验日=checked.isoformat(), 方向=tags, 原件摘要=sha, 定位=loc,
                    已核=True, 虚构示例=demo, 可信度='B 已核场景线索', 允许对外=False,
                    证据形式='PDF原件' if source.suffix.lower() == '.pdf' else '分页转写')
        item['核验指纹'] = _fp(item)
        result[kind].append(item)
    result['未纳入文本行'] = sum(1 for i, lines in enumerate(pages, 1) for j, text in enumerate(lines, 1)
                              if text.strip() and (i, j) not in used)
    result['允许自动结案'] = False
    for bucket in ('需求', '能力', '待核'):
        result[bucket].sort(key=lambda r: r.get('线索号', r['定位']))
    return result


def _scenes_demo(folder):
    root = Path(folder)
    root.mkdir(parents=True, exist_ok=False)
    source = root / 'example.txt'
    source.write_text('【虚构演练】可提供低空无人机机巢\f【虚构演练】拟采购无人机巡检服务\n'
                      '【虚构演练】暂无需求 无人机航测 联系电话 000-00000000\n', encoding='utf-8')
    path = _scenes_extract(source, root / '私有', supply='1', demand='2')
    draft = read(path)
    draft.update(来源已核=True, 清单号='SIM-001', 日期='2026-12-20')
    for i, row in enumerate(draft['条目'], 1):
        row.update(条目号='R' + str(i), 原文已核=True, 实施地已核=True, 需求方已核=i > 1,
                   行政代码='330604', 实施地区='浙江省/绍兴市/上虞区', 核验日='2026-12-28',
                   分类='能力' if i == 1 else '需求')
    path = root / '私有' / '复核清单.json'
    write(path, draft)
    return path


def _scenes_run(a):
    if a.scenes_cmd == 'extract':
        path = _scenes_extract(a.source, a.out, a.supply, a.demand, a.opportunity, a.join)
        obj = read(path)
        return dict(状态='仅生成本机草稿，未核验', 虚构示例=obj['虚构示例'], 页数=len(obj['页区']), 候选行数=len(obj['条目']),
                    空白或待识别页=obj['空白或待识别页'], 允许对外=False)
    if a.scenes_cmd == 'selftest':
        with tempfile.TemporaryDirectory() as tmp:
            report = _scenes_review(_scenes_demo(Path(tmp) / 'demo'))
            _board_check([len(report[k]) for k in ('需求', '能力', '待核')] == [1, 1, 1]
                         and '000-00000000' not in str(report), '分流或隐私自检失败')
            return dict(状态='通过', 虚构示例=True, 需求=1, 能力=1, 待核=1, 允许对外=False)
    if a.scenes_cmd == 'demo':
        a.out.mkdir(mode=0o700, parents=True, exist_ok=False)
        path = _scenes_demo(a.out / '演练')
    else:
        path = a.manifest
    report = _scenes_review(path)
    if a.scenes_cmd != 'demo':
        a.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    write(a.out / '场景复核.json', report)
    fields = '虚构示例 线索号 标题 行政代码 实施地区 日期 核验日 方向 可信度 定位 原件摘要 核验指纹 问题 允许对外'.split()
    for kind in ('需求', '能力', '待核'):
        _catalog_csv(a.out / (kind + '.csv'), fields, [
            ['、'.join(r[k]) if isinstance(r.get(k), list) else r.get(k, False if k == '允许对外' else '')
             for k in fields] for r in report[kind]])
    return dict(虚构示例=report['虚构示例'], 需求=len(report['需求']), 能力=len(report['能力']),
                待核=len(report['待核']), 未纳入文本行=report['未纳入文本行'],
                空白或待识别页=report['空白或待识别页'], 允许对外=False, 允许自动结案=False)
