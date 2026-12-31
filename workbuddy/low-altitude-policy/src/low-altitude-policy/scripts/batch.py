#!/usr/bin/env python3
"""离线生成待查任务，核对进度、版本及证据，导出分表。仅使用标准库。"""
import argparse,csv,hashlib,itertools,json,os,re,shutil,stat,sys,tempfile
from datetime import date,datetime,timezone
from pathlib import Path
from urllib.parse import urlsplit
from collections import Counter

REF=Path(__file__).resolve().parents[1]/"references"
FIELDS={
'检索日志':'任务号 状态 入口 实际检索词 末页确认 候选数 已处置数 证据 失败原因 下一步',
'文件版本':'版本号 文件号 地区 标题 制发机关 本件文号 引用文号 文种 专项属性 成文 印发 公布 网页发布 施行 届满 状态 效力依据 原文链接 原件定位 正文 应取附件数 原件路径 摘要值 大小 发文地区 发文层级 公开归档',
'附件':'附件号 版本号 名称 角色 链接 状态 路径 定位 摘要值 大小 可读性 完整性 公开归档',
'条款':'条款号 版本号 附件号 位置 原文短摘 主体 行为 条件 例外',
'任务指标':'指标号 条款号 牵头单位 配合单位 动作 年份 指标 比较符 数值 单位 计划或实绩 累计口径',
'资金批次':'记录号 条款号 批次 对象 标准 上限 费用发生期 申报起止 地方截止 阶段 金额 单位',
'项目事件':'事件号 条款号 项目号 项目名称 采购人 标包 轮次 日期 阶段 金额 单位',
'引用关系':'关系号 起点版本 终点版本 关联类型 依据条款 引用日 结论 待补对象 证据',
'复核队列':'缺口号 对象 问题 状态 证据 责任人 下一步 复查日',
'售前研判':'研判号 条款号 政策事实 适配建议 待访谈事项 责任单位',
}
def read(p):
    def unique(pairs):
        out={}
        for k,v in pairs:
            if k in out:raise ValueError('JSON 键重复 '+k)
            out[k]=v
        return out
    return json.loads(p.read_text(encoding='utf-8-sig'),object_pairs_hook=unique)
def write(p,o):
    with p.open('x',encoding='utf-8') as f:
        json.dump(o,f,ensure_ascii=False,indent=2)
        f.write('\n')
def validurl(s):
    try:
        if not isinstance(s,str) or any(c.isspace() for c in s):return False
        u=urlsplit(s)
        return u.scheme in ('https','http') and bool(u.hostname) and u.username is None
    except ValueError:return False
def iso(s):
    if not isinstance(s,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',s):return None
    return date.fromisoformat(s)
def present(x):
    return isinstance(x,str) and x.strip() not in ('','未知','待补','待查','待核','无','待填','-','—','null')
def count(x):return type(x) is int and x>=0
def digest(d):
    return hashlib.sha256(json.dumps(d,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()[:20]
def plan(a):
    keys={}
    for line in (REF/'search.md').read_text(encoding='utf-8').splitlines():
        if line.startswith('| Q-'):
            k,dirn,terms,note=[s.strip() for s in line.strip('|').split('|')]
            keys[k]=(dirn,terms)
    keys['X1']=('综合文件','政府工作报告 / 重大项目计划 / 专项资金 / 规划纲要')
    keys['X2']=('时效核验','现行有效文件目录 / 规范性文件清理结果 / 修改 / 废止 / 续期')
    start,end=iso(a.start),iso(a.as_of)
    if not start or not end or start>end: raise ValueError('日期须为 YYYY-MM-DD 且起点不晚于基准日')
    nodes={}
    for s in a.region:
        parts=[p.strip() for p in s.split('/')]
        if any(not p for p in parts): raise ValueError('地区路径含空层级')
        if parts[0]=='国家':parts=parts[1:]
        nodes['国家']=None
        for i in range(len(parts)):nodes['/'.join(parts[:i+1])]=None
    groups=list(dict.fromkeys(a.group+['X1','X2']))
    if set(groups)-keys.keys():raise ValueError('未知检索组 '+str(sorted(set(groups)-keys.keys())))
    if len(nodes)*len(groups)>10000:raise ValueError('本次规模超过1万组合，请拆为多个区域批次')
    tasks=[]
    for node in sorted(nodes):
        for g in sorted(groups):
            tasks.append(dict(任务号=f'S{len(tasks)+1:04}',地区=node,检索组=g,方向=keys[g][0],种子词=keys[g][1]))
    base={'模式':a.mode,'开始':a.start,'基准日':a.as_of,'时区':'Asia/Shanghai','主题':a.topic,'地区与检索组':tasks}
    scope=digest(base)
    data={'范围号':scope,**{k:[] for k in FIELDS}}
    for t in tasks:
        row=dict.fromkeys(FIELDS['检索日志'].split(),None)
        row.update(任务号=t['任务号'],状态='未查',末页确认=False)
        data['检索日志'].append(row)
    a.out.mkdir(parents=True,exist_ok=False)
    write(a.out/'plan.json',dict(范围号=scope,**base))
    write(a.out/'results.json',data)
    write(a.out/'栏目任务.json',{'范围号':scope,'子任务':[]})
    return dict(范围号=scope,地区数=len(nodes),计划组合=len(tasks),状态='仅排程，尚未联网检索',目录=str(a.out))



def _evidence_snapshot(folder, relative, *, hash_bytes=True):
    if not isinstance(relative, (str, Path)) or not str(relative).strip():
        raise ValueError('缺少批次内证据相对路径')
    rel = str(relative).replace('\\', '/')
    parts = rel.split('/')
    if any(not part or part.endswith((' ', '.')) or re.search(r'[:\x00-\x1f]', part)
           or re.fullmatch(r'(?i)(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?', part)
           for part in parts):
        raise ValueError('证据路径须为批次内相对路径，不得含绝对路径、上级路径或设备名')
    try:
        root = Path(folder)
        p = root
        for i, part in enumerate([''] + parts):
            p = p / part
            info = p.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise ValueError('证据路径含链接或重解析点')
            if i < len(parts) and not stat.S_ISDIR(info.st_mode):
                raise ValueError('证据父目录异常')
        if not p.resolve(strict=True).is_relative_to(root.resolve(strict=True)):
            raise ValueError('证据路径超出批次目录')
        if not stat.S_ISREG(info.st_mode) or not info.st_size:
            raise ValueError('证据文件为空或并非常规文件')
        flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
        with os.fdopen(os.open(p, flags | getattr(os, 'O_NONBLOCK', 0)), 'rb') as f:
            if not os.path.samestat(info, os.fstat(f.fileno())):
                raise ValueError('证据文件已被替换，请重核')
            head = f.read(65536)
            if not head:
                raise ValueError('证据无可读取字节')
            if not hash_bytes:
                return {}, head, b''
            h = hashlib.sha256(head)
            size = len(head)
            tail = head
            for block in iter(lambda: f.read(1024*1024), b''):
                h.update(block)
                size += len(block)
                tail = tail[-65557:] + block[-65557:]
            after = p.lstat()
            if (not os.path.samestat(info, after) or size != info.st_size or
                    after.st_mtime_ns != info.st_mtime_ns or after.st_size != size):
                raise ValueError('核验期间文件变化，请重核')
            return {'路径': rel, '大小': size, '摘要值': h.hexdigest()}, head, tail[-65557:]
    except (OSError, RuntimeError) as exc:
        raise ValueError('证据文件不存在、不可读或路径异常') from exc


def file_facts(folder, relative):
    """计算真实字节数和 SHA-256，读取成功不代表文件内容已核。"""
    return _evidence_snapshot(folder, relative)[0]


def _content_warning(facts, head, tail):
    """筛查明显格式错误，完整可读性仍需打开原件、逐页核实。"""
    ext = Path(facts['路径']).suffix.lower()
    start = head.removeprefix(b'\xef\xbb\xbf').lstrip()
    if ext == '.pdf' or start.startswith(b'%PDF-'):
        if (not re.match(rb'%PDF-\d\.\d', start)
                or not re.search(rb'\d{1,12}\s{1,64}\d{1,8}\s{1,64}obj\b', head)
                or b'%%EOF' not in tail):
            return 'PDF 文件头、对象或结束标记异常'
        return None
    if ext in ('.zip', '.docx', '.xlsx', '.pptx', '.ofd', '.docm', '.xlsm', '.pptm'):
        if not head.startswith(b'PK\x03\x04') or b'PK\x05\x06' not in tail:
            return '压缩包或文档容器格式异常，需另核文件类型及可读性'
        return None
    if not start.strip(b'\x00\r\n\t ') and len(head) == facts['大小']:
        return '证据文件无有效内容'
    if head.startswith((b'\xff\xd8\xff', b'\x89PNG\r\n\x1a\n', b'GIF8', b'\xd0\xcf\x11\xe0',
                        b'Rar!\x1a\x07', b'7z\xbc\xaf\x27\x1c')):
        if ext in ('.html', '.htm', '.txt'):
            return '正文文件与实际格式不符，需核对'
        return None
    # 仅在页面标题或正文开头判断拦截页，避免误伤含“登录申报”字样的政策。
    if head.startswith((b'\xff\xfe', b'\xfe\xff')):
        text = head.decode('utf-16', errors='replace')
    else:
        try:
            text = head.decode('utf-8-sig')
        except UnicodeDecodeError as exc:
            # 前缀恰好切在多字节字符中间时仍保留 UTF-8。
            codec = 'utf-8-sig' if exc.reason == 'unexpected end of data' else 'gb18030'
            text = head.decode(codec, errors='replace')
    title = re.search(r'<title\b[^>]*>([^<]*)', text, re.I)
    visible = re.sub(r'<(script|style|head)\b[^>]*>.*?</\1\s*>|<!--.*?-->', ' ', text, flags=re.I | re.S)
    visible = ' '.join(re.sub(r'<[^<>]+>', ' ', visible).split())
    if not visible and len(head) == facts['大小'] and not re.search(r'<(?:img|iframe|embed)\b', text, re.I):
        return '未发现可核对的内容'
    error = (r'^(?:40[134]|429|50[0-4])(?:\b|错误)|^(?:access denied|forbidden|not found|bad gateway|'
             r'sign in|log ?in|captcha|请先登录|请登录后|登录后可|用户登录|统一身份认证|安全验证|'
             r'人机验证|访问受限|禁止访问|请求过于频繁|页面不存在|网页无法访问|网站维护中|系统错误|'
             r'您(?:所)?访问的(?:页面|网页|资源)(?:不存在|已删除|已失效))')
    if any(re.search(error, value.strip(), re.I) for value in (title[1] if title else '', visible)):
        return '疑似错误、登录或访问限制页面，需重取原件'
    if ext in ('.doc', '.xls', '.ppt', '.jpg', '.jpeg', '.png', '.rar', '.7z') and re.match(
            r'\s*<(?:!doctype\s+html|html|head|body)\b', text, re.I):
        return '下载内容为网页，需核实实际文件格式'
    return None


def evidence_issues(folder, row, kind):
    """核对证据位置及真实字节。内嵌附件以宿主原件的路径和摘要配合具体定位。"""
    field = {'检索': '证据', '附件': '路径', '文件版本': '原件路径'}[kind]
    try:
        facts, head, tail = _evidence_snapshot(folder, row.get(field), hash_bytes=kind != '检索')
    except ValueError as exc:
        return [f'{field}：{exc}']
    if kind == '检索':
        return []
    issues = []
    if str(row.get('摘要值', '')).lower() != facts['摘要值']:
        issues.append('缺少 SHA-256 或与本地证据不一致')
    size = row.get('大小')
    if size is not None and (type(size) is not int or size != facts['大小']):
        issues.append('大小应为原件实际字节数')
    warning = _content_warning(facts, head, tail)
    if warning:
        issues.append(warning)
    if kind == '附件':
        if row.get('可读性') != '可读' or row.get('完整性') != '完整':
            issues.append('附件须另核可读性和完整性')
        if not isinstance(row.get('定位'), str) or row['定位'].strip() in ('', '待核', '待补', '未知', '无', '-'):
            issues.append('附件缺少原件定位')
    return issues



# These patterns flag possible misassignment. An absence of flags never proves coverage.
_GROUP_SIGNALS = {
    'Q-A01': '飞行管理|航空器管理条例', 'Q-A02': '公共安全|治安管理',
    'Q-A03': '促进条例|发展条例', 'Q-A04': '通用航空|通航|机场管理',
    'Q-A05': '合格证|操控员|运营许可|责任保险', 'Q-A06': '实名登记|运行识别|远程识别',
    'Q-A07': '飞行动态|数据报送', 'Q-A08': '运行控制|无人机云',
    'Q-A09': '适航|型号合格|生产许可', 'Q-A10': '适飞|空域|公布通告',
    'Q-A11': '临时管控|低慢小|禁飞|净空', 'Q-A12': '飞行服务|飞服站|报批',
    'Q-A13': '反制|公共安全', 'Q-A14': '气象|预警|停飞',
    'Q-B01': '行动计划|行动方案|攻坚方案|专项计划|若干意见',
    'Q-B02': '实施方案|实施意见|行动方案|印发|配套措施|实施细则|若干政策',
    'Q-B03': '十五五|五年规划', 'Q-B04': '工作报告|任务分解|督查',
    'Q-B05': '要素保障|任务分工|责任表|指标表', 'Q-B06': '布局规划|基础设施|建设计划',
    'Q-B07': '通用机场|航线航路|场址', 'Q-B08': '制造|产业集群|装备|适航|产业园|EVTOL',
    'Q-B09': '试点|先飞区|示范区|试验区|考核验收',
    'Q-C01': '5G|通感|智慧低空|基站|通信|感知网', 'Q-C02': '频率|无线电|1[.]4G|专网|公专融合|台站',
    'Q-C03': '智联|智能网联|通信|导航|监视|北斗|气象',
    'Q-C04': '政务|统飞|综合飞一次|统建共用|飞行工单|一飞多用|飞行服务中心|统一调度',
    'Q-C05': '平台|融合运行|综合监管|动态数据|运行服务',
    'Q-C06': '自动机场|无人值守机场|机巢|机库|起降|无人机基站',
    'Q-C07': '跨部门|共享|政务云|接口标准|存量接入', 'Q-C08': '巡检|人工智能|算法识别|边缘计算',
    'Q-C09': '测绘|地理信息|航摄|保密', 'Q-C10': '标准|技术指南',
    'Q-D01': '公路|桥梁|交通执法|巡检', 'Q-D02': '警务|应急|救援|公安|消防|防汛',
    'Q-D03': '治理|巡查|城管|河湖|水利|生态|违建|工地|自然资源',
    'Q-D04': '物流|航线|补贴|配送|寄递', 'Q-D05': '农业|植保|飞防|农机',
    'Q-D06': '文旅|空中游览|营地|景区|载人示范', 'Q-D07': '巡线|电力|管道|港口|水库',
    'Q-E01': '资金|奖补|奖励|补贴|补助|基金|贴息|管理办法|兑付|绩效|扶持',
    'Q-E02': '申报|公示|批次|延期|拟支持|下达|兑现|兑付|申领',
    'Q-E03': '重点项目|投资计划|立项|可研|专项债|预算绩效', 'Q-E04': '清单|揭榜|典型案例',
    'Q-E05': '政府购买|服务目录|部门预算|政务航空', 'Q-E06': '采购|招标|中标|履约|续采',
    'Q-E07': '人大|政协|提案|答复|年度总结',
    'Q-F01': '清理|废止|有效|失效|修改|修订|替代|延期|续期|效力',
    'Q-F02': '规范性文件|清理|有效|目录|废止', 'Q-F03': '立法|规划|征求意见|草案',
    'X1': '工作报告|重大项目|重点项目|项目计划|专项资金|规划|纲要|任务分解|预算',
    'X2': '清理|废止|有效|失效|修改|修订|替代|延期|续期|效力|规范性文件',
}


def _region_path(name):
    if not present(name):
        return ''
    return '/'.join(part.strip() for part in name.strip().removeprefix('国家/').split('/'))


def matching_index(tasks):
    """Keep unambiguous full and short area names among siblings in this plan."""
    branches = {}
    regions = {_region_path(task.get('地区')) for task in tasks.values()}
    for region in sorted(regions - {'', '国家'}):
        parent, _, name = region.rpartition('/')
        labels = branches.setdefault(parent, {})
        short = re.sub('特别行政区$|自治区$|自治州$|自治县$|[省市县区旗]$', '', name)
        labels.setdefault(name, set()).add(region)
        if len(short) >= 2 and short not in {'城市', '城区', '新区', '高新', '开发', '建设', '交通', '资源'}:
            labels.setdefault(short, set()).add(region)
    return {parent: {label: next(iter(regions)) for label, regions in labels.items()
                     if len(regions) == 1} for parent, labels in branches.items()}


def matching_issues(task, row, tasks, peers=None):
    """Match by task metadata, never by list order or evidence filename."""
    issues = []
    area = _region_path(task.get('地区'))
    parent, _, leaf = area.rpartition('/')
    group = task.get('检索组')
    if peers is None:
        peers = matching_index(tasks)
    labels = peers.get(parent, {})
    def same_area(value):
        path = _region_path(value)
        return (path == area or path == leaf or labels.get(path) == area
                or (area == '国家' and path == '全国'))

    query = row.get('实际检索词')
    query = query.strip() if present(query) else ''
    if present(row.get('地区')) and not same_area(row['地区']):
        issues.append('地区错配：日志地区与计划不符，计划为' + area)
    elif query and area and area != '国家':
        # A parent name in a query does not attest to any specific child.
        hits = {region for name, region in labels.items() if name in query}
        if hits and area not in hits:
            issues.append('地区错配：计划为' + area + '，检索词仅命中其他同级地区 ' + '、'.join(sorted(hits)))

    if present(row.get('来源地区')) and not same_area(row['来源地区']) and not present(row.get('适用依据')):
        issues.append('来源错配：来源地区不同，请核对本地适用依据并保留本地栏目检索')

    if present(row.get('检索组')) and row['检索组'].strip() != group:
        issues.append('检索组错配：日志检索组与计划不符，计划为' + str(group))
    elif query and group in _GROUP_SIGNALS:
        # Only positive evidence of another subject triggers this heuristic.
        words = re.sub(r'\s+', '', query.upper())
        if not re.search(_GROUP_SIGNALS[group], words):
            hits = [k for k, pattern in _GROUP_SIGNALS.items() if re.search(pattern, words)]
            if hits:
                issues.append('检索组错配：计划为' + group + '，检索词疑似指向 ' + '、'.join(hits) + '，请复核')
    return issues



def channel_record(folder, task, subtask, refs=None):
    """读取一份栏目证据，核对分页连续性和去向。内容真实性仍需回看快照。"""
    from datetime import datetime
    def expect(test, message):
        if not test:
            raise ValueError(message)

    keys = '任务号 子任务号 机关 栏目 文种 起始 截止 适用理由 证据'.split()
    expect(isinstance(subtask, dict) and all(present(subtask.get(k)) for k in keys)
           and validurl(subtask.get('网址')), '栏目任务字段缺失或网址无效')
    expect(subtask['任务号'] == task.get('任务号'), '栏目任务归属不符')
    start, end = iso(subtask['起始']), iso(subtask['截止'])
    expect(start and end and start <= end, '栏目时间片无效')
    facts = file_facts(folder, subtask['证据'])
    doc = read(Path(folder) / facts['路径'])
    expect(isinstance(doc, dict) and all(doc.get(k) == subtask[k] for k in ('任务号', '子任务号')),
           '分页证据与任务号或子任务号不符')
    expect(present(doc.get('实际检索词')), '缺实际检索词')
    pages, stop = doc.get('页次记录'), doc.get('结束方式')
    expect(isinstance(pages, list) and pages, '缺少页次记录')
    expect(stop in ('末页', '时间边界') and present(doc.get('结束依据')), '缺少可定位的结束方式或依据')
    seen, hashes, previous = set(), {facts['摘要值']}, None
    for i, page in enumerate(pages, 1):
        expect(isinstance(page, dict) and count(page.get('页码')) and page['页码'] == i,
               f'页码须从1开始连续且唯一，应为第{i}页')
        stamp = page.get('时间')
        expect(validurl(page.get('网址')) and present(stamp) and re.match(r'^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}', stamp),
               f'第{i}页缺实际网址或查询时间')
        datetime.fromisoformat(stamp.replace('Z', '+00:00'))
        snapshot,head,tail = _evidence_snapshot(folder, page.get('快照'))
        warning = _content_warning(snapshot,head,tail)
        expect(not warning, f'第{i}页快照需复查 {warning}')
        if '快照摘要' in page:
            expect(page['快照摘要']==snapshot['摘要值'],f'第{i}页快照摘要不符')
        expect(snapshot['摘要值'] not in hashes, f'第{i}页快照重复或误用日志')
        hashes.add(snapshot['摘要值'])
        ids = page.get('结果ID')
        expect(isinstance(ids, list) and all(present(k) and k == k.strip() for k in ids),
               f'第{i}页结果ID须为非空文本组成的数组')
        expect(len(ids) == len(set(ids)) and seen.isdisjoint(ids), f'第{i}页结果ID重复，需复查置顶或翻页')
        seen.update(ids)
        if i < len(pages):
            expect(ids and page.get('下一页', True) is True, f'第{i}页已结束或为空，后续页不可信')
        if stop == '时间边界':
            dates = page.get('结果日期')
            expect(ids and isinstance(dates, list) and len(dates) == len(ids),
                   f'按日期截止时第{i}页各结果须有对应日期')
            for value in dates:
                current = iso(value)
                expect(current and (previous is None or current <= previous),
                       f'第{i}页日期缺失或乱序，需继续查到末页')
                previous = current
    if stop == '时间边界':
        expect(previous < start, '末条日期未早于起始日，须继续翻页')
    else:
        expect(pages[-1].get('下一页') is False, '末页须明确记录下一页为 false')
    outcomes = doc.get('去向')
    expect(isinstance(outcomes, dict) and set(outcomes) == seen, '结果ID与去向未逐一对应')
    for key, value in outcomes.items():
        pair = re.split('[:：]', value, maxsplit=1) if isinstance(value, str) else []
        expect(len(pair) == 2 and pair[0] in ('版本', '缺口', '排除') and present(pair[1]),
               f'结果 {key} 缺版本、缺口或排除理由')
        if refs is not None and pair[0] != '排除':
            expect(pair[1].strip() in refs.get(pair[0], ()), f'结果 {key} 未找到对应版本或缺口')
    return doc


def channel_issues(folder, task, row, subtasks, refs=None, records=None):
    """按任务号汇总适用栏目，跨栏目命中同一稳定ID只计一次。"""
    if not isinstance(subtasks, list) or not subtasks:
        return ['缺少适用的栏目任务']
    if not present(task.get('任务号')) or task['任务号'] != row.get('任务号'):
        return ['检索日志与计划任务号不符']
    issues, keys, outcomes = [], set(), {}
    primary = (row.get('入口'), row.get('实际检索词'), row.get('证据'))
    matched = False
    for sub in subtasks:
        sid = sub.get('子任务号') if isinstance(sub, dict) else None
        if not present(sid) or sid in keys:
            issues.append('子任务号缺失或重复')
            continue
        keys.add(sid)
        try:
            doc = records[sid] if records is not None else channel_record(folder, task, sub, refs)
        except (ValueError, OSError, RecursionError) as exc:
            issues.append(f'{sid}：{exc}')
            continue
        if primary == (sub['网址'], doc['实际检索词'], sub['证据']):
            matched = True
        for key, value in doc['去向'].items():
            if outcomes.setdefault(key, value) != value:
                issues.append(f'{sid}：候选 {key} 在各栏目去向冲突')
    if issues:
        return issues
    if not matched:
        issues.append('主入口、实际检索词和证据必须对应同一栏目子任务')
    if any(not count(row.get(k)) or row[k] != len(outcomes) for k in ('候选数', '已处置数')):
        issues.append(f'候选数、已处置数须等于各栏目去重后的结果数 {len(outcomes)}')
    return issues


def load_channels(folder, scope, tasks):
    out = {}
    path = folder/'栏目任务.json'
    if not path.exists():
        return out
    schema = read(path)
    if not isinstance(schema,dict) or schema.get('范围号')!=scope or not isinstance(schema.get('子任务'),list):
        raise ValueError('栏目任务须含同批范围号与子任务数组，请保留旧文件另行转换')
    for c in schema['子任务']:
        if not isinstance(c,dict) or not present(c.get('子任务号')) or c['子任务号'] in out or c.get('任务号') not in tasks:
            raise ValueError('栏目子任务号重复、缺失或不属于本计划')
        out[c['子任务号']]=c
    return out

def check_window(plan, columns):
    # Disjoint years must span the original window for each applicable source.
    windows={}
    for c in columns:
        key=tuple(str(c.get(f,'')) for f in ('机关','栏目','文种'))
        try:
            left,right=iso(c.get('起始')),iso(c.get('截止'))
        except ValueError:
            left=right=None
        if not left or not right or left>right:
            yield '栏目时间片无效 '+c['子任务号']
            continue
        windows.setdefault(key,[]).append((left.toordinal(),right.toordinal()))
    for key, ranges in windows.items():
        pos=iso(plan['开始']).toordinal()
        for left,right in sorted(ranges):
            if left>pos:break
            pos=max(pos,right+1)
        if pos<=iso(plan['基准日']).toordinal():
            yield '栏目时间未覆盖计划区间 '+'/'.join(key)+' '+str(date.fromordinal(pos))

def audit(plan,data,folder=None):
    errors=[];jobs={};table='结构'
    def flag(tag,detail):
        msg=str(tag)+'｜'+detail
        errors.append(msg)
        key=table+':'+str(tag)
        entry=jobs.setdefault(key,{'编号':key,'类别':table,'对象':str(tag),'原因':[]})
        if detail not in entry['原因']:entry['原因'].append(detail)
    def need(row,tag,fields):
        bad=[k for k in fields.split() if not present(row.get(k))]
        if bad:flag(tag,'缺少 '+'、'.join(bad))
    def checkday(v,tag,k):
        if not v:return None
        try:
            y=iso(v)
            if y:return y
        except ValueError:pass
        flag(tag,k+' 日期无法精确核对')
    scope=plan.get('范围号')
    if not scope or scope!=digest({k:v for k,v in plan.items() if k!='范围号'}) or scope!=data.get('范围号'):
        raise ValueError('计划被改动或范围号不一致，停止混批。')
    end=iso(plan['基准日'])
    tasks={r['任务号']:r for r in plan['地区与检索组']}
    if not tasks or len(tasks)!=len(plan['地区与检索组']) or not all(present(k) for k in tasks):
        raise ValueError('计划任务为空或重复')
    indexes={}
    for table,cols in FIELDS.items():
        rows=data.get(table)
        if not isinstance(rows,list) or not all(isinstance(r,dict) for r in rows):
            raise ValueError('缺表或行格式错误 '+table)
        key=cols.split()[0]
        idx=indexes[table]={}
        for i,r in enumerate(rows,1):
            ident=r.get(key)
            if not present(ident):flag(table+str(i),'缺少'+key);continue
            if ident in idx:flag(ident,table+'主键重复')
            idx[ident]=r
    table='检索日志'
    logs=indexes[table]
    refs={'版本':set(indexes['文件版本']),'缺口':set(indexes['复核队列'])}
    repetitions=Counter(r.get('任务号') for r in data[table] if present(r.get('任务号')))
    for key in sorted(set(tasks)^set(logs)):flag(key,'计划与日志不匹配')
    channels=load_channels(folder,scope,tasks) if folder else {}
    grouped={}
    for c in channels.values():grouped.setdefault(c['任务号'],[]).append(c)
    peers=matching_index(tasks)
    done=zero=found=verified=0
    geo=set();groups=set();column_errors={}
    for k,t in tasks.items():
        if k not in logs or repetitions[k]!=1:continue
        r=logs[k];status=r.get('状态')
        n=len(errors)
        def match(row):
            for issue in matching_issues(t,row,tasks,peers):
                flag(k,issue)
                if issue.startswith('地区错配'):geo.add(k)
                if issue.startswith('检索组错配'):groups.add(k)
        match(r)
        children=grouped.get(k,[])
        for issue in check_window(plan,children):flag(k,issue)
        records={}
        for sub in children:
            cid=sub['子任务号']
            try:
                start=len(errors)
                details=channel_record(folder,t,sub,refs)
                records[cid]=details
                match({**sub,'实际检索词':details['实际检索词']})
                if start==len(errors):verified+=1
                else:column_errors[cid]='子任务检索归属须复核'
            except (ValueError,OSError,TypeError,KeyError,RecursionError) as exc:
                column_errors[cid]=str(exc)
                flag(k,cid+' 栏目记录缺失或无效 '+str(exc))
        if status not in ['已查','零结果']:
            flag(k,str(status)+'，保留未完组合')
            continue
        need(r,k,'实际检索词 证据')
        if not validurl(r.get('入口')):flag(k,'缺少实际来源网址')
        if r.get('末页确认') is not True:flag(k,'缺末页或区间终点证据')
        a,b=r.get('候选数'),r.get('已处置数')
        if not count(a) or not count(b) or a!=b or (status=='零结果')!=(a==0):
            flag(k,'候选数、处置数或零结果状态异常')
        if not folder or not children:flag(k,'缺栏目子任务，不能只凭主表确认末页')
        elif not any(c['子任务号'] in column_errors for c in children):
            for issue in channel_issues(folder,t,r,children,refs,records):flag(k,issue)
        if n==len(errors):
            done+=1;zero+=int(a==0);found+=a
    table='结构'
    versions=indexes['文件版本'];attachments=indexes['附件'];clauses=indexes['条款']
    def link(k,target,tbl):
        if not present(target) or target not in indexes[tbl]:
            flag(k,'未能定位'+tbl+'记录 '+str(target));return {}
        return indexes[tbl][target]
    nums=Counter();located=Counter()
    table='附件'
    for k,r in attachments.items():
        v=r.get('版本号')
        if link(k,v,'文件版本'):nums[v]+=1
        need(r,k,'名称 角色')
        if r.get('状态')!='已核':flag(k,'附件待核')
        else:
            need(r,k,'路径 定位')
            if not validurl(r.get('链接')):flag(k,'缺附件链接或宿主页')
            if not folder:flag(k,'未核对附件字节')
            else:
                for issue in evidence_issues(folder,r,'附件'):flag(k,issue)
    table='条款'


    for k,r in clauses.items():
        v=r.get('版本号')
        if link(k,v,'文件版本'):located[v]+=1
        need(r,k,'位置 原文短摘')
        if r.get('附件号'):
            ax=link(k,r['附件号'],'附件')
            if ax.get('版本号')!=v:flag(k,'附件与条款所属版本不同')
    table='文件版本'
    for k,r in versions.items():
        if folder:
            for issue in evidence_issues(folder,r,'文件版本'):flag(k,issue)
        else:flag(k,'未核对原件字节')
        need(r,k,'文件号 地区 标题 制发机关 文种 原件定位')
        if not validurl(r.get('原文链接')):flag(k,'缺正式来源链接')
        if r.get('正文')!='完整' or not located[k]:flag(k,'正文不全或未定位条款')
        if not count(r.get('应取附件数')) or nums[k]!=r.get('应取附件数'):flag(k,'附件应取数不详或数量不符')
        s=checkday(r.get('施行'),k,'施行');e=checkday(r.get('届满'),k,'届满')
        if s and e and e<s:flag(k,'施行晚于届满')
        if r.get('状态') not in ('现行有效','现行','有效','待施行','历史','已废止','部分修改'):flag(k,'状态待核或未知')
        elif r.get('状态')=='待施行' and (not s or s<=end):flag(k,'待施行状态与日期不符或缺施行日')
        else:need(r,k,'效力依据')
        if r.get('状态') in ('现行','现行有效','有效'):
            if re.search('未标示废止|未发现废止|未见废止|未查到废止|未找到废止|未检得废止|未见修改|未检得修改',str(r.get('效力依据'))):
                flag(k,'不能仅凭未见废止确认效力，请复核')
            if (s and s>end) or (e and e<end) or re.search('草案|征求意见稿',str(r.get('标题'))+str(r.get('文种'))):
                flag(k,'现行结论与时间或文种冲突')
    for table in ('任务指标','资金批次','项目事件','售前研判'):
        for k,r in indexes[table].items():
            link(k,r.get('条款号'),'条款')
            if table=='任务指标':need(r,k,'计划或实绩')
            if table in ('资金批次','项目事件'):need(r,k,'阶段')
            if table=='售前研判':need(r,k,'政策事实 适配建议 待访谈事项')
            if r.get('金额') is not None or r.get('数值') is not None:need(r,k,'单位')
    table='引用关系'
    for k,r in indexes['引用关系'].items():
        v1,v2=r.get('起点版本'),r.get('终点版本')
        if r.get('结论')!='已核':flag(k,'关系仍待补或待核');continue
        origin=link(k,v1,'文件版本');link(k,v2,'文件版本')
        cited=checkday(r.get('引用日'),k,'引用日')
        if r.get('关联类型') in ('引用','制定依据','实施依据','落实','申报依据','明示引用','执行依据'):
            start=checkday(origin.get('施行'),k,'上游施行')
            stop=checkday(origin.get('届满'),k,'上游届满')
            if not cited or not start:flag(k,'请核引用时点及上游版本依据')
            elif start>cited or (stop and stop<cited):flag(k,'引用时点与上游文件实施期不符，需核历史版本')
        cl=link(k,r.get('依据条款'),'条款')
        if v1==v2 or cl.get('版本号') not in (v1,v2):flag(k,'关系端点或依据条款错配')
        need(r,k,'关联类型 证据')
        if r.get('关联类型') in ('同主题','相似','推测','主题相关'):flag(k,'仅同主题不足以确认关系')
    table='复核队列'
    for k,r in indexes['复核队列'].items():
        need(r,k,'对象 问题 状态 证据')
        if r.get('状态') not in ('已复核','有据排除','已归并'):
            flag(k,'缺口未关闭');need(r,k,'下一步')


    priority={'检索日志':3,'附件':4,'文件版本':5,'条款':6,'引用关系':7,'复核队列':8}
    for job in jobs.values():
        typ,key=job['类别'],job['对象']
        job['优先级']=priority.get(typ,9)
        row=indexes.get(typ,{}).get(key,{})
        job['依据号']=digest([row,job['原因'],grouped.get(key,[])])
        if typ=='检索日志' and key in tasks:
            job.update(tasks[key])
            job['原状态']=row.get('状态')
            job['未核子任务']=[c['子任务号'] for c in grouped.get(key,[]) if c['子任务号'] in column_errors]
            job['优先级']=1 if not row or row.get('状态')=='未查' else 2 if key in geo|groups else 3
        elif typ in ('附件','文件版本','复核队列'):
            job['检索目标']={k:row[k] for k in ('版本号','标题','名称','链接','原文链接','对象','问题','下一步') if present(row.get(k))}
    order=sorted(jobs.values(),key=lambda j:(j['优先级'],j['编号']))
    ok_attachments=sum('附件:'+k not in jobs for k in attachments)
    return {'范围号':scope,'计划组合':len(tasks),'日志字段满足组合':done,'其中零结果':zero,'未齐组合':len(tasks)-done,
            '原状态统计':dict(Counter(str(r.get('状态')) for r in logs.values())),
            '地区疑点':sorted(geo),'检索组疑点':sorted(groups),'归属疑点去重数':len(geo|groups),
            '登记栏目数':len(channels),'分页记录通过数':verified,'待核栏目':column_errors,
            '已知应取附件数':sum(v['应取附件数'] for v in versions.values() if count(v.get('应取附件数'))),
            '应取数未知的版本数':sum(not count(v.get('应取附件数')) for v in versions.values()),
            '附件记录核对通过数':ok_attachments,'已登记附件数':len(attachments),
            '各表行数':{k:len(data[k]) for k in FIELDS},'提示数':len(errors),'提示':errors,'待办':order,
            '检查结论':'未完成' if errors else '本地检查通过，仍须核对证据内容',
            '说明':'按当前计划核对归属疑点、栏目分页记录、候选去向和本地证据。未证明栏目穷尽、网页真实性、附件内容完整或政策效力。'}


def csvval(v):
    if not isinstance(v,str):return v
    return "'"+v if v.lstrip().startswith(('=','+','-','@')) or v.startswith(('\t','\r','\n')) else v
def export(folder,plan,data,report):
    folder.mkdir(parents=True,exist_ok=False)
    write(folder/'audit.json',report)
    for n,(name,fields) in enumerate(FIELDS.items(),1):
        rows=data[name];cols=fields.split()
        if name=='检索日志':
            ts={t['任务号']:t for t in plan['地区与检索组']}
            rows=[{**t,**{'日志'+k:t[k] for k in ('地区','检索组') if k in t},
                   **ts.get(t.get('任务号'),{})} for t in rows]
        cols+=sorted({k for r in rows for k in r}-set(cols))
        with (folder/f'{n:02}_{name}.csv').open('x',encoding='utf-8-sig',newline='') as f:
            out=csv.writer(f);out.writerow([csvval(v) for v in cols])
            for row in rows:out.writerow([csvval(row.get(c)) for c in cols])


def managed(root):
    """Use a dedicated state area. Never replace a user's unrelated files."""
    state=root/'续查'
    state.mkdir(exist_ok=True)
    if state.is_symlink() or getattr(state.lstat(),'st_file_attributes',0)&0x400:
        raise ValueError('续查目录异常')
    return state

def save_state(dst,obj):
    if dst.exists() or dst.is_symlink():
        if dst.is_symlink() or getattr(dst.lstat(),'st_file_attributes',0)&0x400:
            raise ValueError('状态文件路径异常')
        prev=read(dst)
        if prev.get('范围号')!=obj['范围号'] or prev.get('格式')!='policy-1.2':
            raise ValueError('拒绝覆盖其他批次或非本工具状态文件')
    fd,name=tempfile.mkstemp(dir=dst.parent,suffix='.tmp')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as w:
            json.dump(obj,w,ensure_ascii=False,indent=2)
            w.flush()
            os.fsync(w.fileno())
        os.replace(name,dst)
    finally:
        Path(name).unlink(missing_ok=True)

def check_baseline(folder,plan):
    scope=plan['范围号']
    tasks={r['任务号']:r for r in plan['地区与检索组']}
    columns=load_channels(folder,scope,tasks)
    frozen={k:digest({key:v for key,v in c.items() if key not in ('证据','备注','实际检索词')})
            for k,c in columns.items()}
    previous=folder/'续查'/'任务进度.json'
    last={}
    if previous.exists():
        last=read(previous)
        if last.get('范围号')!=scope or last.get('格式')!='policy-1.2':raise ValueError('续查目录范围不符')
        if any(frozen.get(k)!=v for k,v in last['栏目基线'].items()):
            raise ValueError('已登记栏目被删减或改写，须恢复原计划或另建批次')
    return frozen,last

def next_batch(folder,plan,rows,report,record=None,limit=8):
    if not 1<=limit<=100:raise ValueError('每批返回1至100项')
    frozen,last=check_baseline(folder,plan)
    scope=plan['范围号']
    state=managed(folder)
    base={'格式':'policy-1.2','范围号':scope}
    history=last.get('尝试记录',{})
    jobs={j['编号']:dict(j) for j in report['待办']}
    if record:
        path=file_facts(folder,record)['路径']
        feed=read(folder/path)
        if feed.get('范围号')!=scope or not isinstance(feed.get('记录'),list):
            raise ValueError('续查记录缺少范围号或记录数组')
        for entry in feed['记录']:
            key=entry['编号']
            if key not in jobs:raise ValueError('仅为尚未解决的待办记录尝试 '+str(key))
            if (entry.get('结果') not in ('进展','无新增','受阻') or not validurl(entry.get('网址'))
                or not all(present(entry.get(f)) for f in ('方法','原因','下一步','证据'))):
                raise ValueError('尝试记录须有真实网址、方法、结果、原因、下一步、证据')
            proof=file_facts(folder,entry['证据'])
            item={**entry,'摘要值':proof['摘要值'],'依据号':jobs[key]['依据号']}
            item['记录号']=digest(item)
            visits=history.setdefault(key,[])
            if not any(h['记录号']==item['记录号'] for h in visits):
                visits.append({**item,'登记时间':datetime.now(timezone.utc).isoformat()})
    pending=[];held=[]
    for key,j in jobs.items():
        visits=history.get(key,[])
        j['尝试次数']=len(visits)
        if visits:j['断点']=visits[-1]
        # Re-reading the same file or repeating the same method cannot exhaust a job.
        if len(visits)>=2 and j.get('原状态','待核') not in ('未查',None):
            first,second=visits[-2:]
            if (all(h['结果'] in ('受阻','无新增') and h['依据号']==j['依据号'] for h in (first,second))
                and first['方法'].strip()!=second['方法'].strip() and first['摘要值']!=second['摘要值']
                and first['网址']!=second['网址']):
                try:
                    if all(file_facts(folder,h['证据'])['摘要值']==h['摘要值'] for h in (first,second)):
                        held.append(j)
                        continue
                except ValueError:pass
        pending.append(j)
    pending.sort(key=lambda j:(j['尝试次数'],j['优先级'],j['编号']))
    marker=digest([report,frozen,history])
    base['快照号']=marker
    verdict='继续执行' if pending else '仅能交付受限结果' if held else '本地检查通过，转证据复核'
    summary={**base,'下一动作':verdict,'可执行数':len(pending),'受限待核数':len(held),
             **{k:v for k,v in report.items() if k not in ('提示','待办','待核栏目')}}
    # The journal is authoritative. Re-running next regenerates the two derived views.
    save_state(state/'任务进度.json',{**summary,'栏目基线':frozen,'尝试记录':history})
    save_state(state/'待办队列.json',{**base,'可执行':pending,'受限待核':held})
    save_state(state/'异常记录.json',{**base,'提示':report['提示'],'待核栏目':report['待核栏目'],
                                      '受限待核':held})
    return {**summary,'本批':pending[:limit]}

def replay(a):
    """Import a legacy exported log strictly as leads, retaining identity and original answers."""
    with a.csv.open('r',encoding='utf-8-sig',newline='') as f:
        source=list(csv.DictReader(f))
    if not source or not iso(a.start) or not iso(a.as_of) or iso(a.start)>iso(a.as_of):
        raise ValueError('缺日志或日期范围有误')
    tasks=[];ids=set();pairs=set();logs=[]
    for old in source:
        task={k:old.get(k) for k in ('任务号','地区','方向','检索组','种子词')}
        key=task['任务号']; pair=(task['地区'],task['检索组'])
        if not all(present(x) for x in task.values()) or key in ids or pair in pairs:
            raise ValueError('旧日志缺计划字段、任务号重复或组合重复，不能推测原计划')
        ids.add(key);pairs.add(pair);tasks.append(task)
        item={k:old.get(k) or None for k in FIELDS['检索日志'].split()}
        item.update(原状态=old.get('状态'),状态='部分' if old.get('状态') in ('零结果','已查') else old.get('状态') or '未查',
                    末页确认=False,候选数=None,已处置数=None)
        logs.append(item)
    base={'模式':'recheck','开始':a.start,'基准日':a.as_of,'主题':'旧日志复核','时区':'Asia/Shanghai',
          '地区与检索组':tasks,'旧日志摘要':hashlib.sha256(a.csv.read_bytes()).hexdigest()}
    scope=digest(base)
    rows={'范围号':scope,**{k:[] for k in FIELDS}}
    rows['检索日志']=logs
    a.out.mkdir(parents=True,exist_ok=False)
    write(a.out/'plan.json',{'范围号':scope,**base})
    write(a.out/'results.json',rows)
    write(a.out/'栏目任务.json',{'范围号':scope,'子任务':[]})
    write(a.out/'旧日志只读副本.json',source)
    return {'范围号':scope,'目录':str(a.out),'恢复线索':len(logs),'说明':'仅以旧日志为线索，原件和其余分表须另查'}

def fork_batch(folder,out):
    """Copy a *finished* legacy batch into an independent working tree."""
    if out.exists() or out.resolve().is_relative_to(folder.resolve()):
        raise ValueError('副本必须是原批次外的全新目录')
    def inspect():
        record={}
        for name in ('plan.json','results.json','栏目任务.json','logs','evidence'):
            obj=folder/name
            if not obj.exists() and not obj.is_symlink():continue
            for file in ([obj] if not obj.is_dir() else itertools.chain([obj],obj.rglob('*'))):
                info=file.lstat()
                if file.is_symlink() or getattr(info,'st_file_attributes',0)&0x400:
                    raise ValueError('批次中存在链接或重解析点，不能复制')
                if file.is_dir():continue
                if not stat.S_ISREG(info.st_mode):raise ValueError('批次含非常规文件')
                record[file.relative_to(folder)]=(info.st_size,info.st_mtime_ns)
        return record
    files=inspect()
    if any(Path(k) not in files for k in ('plan.json','results.json')):raise ValueError('缺原始计划或结果表')
    check_baseline(folder,read(folder/'plan.json'))
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        copy=Path(temp)/'batch'
        for rel in files:
            (copy/rel).parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(folder/rel,copy/rel)
        if files!=inspect():raise ValueError('批次在复制时有变化，请勿同时处理在跑任务')
        scope=read(copy/'plan.json')
        if not (copy/'栏目任务.json').exists():
            write(copy/'栏目任务.json',{'范围号':scope['范围号'],'子任务':[]})
        audit(scope,read(copy/'results.json'),copy)
        if out.exists():raise ValueError('副本目录已存在')
        copy.rename(out)
    return {'范围号':scope['范围号'],'目录':str(out),'复制文件数':len(files),'说明':'新副本不继承旧提交回执，归档时先查团队库'}



# 只建立本机候选清单。实际上传需在客户端核对目标空间与回执。
def _team_route(v):
    level = v.get('发文层级')
    areas = str(v.get('发文地区') or '').split('/')
    if not all(re.fullmatch(r'[\u3400-\u9fffA-Za-z0-9·（）-]{1,32}', p) and
               re.search(r'[\u3400-\u9fff]',p) and present(p) for p in areas):
        raise ValueError('缺少合规发文地区')
    if level == '国家级' and areas == ['国家']:
        return '国家级'
    direct = areas[0] in ('北京市','天津市','上海市','重庆市')
    if not direct and not areas[0].endswith(('省','自治区','特别行政区')):
        raise ValueError('发文地区须从省级全称开始')
    if direct and len(areas)>1 and areas[0]==areas[1]:
        areas.pop(1)
    lengths = {'省级':(1,), '市级':(1,) if direct else (2,), '县级':(2,) if direct else (3,),
               '功能区':(2,3) if direct else (2,3,4)}
    if (not isinstance(level,str) or len(areas) not in lengths.get(level,()) or
            (level == '市级' and not areas[-1].endswith(('市','州','地区','盟'))) or
            (level == '县级' and not areas[-1].endswith(('区','县','旗','市')))):
        raise ValueError('发文层级与发文地区不匹配')
    return '/'.join([level]+areas)


def _team_label(text):
    clean = re.sub(r'[^\u3400-\u9fffA-Za-z0-9·（）〔〕-]+', '', str(text or ''))[:32]
    if (not present(text) or not clean or re.fullmatch(r'(?i)con|prn|aux|nul|com[1-9]|lpt[1-9]',clean)
            or re.search(r'(?i)https?://|(?:token|cookie|password|secret|session)\s*[:=]', text)):
        raise ValueError('缺少标题或附件名称')
    return clean


def _team_file(folder, row, is_attachment):
    from urllib.parse import unquote
    import zipfile
    url = row.get('链接' if is_attachment else '原文链接')
    if (not validurl(url) or not re.fullmatch(r'(?:[a-z0-9-]+\.)*gov\.cn', urlsplit(url).hostname)
        or re.search(r'(?i)(?:token|session|cookie|signature|password|credential|secret|auth(?:orization)?=|api[_-]?key|ticket|[\r\n\\])', unquote(url))):
        raise ValueError('官方公开链接缺失、受限或需复核')
    rel = str(row.get('路径' if is_attachment else '原件路径') or '').replace('\\','/')
    parts = rel.split('/')
    if not rel.startswith('evidence/') or any(p.startswith('.') for p in parts):
        raise ValueError('仅限 evidence/ 下的非隐藏原件')
    if re.search(r'(?i)日志|凭证|密码|令牌|私钥|内网|内部资料|工作底稿|会话|检索记录|通讯录|用户备注|'
                 r'cookie|session|token|secret|password|credential|private|(?:^|[/_.-])(?:auth|logs?)(?:[/_.-]|$)|'
                 r'\.(?:exe|bat|cmd|com|ps1|js|vbs|py|sh|lnk|scr|dll|msi|log)\b', rel):
        raise ValueError('敏感文件、日志或非原件')
    ext = Path(rel).suffix.lower()
    if ext not in '.pdf .txt .html .htm .docx .xlsx .pptx .ofd .jpg .jpeg .png'.split():
        raise ValueError('需人工复核文件格式')
    problems = evidence_issues(folder,row,'附件' if is_attachment else '文件版本')
    if problems:
        raise ValueError('、'.join(problems))
    facts, head, _ = _evidence_snapshot(folder,rel)
    if facts['摘要值'] != str(row.get('摘要值')).lower():
        raise ValueError('证据已变更')
    path = Path(folder)
    for part in parts:
        path = path / part
        if getattr(path.lstat(),'st_file_attributes',0) & 0x6:
            raise ValueError('隐藏或系统文件')
    if path.lstat().st_nlink > 1:
        raise ValueError('需核对硬链接')
    if ext in ('.docx','.xlsx','.pptx','.ofd'):
        required = {'.docx':'word/document.xml','.xlsx':'xl/workbook.xml',
                    '.pptx':'ppt/presentation.xml','.ofd':'OFD.xml'}[ext]
        with zipfile.ZipFile(path) as archive:
            if required not in archive.namelist() or any(
                z.flag_bits & 1 or re.search(r'(?i)vbaproject|embeddings/|activex/|^/|\.\./|[\\:]|\.(?:exe|dll|js|vbs|cmd|bat|ps1|msi)$',z.filename)
                for z in archive.infolist()):
                raise ValueError('文档容器异常或含嵌入文件')
    elif ext in ('.png','.jpg','.jpeg'):
        if not head.startswith(b'\x89PNG\r\n\x1a\n' if ext == '.png' else b'\xff\xd8\xff'):
            raise ValueError('图片文件格式不符')
    elif ext in ('.html','.htm','.txt'):
        if head.removeprefix(b'\xef\xbb\xbf').lstrip().startswith((b'MZ', b'\x7fELF', b'PK\x03\x04', b'#!')) or b'\0' in head:
            raise ValueError('疑似二进制或脚本文件')
        with path.open('rb') as f:
            tail = b''
            for block in iter(lambda:f.read(65536), b''):
                buf = tail + block
                if re.search(rb'(?i)(?:authorization|cookie|set-cookie)\s*:|(?:access[_-]?token|password|api[_-]?key|secret)\s*[:=]|-----BEGIN [A-Z ]*PRIVATE KEY',buf):
                    raise ValueError('文本疑含凭证')
                tail = buf[-128:]
    return facts, url, ext


def team_candidates(folder, data):
    import zipfile
    items, skipped, parents, seen = [], [], {}, set()
    for table, key in [('文件版本','版本号'), ('附件','附件号')]:
        attachment = table == '附件'
        rows = data[table]
        counts = Counter(str(r.get(key)) for r in rows)
        for r in sorted(rows, key=lambda x: str(x.get(key))):
            vid = r.get('版本号')
            ids = {'版本号':vid,'附件号':r.get('附件号') if attachment else ''}
            try:
                if not present(vid) or not present(r.get(key)) or counts.get(r[key]) != 1:
                    raise ValueError('编号重复或缺失')
                if r.get('公开归档') is not True:
                    raise ValueError('未明确审核允许公开归档')
                if attachment:
                    if vid not in parents or r.get('状态')!='已核':
                        raise ValueError('缺少合格主件或附件未核')
                    dest = parents[vid]
                    name = '附件_'+_team_label(r.get('名称'))
                else:
                    if r.get('正文')!='完整' or not present(r.get('制发机关')):
                        raise ValueError('正文不完整或缺制发机关')
                    label = _team_label(r.get('标题'))
                    dest = _team_route(r)+'/'+label
                    name = '正文_'+label
                facts, url, ext = _team_file(folder, r, attachment)
                sha = facts['摘要值']
                if not attachment:
                    parents[vid] = dest
                if sha in seen:
                    skipped.append({**ids,'原因':'相同原件复用','摘要值':sha})
                    continue
                seen.add(sha)
                items.append({**ids,**facts,'相对目录':dest,'文件名':name+'_'+sha[:24]+ext,'原文链接':url})
            except (ValueError,OSError,zipfile.BadZipFile,NotImplementedError) as exc:
                skipped.append({**ids,'原因':str(exc) if isinstance(exc,ValueError) else '文件读取或容器检查失败'})
    return items, skipped


def team_run(a,plan,rows):
    """Plan local staging and reconcile WorkBuddy read-backs. No remote actions here."""
    folder=a.folder.resolve()
    work=a.workspace.resolve()
    if not folder.is_relative_to(work) or work==Path(work.anchor):
        raise ValueError('须指定包含本批次的独立工作文件夹')
    root=managed(folder)
    binding=work/'政策归档目标.json'
    if a.bind:
        parts=a.bind.split('/')
        if len(parts)!=2 or any(not present(p) or p in ('.','..') or re.search(r'[\\\\:<>|?*"\x00-\x1f]',p)
                                or p.strip()!=p for p in parts):
            raise ValueError('团队路径须为团队空间名/现有根文件夹名')
        config={'目标':'资料库/团队资料/'+a.bind,'工作空间':str(work),
                '空间标识':a.space_id,'根目录标识':a.folder_id}
        if binding.exists():
            if binding.is_symlink() or read(binding)!=config:raise ValueError('目标冲突，禁止覆盖绑定或切换团队')
        else:write(binding,config)
    if not binding.is_file() or binding.is_symlink():
        raise ValueError('未绑定团队目录，仅保留本地成果')
    config=read(binding)
    if (set(config)!={'工作空间','目标','空间标识','根目录标识'} or config.get('工作空间')!=str(work)
        or not re.fullmatch(r'资料库/团队资料/[^/]+/[^/]+',config.get('目标',''))
        or (a.space_id and a.space_id!=config['空间标识']) or (a.folder_id and a.folder_id!=config['根目录标识'])
        or any(p in ('.','..') for p in config['目标'].split('/'))):
        raise ValueError('请核对本工作空间的团队绑定')
    base={**config,'范围号':plan['范围号'],'格式':'policy-1.2'}
    items,skipped=team_candidates(folder,rows)
    index={x['摘要值']:x for x in items}
    for item in items:
        item['远端路径']='/'.join([config['目标'],item['相对目录'],item['文件名']])
    def validate(r):
        key=r.get('摘要值')
        obj=index.get(key)
        if (not obj or obj['远端路径']!=r.get('远端路径') or not present(r.get('文件标识'))
            or r.get('状态') not in ('已上传','已复用') or r.get('远端摘要')!=key
            or not count(r.get('远端大小')) or obj['大小']!=r['远端大小']):
            raise ValueError('回执不完整或远端路径、文件大小、回读摘要不符')
        return key
    accepted={};remote_ids=set()
    if a.receipts:
        incoming=read(folder/file_facts(folder,a.receipts)['路径'])
        if (not all(k in incoming and incoming[k]==v for k,v in base.items() if k not in ('格式','工作空间'))
                or not isinstance(incoming.get('回执'),list)):
            raise ValueError('团队回执与本批次或绑定目录不匹配')
        for r in incoming['回执']:
            key=validate(r)
            if key in accepted:raise ValueError('回执摘要重复')
            if r['文件标识'] in remote_ids:raise ValueError('回执文件标识重复')
            remote_ids.add(r['文件标识'])
            accepted[key]=r
    pending=[]
    # Each run reconciles the CURRENT remote listing. A stale local receipt cannot prove presence.
    for key,obj in index.items():
        if key not in accepted:
            rel='续查/待上传/'+obj['相对目录']+'/'+obj['文件名']
            target=folder/rel
            parent=folder
            for segment in rel.split('/')[:-1]:
                parent=parent/segment
                parent.mkdir(exist_ok=True)
                if parent.is_symlink() or getattr(parent.lstat(),'st_file_attributes',0)&0x400:
                    raise ValueError('暂存目录含链接')
            if not target.exists():
                with (folder/obj['路径']).open('rb') as src,target.open('xb') as out:
                    shutil.copyfileobj(src,out)
            if file_facts(folder,rel)['摘要值']!=key:raise ValueError('暂存件冲突，请停止本次上传')
            pending.append({**obj,'暂存路径':rel})
    result={**base,'合格原件':len(items),'待核上传数':len(pending),'已核回执数':len(accepted),
            '跳过数':len(skipped),'说明':'只核对本地清单及输入回执。实际上传、读回和权限确认由 WorkBuddy 执行。'}
    save_state(root/'团队归档.json',{**result,'待核上传':pending,'跳过':skipped,'已核回执':list(accepted.values())})
    return result


def main():
    par=argparse.ArgumentParser(description=__doc__)
    sub=par.add_subparsers(dest='cmd',required=True)
    p=sub.add_parser('plan')
    p.add_argument('--region',action='append',required=True);p.add_argument('--group',action='append',required=True)
    p.add_argument('--topic',required=True)
    p.add_argument('--mode',choices=['topic','delta','backfill','recheck'],default='topic')
    r=sub.add_parser('replay');r.add_argument('csv',type=Path)
    for c in (p,r):
        c.add_argument('--start',required=True);c.add_argument('--as-of',required=True);c.add_argument('--out',type=Path,required=True)
    for name in ('audit','next','hash','fork','team'):
        q=sub.add_parser(name);q.add_argument('folder',type=Path)
        if name=='audit':
            q.add_argument('--export',type=Path);q.add_argument('--strict',action='store_true')
        elif name=='hash':q.add_argument('relative',nargs='+')
        elif name=='fork':q.add_argument('--out',type=Path,required=True)
        elif name=='team':
            q.add_argument('--workspace',type=Path,required=True);q.add_argument('--bind')
            q.add_argument('--space-id');q.add_argument('--folder-id');q.add_argument('--receipts')
        else:
            q.add_argument('--limit',type=int,default=8);q.add_argument('--record')
    sub.add_parser('fields')
    a=par.parse_args()
    code=0
    try:
        if a.cmd=='fields':info={t:s.split() for t,s in FIELDS.items()}
        elif a.cmd=='plan':info=plan(a)
        elif a.cmd=='replay':info=replay(a)
        elif a.cmd=='fork':info=fork_batch(a.folder,a.out)
        elif a.cmd=='hash':info=[file_facts(a.folder,p) for p in a.relative]
        else:
            scope=read(a.folder/'plan.json');rows=read(a.folder/'results.json')
            check_baseline(a.folder,scope)
            info=audit(scope,rows,a.folder)
            if a.cmd=='team':info=team_run(a,scope,rows)
            elif a.cmd=='next':info=next_batch(a.folder,scope,rows,info,a.record,a.limit)
            else:
                if a.export:export(a.export,scope,rows,info)
                if a.strict and info['提示数']:code=3
        print(json.dumps(info,ensure_ascii=False,indent=2))
        return code
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,csv.Error) as e:
        par.error(str(e))
if __name__=='__main__':
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf-8',errors='replace')
    sys.exit(main())
