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
'附件':'附件号 版本号 名称 角色 链接 状态 路径 定位 摘要值 大小 可读性 完整性 公开归档 附件标识',
'条款':'条款号 版本号 附件号 位置 原文短摘 主体 行为 条件 例外',
'任务指标':'指标号 条款号 牵头单位 配合单位 动作 年份 指标 比较符 数值 单位 计划或实绩 累计口径',
'资金批次':'记录号 条款号 批次 对象 标准 上限 费用发生期 申报起止 地方截止 阶段 金额 单位 适用地区 跨区依据',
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
        if getattr(a,'exact_region',False):
            nodes['/'.join(parts) or '国家']=None
        else:
            nodes['国家']=None
            for i in range(len(parts)):nodes['/'.join(parts[:i+1])]=None
    groups=sorted(set(a.group)) if getattr(a,'exact_groups',False) else list(dict.fromkeys(a.group+['X1','X2']))
    if set(groups)-keys.keys():raise ValueError('未知检索组 '+str(sorted(set(groups)-keys.keys())))
    if len(nodes)*len(groups)>10000:raise ValueError('本次规模超过1万组合，请拆为多个区域批次')
    first=getattr(a,'first_id',1)
    if not 1<=first<=10000 or first+len(nodes)*len(groups)>10001:raise ValueError('计划编号超出范围')
    tasks=[]
    for node in sorted(nodes):
        for g in sorted(groups):
            tasks.append(dict(任务号=f'S{len(tasks)+first:04}',地区=node,检索组=g,方向=keys[g][0],种子词=keys[g][1]))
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
        raise ValueError('证据文件不存在、不可读或路径异常 '+_evidencecare_error(exc)) from exc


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
        if r.get('状态')=='部分修改' and e and e<end:
            flag(k,'登记届满日已过，区分文件效力、修改日期与奖补执行期')
        if r.get('状态') in ('现行','现行有效','有效','部分修改'):
            basis=str(r.get('效力依据') or '')
            if re.search(r'未载.{0,12}全文|未见全文|未取得全文',basis):
                flag(k,'仅有条目或摘要，不能确认全文')
            if re.search('拟废止|征求意见稿',basis):
                flag(k,'需核对正式发文和具体适用版本')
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


    for table,identity,issue in check_links(data):
        flag(identity,issue)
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
            if entry.get('结果')=='响应待核':raise ValueError('请先核对响应，再按实情把结果、原因和下一步写入尝试副本')
            if (entry.get('结果') not in ('进展','无新增','受阻') or not validurl(entry.get('网址'))
                or not all(present(entry.get(f)) for f in ('方法','原因','下一步','证据'))):
                raise ValueError('尝试记录须有真实网址、方法、结果、原因、下一步、证据')
            missing=jobs[key].get('未核子任务',[])
            if missing and entry.get('子任务号') not in missing:
                raise ValueError('尝试记录须指向本任务的未核子任务号')
            proof=file_facts(folder,entry['证据'])
            if '采集类型' in entry or '采集摘要' in entry:_collect_check_attempt(folder,plan,entry,proof)
            item={**entry,'摘要值':proof['摘要值'],'依据号':jobs[key]['依据号']}
            item['记录号']=digest(item)
            visits=history.setdefault(key,[])
            _evidencecare_pin(folder,item)
            if not any(h['记录号']==item['记录号'] for h in visits):
                visits.append({**item,'登记时间':datetime.now(timezone.utc).isoformat()})
    pending=[];held=[]
    for key,j in jobs.items():
        visits=history.get(key,[])
        j['尝试次数']=len(visits)
        if visits:j['断点']=visits[-1]
        if _held_visits(folder,j,visits):held.append(j)
        else:pending.append(j)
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
# bundle:data:start
def _catalog_text(name):
    return (REF/name).read_text(encoding='utf-8-sig')
# bundle:data:end

# The historical snapshots are exact inverse deltas from the frozen 2025-12-31 edition.
from functools import lru_cache

_CAT_ROOT='000000'
_CAT_OUT={'710000','810000','820000'}
_CAT_LVL=['国家级','省级','市级','县级']
_CAT_BASE='Q-B02 Q-C01 Q-C04 Q-C06 Q-D03 Q-E01 Q-E02 Q-F01 X1 X2'.split()
_CAT_SALES='Q-B03 Q-C07 Q-C08 Q-D01 Q-D02 Q-E03 Q-E04 Q-E05 Q-E06 Q-E07 Q-F02 Q-F03 X1 X2'.split()
_CAT_GAPS=[
    ('政府门户','门户','政府信息公开 政策文件 政府办发文'),
    ('公报与原件','公报','政府公报 公报附件 通知 印发'),
    ('效力时点','政策库','规范性文件 现行有效 清理目录 修改 废止'),
    ('人大与规划','人大','决定 预算审查 工作报告 代表建议'),
    ('建设与场景','交通','低空飞行 起降设施 机巢 场景清单'),
    ('财政与采购','财政','预算 专项资金 政府采购意向 更正 结果公告 合同'),
    ('项目投资','发改','重大建设项目 投资计划 项目审批'),
    ('制造与通信','经信','产业链 无人机 低空智联网 5G-A 通感'),
    ('科技专项','科技','科技计划 申报 指南 立项 验收'),
    ('政务应用','数据','一网统飞 综合飞一次 政务航空 数据共享'),
    ('多部门应用','其他','公安 消防 应急 水利 城管 自然资源 无人机 巡检')]


def _catalog_parse(text):
    import io
    reader=csv.reader(io.StringIO(text),strict=True)
    _board_check(next(reader,None)==['code','name','parent','level'],'底册应有 code,name,parent,level 四列')
    data={}
    for row in reader:
        _board_check(len(row)==4,'底册列数错误')
        code,name,parent,level=row
        _board_check(code not in data and code!=_CAT_ROOT and re.fullmatch('[0-9]{6}',code) and
                     re.fullmatch('[0-9]{6}',parent) and re.fullmatch(r'[\u3400-\u9fff·（）]{1,48}',name)
                     and level in ('1','2','3'),'区划代码重复或字段不合规 '+code[:6])
        data[code]=(name,parent,int(level))
    _board_check(data,'底册为空')
    return data


def _catalog_paths(data):
    paths={_CAT_ROOT:'国家'}
    for code,(name,parent,level) in sorted(data.items(),key=lambda i:i[1][2]):
        _board_check(parent in paths and ((level==1 and parent==_CAT_ROOT and code.endswith('0000'))
                     or (level==2 and parent==code[:2]+'0000' and code.endswith('00') and data[parent][2]==1)
                     or (level==3 and not code.endswith('00') and parent in (code[:2]+'0000',code[:4]+'00')
                         and parent!=_CAT_ROOT and data[parent][2] in (1,2))),'区划层级或父级错误 '+code)
        _board_check(not (level==3 and data[parent][2]==1 and code[:4]+'00' in data
                          and parent!=code[:4]+'00'),'不得跳过已存在的地级父节点 '+code)
        paths[code]=(paths[parent]+'/' if level>1 else '')+name
    _board_check(len(set(paths.values()))==len(paths),'同一路径有多个代码')
    return paths


@lru_cache(maxsize=4)
def _catalog(year):
    _board_check(year in range(2023,2027),'仅支持 2023—2025 年末和 2026 已核增量')
    raw=_catalog_text('areas.csv')
    _board_check(hashlib.sha256(raw.encode()).hexdigest()=='4afe5e30c25f9d49c2a9e1933ecb9e82367936030b97270da21010d34a055f15','区划基线摘要变化')
    data=_catalog_parse(raw)
    if year<2025:
        del data['500157']
        data.update({'500105':('江北区','500000',3),'500112':('渝北区','500000',3)})
    if year<2024:
        for key in ('653228','653229'):del data[key]
    if year==2026:
        data.update({'653132':('岑岭县','653100',3),'659013':('草湖市','650000',3)})
    paths=_catalog_paths(data)
    return data,paths


@lru_cache(maxsize=1)
def _catalog_routes():
    levels={};names=set()
    for y in range(2023,2027):
        data,paths=_catalog(y)
        for code,(name,_,level) in data.items():
            levels[paths[code]]=_CAT_LVL[level]
            names.add(name)
    return levels,names


@lru_cache(maxsize=1)
def _catalog_nav():
    import io
    fields=csv.DictReader(io.StringIO(_catalog_text('nav-zj.csv')),strict=True)
    _board_check(fields.fieldnames==_GUIDE_FIELDS,'内置导航表头错误')
    names={v for k,v in _catalog(2025)[1].items() if k.startswith('33')}
    terms=_guide_terms()
    index={};zones=set()
    for item in fields:
        key=_guide_validate(item,date.max)
        _board_check(key not in index and key[0] in names|{'国家'} and key[1] in terms and
                     item['状态']=='候选' and item['基准版']=='0' and not item['复核日期'],'内置导航仅限不重复的公开候选入口')
        index[key]=item
        if item['来源类别']=='门户' and key[1]=='通用':zones.add(key[0])
    _board_check(len(names)==102 and not names-zones,'浙江门户候选缺失 '+str(sorted(names-zones)))
    return index


def _catalog_summary(year):
    data,paths=_catalog(year)
    sub=[c for c in data if c not in _CAT_OUT]
    children={v[1] for v in data.values()}
    return dict(区划版本='2025 年末加 2026 新疆两项已核增量，非全年名录' if year==2026 else str(year)+' 年末公开整理版',
                省级=sum(data[c][2]==1 for c in sub),地级=sum(data[c][2]==2 for c in sub),
                县级=sum(data[c][2]==3 for c in sub),内地节点=len(sub),单列省级=[paths[c] for c in sorted(_CAT_OUT)],
                省直连县级含直辖市=sum(l==3 and data[p][2]==1 for n,p,l in data.values()),
                无县级子节点=[paths[c] for c in sorted(data) if data[c][2]==2 and c not in children],
                国家根为内部标识=_CAT_ROOT,版本指纹=digest(data))


def _catalog_select(year,code):
    data,paths=_catalog(year)
    _board_check(code in paths,'地区代码不在所选版本中')
    prefix=paths[code]+'/'
    return [k for k in sorted(paths) if k==code or code==_CAT_ROOT or paths[k].startswith(prefix)]


def _catalog_row(year,code):
    data,paths=_catalog(year)
    name,parent,level=data.get(code,('国家','',0))
    return [code,name,parent,_CAT_LVL[level],paths[code],'国家'+('/'+paths[code] if level else ''),
            '仅单列省级' if code in _CAT_OUT else '内部根' if not level else
            '2026 新疆增量' if code in ('653132','659013') else str(min(year,2025))+' 年末',
            '不排程' if code in _CAT_OUT else '未查']


def _catalog_csv(path,headers,rows):
    with path.open('x',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(headers)
        for line in rows:w.writerow([csvval(v) for v in line])


def _catalog_export(a):
    codes=_catalog_select(a.year,a.code)
    paths=_catalog(a.year)[1]
    nav=_catalog_nav()
    zones={paths[k] for k in codes if k.startswith('33') or k==_CAT_ROOT}
    chosen=[v for k,v in nav.items() if k[0] in zones]
    a.out.mkdir(parents=True,exist_ok=False)
    _catalog_csv(a.out/'分层抽查模板.csv',_SAMPLE_HEADER,[])
    _catalog_csv(a.out/'行政区划底册.csv','代码 名称 父代码 层级 地区 归档相对目录 版本依据 采集状态'.split(),
                 (_catalog_row(a.year,k) for k in codes))
    _catalog_csv(a.out/'检索导航.csv',_GUIDE_FIELDS,([x[k] for k in _GUIDE_FIELDS] for x in chosen))
    by=Counter((x['地区'],x['来源类别']) for x in chosen)
    checks=[]
    for code in codes:
        path=paths[code]
        if not code.startswith('33'):continue
        for key,kind,terms in _CAT_GAPS:
            n=by[path,kind] if kind!='其他' else 0
            checks.append([code,path,key,kind,n,'候选待核' if n else '需发现或核实共用栏目',
                           path.replace('/',' ')+' '+terms,'未查','逐词分查，核主办方、正文、附件与时点，留分页及边界证据'])
    _catalog_csv(a.out/'浙江栏目核查.csv','代码 地区 专题 来源类别 候选行数 状态 备选检索词 进度 核验'.split(),checks)
    return dict(全国口径=_catalog_summary(a.year),所选节点含根或单列=len(codes),候选导航行=len(chosen),
                导航适用范围='国家和浙江。仅为当前查找历史文件的线索，不证明历史可用性',浙江专题核查项=len(checks),
                缺专类入口=sum(x[4]==0 for x in checks),已查=0,允许自动发布=False)


def _catalog_diff(a):
    old,op=_catalog(a.from_year)
    if a.candidate:
        _board_check(a.candidate.is_file() and a.candidate.stat().st_size<=2**20,'候选底册须为 1 MiB 内的常规文件')
        new=_catalog_parse(a.candidate.read_text(encoding='utf-8-sig'))
        np=_catalog_paths(new)
        _board_check({k for k,v in old.items() if v[2]==1}<={k for k,v in new.items() if v[2]==1},'全国候选底册缺省级节点')
    else:
        _board_check(a.year>a.from_year,'比较年份须晚于基线')
        new,np=_catalog(a.year)
    rows=[]
    for k in sorted(set(old)|set(new)):
        if old.get(k)==new.get(k) and op.get(k)==np.get(k):continue
        kind='新增' if k not in old else '退出' if k not in new else '父级变更' if old[k][1]!=new[k][1] else '名称或路径变化'
        rows.append([k,kind,op.get(k,''),np.get(k,''),'须查批复、公告和生效日，保留历史，不自动迁移'])
    a.out.mkdir(parents=True,exist_ok=False)
    _catalog_csv(a.out/'区划差异.csv','代码 差异 旧路径 新路径 处理要求'.split(),rows)
    return dict(原版=_catalog_summary(a.from_year),对照='外部候选，结构通过不代表内容核实' if a.candidate else _catalog_summary(a.year),
                对照指纹=digest(new),差异数=len(rows),类型=dict(Counter(i[1] for i in rows)),已更改底册=False)


def _catalog_plan(a):
    codes=_catalog_select(a.year,a.code)
    paths=_catalog(a.year)[1]
    terms=_guide_terms()
    keys=a.group or {'base':_CAT_BASE,'sales':_CAT_SALES,'full':[k for k in terms if k!='通用']}[a.preset]
    keys=sorted(set(keys)|{'X1','X2'})
    _board_check('通用' not in keys and set(keys)<=terms.keys(),'检索组须为正式分组')
    _board_check(iso(a.start) and iso(a.as_of) and iso(a.start)<=iso(a.as_of),'请核对时间范围')
    _board_check(bool(a.table_id)==bool(a.sheet),'快照与表标识需同时指定')
    occupied={}
    if a.sheet:
        state=_board_state(board_read(a.sheet),a.table_id)
        for r in list(state['现状'].values())+list(state['待发'].values()):
            occupied.setdefault(_region_path(r['地区']),[]).append(r['任务号'])
    _board_check(a.code not in _CAT_OUT,'单列地区不纳入内地排程')
    a.out.mkdir(parents=True,exist_ok=False)
    delta=[]
    for y in range(max(2024,iso(a.start).year),min(2026,iso(a.as_of).year)+1):
        before,after=_catalog(y-1)[1],_catalog(y)[1]
        for c in sorted(set(before)|set(after)):
            if before.get(c)==after.get(c):continue
            if a.code!=_CAT_ROOT and not any(paths[a.code]==v or v.startswith(paths[a.code]+'/')
                                             for v in (before.get(c,''),after.get(c,''))):continue
            delta.append([y,c,before.get(c,''),after.get(c,''),'核实生效边界，分时段补查旧称及新称'])
    _catalog_csv(a.out/'跨年复核.csv','年度 代码 历史路径 新路径 下一步'.split(),delta)
    skip=[];buckets={};done=[]
    for c in codes:
        if c in _CAT_OUT:continue
        path=paths[c]
        if path in occupied:
            skip.append([c,path,'、'.join(sorted(occupied[path])),'按同地区保守保留，先核范围、断点、退补或关联补查'])
            continue
        buckets.setdefault(c if a.each else c[:2]+'0000',[]).append(c)
    limit=10000//len(keys)
    for prefix,bucket in buckets.items():
        for offset in range(0,len(bucket),limit):
            part=bucket[offset:offset+limit]
            folder=prefix+'-'+str(1+offset//limit).zfill(2)
            r=plan(argparse.Namespace(region=[paths[c] for c in part],group=keys,mode='topic',topic='低空经济政策与项目跟踪',
                                      start=a.start,as_of=a.as_of,out=a.out/folder,exact_region=True))
            for c in part:done.append([c,paths[c],folder,r['范围号'],len(keys),'未查','先核团队总表及原件索引'])
    _catalog_csv(a.out/'排程.csv','代码 地区 批次 范围号 组合数 状态 下一步'.split(),done)
    _catalog_csv(a.out/'需比对已有任务.csv','代码 地区 任务号 下一步'.split(),skip)
    return dict(全国口径=_catalog_summary(a.year),检索组=keys,已比对本地总表快照=bool(a.sheet),同地区暂缓数=len(skip),区划变动待核=len(delta),
                本次地区=len(done),批次=len(set(r[2] for r in done)),计划组合=len(keys)*len(done),
                进度='仅离线排程，全部未查。历史跨年范围须另比对退出及变更地区。',已发布=0)


_SAMPLE_HEADER='代码 分层 版本键 应收 实收 独立核对依据 复查分钟'.split()


def _catalog_sample(a):
    # Each record must be in the union of two independently established sets.
    _board_check(a.sample.is_file() and a.sample.stat().st_size<=8*1024**2,'抽样表过大或不可读')
    paths=_catalog(a.year)[1]
    marked=set();groups={};errors=[]
    with a.sample.open(encoding='utf-8-sig',newline='') as f:
        r=csv.reader(f,strict=True)
        _board_check(next(r,None)==_SAMPLE_HEADER,'抽查列应为 '+','.join(_SAMPLE_HEADER))
        for line in r:
            _board_check(len(line)==7,'抽查数据列数错误')
            code,kind,key,positive,actual,source,cost=line
            _board_check(code in paths and code not in _CAT_OUT and present(key) and present(kind)
                         and (code,key) not in marked and present(source) and (positive,actual) in
                         [('是','是'),('是','否'),('否','是')] and re.fullmatch('[0-9]{1,5}',cost),
                         '抽查版本重复、缺证、分组错误或不属于样本并集')
            marked.add((code,key))
            for bucket in (None,(code,kind)):
                count=groups.setdefault(bucket,Counter())
                count['应收']+=positive=='是'
                count['实收']+=actual=='是'
                count['命中']+=actual==positive
                count['分钟']+=int(cost)
            if actual!=positive:errors.append([code,paths[code],kind,key,'漏检' if actual=='否' else '误收',source])
    def metrics(group):
        e,h,c=group['应收'],group['命中'],group['实收']
        return dict(应收=e,实收=c,命中=h,漏检=e-h,误收=c-h,召回率=round(h/e,4) if e else None,
                    准确率=round(h/c,4) if c else None,复查分钟=group['分钟'])
    total=metrics(groups.pop(None,Counter()))
    a.out.mkdir(parents=True,exist_ok=False)
    _catalog_csv(a.out/'分层抽查.csv',['代码','地区','分层',*total],
                 ([code,paths[code],kind,*metrics(group).values()] for (code,kind),group in sorted(groups.items())))
    _catalog_csv(a.out/'错漏.csv','代码 地区 分层 版本键 类型 独立核对依据'.split(),errors)
    return dict(样本合计=total,分层项数=len(groups),适用范围='仅为输入样本。独立性、原件和代表性需人工复核。无分母留空，不外推。')


def _catalog_parser(sub):
    p=sub.add_parser('catalog').add_subparsers(dest='action',required=True)
    for action in ('verify','lookup','export','diff','plan','audit','routes'):
        g=p.add_parser(action)
        g.add_argument('--year',type=int,choices=range(2023,2027),default=2026)
        if action in ('export','diff','plan','audit'):g.add_argument('--out',type=Path,required=True)
        if action in ('export','plan'):g.add_argument('--code',default=_CAT_ROOT)
        if action=='routes':
            g.add_argument('--code',required=True)
            g.add_argument('--group',action='append')
        if action=='plan':g.set_defaults(year=None)
        if action=='audit':g.add_argument('--sample',type=Path,required=True)
        if action=='lookup':
            choice=g.add_mutually_exclusive_group(required=True)
            choice.add_argument('--code')
            choice.add_argument('--name')
        if action=='diff':
            g.add_argument('--from-year',type=int,required=True)
            g.add_argument('--candidate',type=Path)
        if action=='plan':
            g.add_argument('--group',action='append')
            g.add_argument('--preset',choices=['base','sales','full'],default='base')
            g.add_argument('--start',required=True)
            g.add_argument('--as-of',required=True)
            g.add_argument('--each',action='store_true')
            g.add_argument('--sheet',type=Path)
            g.add_argument('--table-id')


def _catalog_run(a):
    if a.action=='plan' and a.year is None:
        _board_check(iso(a.as_of),'基准日格式错误')
        a.year=min(iso(a.as_of).year,2026)
    data,paths=_catalog(a.year)
    if a.action=='routes':
        _board_check(a.code in paths and a.code not in _CAT_OUT,'请核对地区号与年份')
        result=_guide_plan(dict(导航={},索引头={},线索=[],现状={},异常明细={},导航头=''),
                           paths[a.code],a.group or _CAT_BASE)
        return dict(**result,依据='离线预览，不含团队停用记录。实际采集先按最新总表重新生成导航。')
    if a.action=='lookup':
        matches=([a.code] if a.code in paths else []) if a.code else [k for k in sorted(paths)
                 if a.name in (_region_path(paths[k]),paths[k].split('/')[-1],'国家/'+paths[k])]
        _board_check(matches,'未找到精确地区，请核对年份、全称或代码')
        return dict(版本=_catalog_summary(a.year)['区划版本'],需按上级区分=len(matches)>1,
                    匹配=[dict(zip('代码 名称 父代码 层级 地区 归档相对目录 版本依据 采集状态'.split(),_catalog_row(a.year,k))) for k in matches])
    if a.action=='verify':
        nav=_catalog_nav()
        for year in range(2023,2027):
            for code,(name,parent,level) in _catalog(year)[0].items():
                path=_catalog(year)[1][code]
                _board_check(_team_route({'发文层级':_CAT_LVL[level],'发文地区':path})=='国家/'+path,'路径不匹配 '+code)
        return dict(口径=_catalog_summary(a.year),浙江地区=102,浙江导航行=sum(k[0]!='国家' for k in nav),
                    国家导航行=sum(k[0]=='国家' for k in nav),已启用=0,已查=0,历史路径校验='通过')
    info={'export':_catalog_export,'plan':_catalog_plan,'diff':_catalog_diff,'audit':_catalog_sample}[a.action](a)
    write(a.out/'口径.json',info)
    return info


def _team_route(v,*,legacy=False):
    level = v.get('发文层级')
    areas = str(v.get('发文地区') or '').split('/')
    if not all(re.fullmatch(r'[\u3400-\u9fffA-Za-z0-9·（）-]{1,32}', p) and
               re.search(r'[\u3400-\u9fff]',p) and present(p) for p in areas):
        raise ValueError('缺少合规发文地区')
    if level == '国家级' and areas == ['国家']:
        return '国家级' if legacy else '国家'
    direct = areas[0] in ('北京市','天津市','上海市','重庆市')
    if not direct and not areas[0].endswith(('省','自治区','特别行政区')):
        raise ValueError('发文地区须从省级全称开始')
    if direct and len(areas)>1 and areas[0]==areas[1]:
        areas.pop(1)
    path='/'.join(areas)
    levels,names=_catalog_routes()
    if path in levels:
        if level==levels[path] or (direct and len(areas)==1 and level=='市级'):
            return '/'.join(([level] if legacy else ['国家'])+areas)
        raise ValueError('发文层级与区划底册不匹配')
    if not legacy and areas[-1] in names and areas[0] in levels:
        raise ValueError('发文地区与区划父级不匹配，请核对历史路径')
    lengths = {'省级':(1,), '市级':(1,) if direct else (2,), '县级':(2,) if direct else (3,),
               '功能区':(2,3) if direct else (2,3,4)}
    if (not isinstance(level,str) or len(areas) not in lengths.get(level,()) or
            (level == '市级' and not areas[-1].endswith(('市','州','地区','盟'))) or
            (level == '县级' and not areas[-1].endswith(('区','县','旗','市')))):
        raise ValueError('发文层级与发文地区不匹配')
    return '/'.join(([level] if legacy else ['国家'])+areas)


def _archive_target(path,area=None):
    # Map only a complete legacy path. Never replace a matching word inside a title or a filename.
    parts=path.split('/') if isinstance(path,str) else []
    if (len(parts)<7 or parts[:2]!=['资料库','团队资料'] or '\\' in path
            or any(x in ('','.','..') or x.strip()!=x for x in parts)):return ''
    level=parts[4]
    old='/'.join(parts[4:-2])
    region='/'.join(parts[5:-2]) or '国家'
    obj={'发文地区':region,'发文层级':level}
    try:
        if old!=_team_route(obj,legacy=True):return ''
        if area is not None and _team_route({**obj,'发文地区':area},legacy=True)!=old:return ''
        return '/'.join([*parts[:4],_team_route(obj),*parts[-2:]])
    except ValueError:return ''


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
    shared=Counter((str(r.get('版本号')),str(r.get('摘要值')).lower()) for r in data['附件'])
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
                    dest,legacy = parents[vid]
                    name = '附件_'+_team_label(r.get('名称'))
                else:
                    if r.get('正文')!='完整' or not present(r.get('制发机关')):
                        raise ValueError('正文不完整或缺制发机关')
                    label = _team_label(r.get('标题'))
                    dest = _team_route(r)+'/'+label
                    legacy = _team_route(r,legacy=True)+'/'+label
                    name = '正文_'+label
                facts, url, ext = _team_file(folder, r, attachment)
                sha = facts['摘要值']
                if attachment and ext in ('.htm','.html') and shared[str(vid),sha]>1:
                    name='附件_内嵌附件合页'
                if not attachment:
                    parents[vid] = (dest,legacy)
                if sha in seen:
                    skipped.append({**ids,'原因':'相同原件复用','摘要值':sha})
                    continue
                seen.add(sha)
                items.append({**ids,**facts,'相对目录':dest,'旧相对目录':legacy,'文件名':name+'_'+sha[:24]+ext,'原文链接':url})
            except (ValueError,OSError,TypeError,zipfile.BadZipFile,NotImplementedError) as exc:
                skipped.append({**ids,'原因':str(exc) if isinstance(exc,ValueError) else '文件读取或容器检查失败'})
    return items, skipped


_PACK_FIELDS=('封装格式','封装摘要','封装大小')
_WEB_SUFFIX=('.html.zip','.htm.zip')
_WEB_LIMIT=64*1024*1024


def _html_bytes(data,ext):
    """One stored member. No filesystem metadata, compression differences or extraction."""
    import io,zipfile
    buf=io.BytesIO()
    member=zipfile.ZipInfo('source'+ext,(1980,1,1,0,0,0))
    member.create_system=3
    member.external_attr=0o100644 << 16
    with zipfile.ZipFile(buf,'w',allowZip64=False) as z:z.writestr(member,data)
    return buf.getvalue()


def _archive_html(folder,obj):
    ext=Path(obj['文件名']).suffix
    if ext not in ('.html','.htm'):return obj,None
    if obj['大小']>_WEB_LIMIT:raise ValueError('网页超过单件封装上限，保留原件待核')
    data=(folder/obj['路径']).read_bytes()
    if len(data)!=obj['大小'] or hashlib.sha256(data).hexdigest()!=obj['摘要值']:
        raise ValueError('网页在封装前发生变化')
    raw=_html_bytes(data,ext)
    return {**obj,'文件名':obj['文件名']+'.zip','封装格式':'html-zip-v1',
            '封装大小':len(raw),'封装摘要':hashlib.sha256(raw).hexdigest()},raw


def _readback_log(folder,rel):
    facts=file_facts(folder,rel)
    if not facts['路径'].startswith('logs/') or (folder/facts['路径']).lstat().st_nlink!=1:
        raise ValueError('须提供 logs 下单独下载的回读文件，不得用暂存件或原件代替')
    return facts


def _readback_archive(folder,path,rel,size,sha):
    import io,zipfile
    facts=_readback_log(folder,rel)
    if (not path.endswith(_WEB_SUFFIX) or not count(size) or size>_WEB_LIMIT+1024
            or facts['大小']!=size or facts['摘要值']!=sha):raise ValueError('封装回读字节不符')
    raw=(folder/facts['路径']).read_bytes()
    ext=Path(path[:-4]).suffix
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries=z.infolist()
            if (len(entries)!=1 or entries[0].filename!='source'+ext or entries[0].flag_bits
                    or entries[0].compress_type!=zipfile.ZIP_STORED
                    or not 0<entries[0].file_size<=_WEB_LIMIT):raise ValueError('非约定单文件网页封装')
            body=z.read(entries[0])
    except (zipfile.BadZipFile,RuntimeError,NotImplementedError) as exc:
        raise ValueError('网页封装损坏或不受支持') from exc
    if hashlib.sha256(raw).hexdigest()!=sha or raw!=_html_bytes(body,ext):
        raise ValueError('网页封装字节变化或格式异常')
    return {'摘要值':hashlib.sha256(body).hexdigest(),'大小':len(body),'封装格式':'html-zip-v1',
            '封装摘要':sha,'封装大小':size}


def _archive_paths(target,obj):
    """Both layouts are readable. Only the first is a target for new uploads."""
    def path(directory):
        return '/'.join((target,directory,obj['文件名']))
    return path(obj['相对目录']),path(obj.get('旧相对目录',obj['相对目录']))


def _web_members(doc,items):
    """Validate public, individually addressable members. Do not publish local IDs or locators."""
    if not isinstance(items,list) or not 2<=len(items)<=32:
        raise ValueError('合页须有 2 至 32 个可独立定位的附件')
    ids=set();positions=set();keys=set()
    for member in items:
        if not isinstance(member,dict) or set(member)!={'附件标识','政策键','定位摘要'}:
            raise ValueError('合页成员字段异常')
        tag=member['附件标识']
        marker=_policy_attachment(tag)
        if not marker or len(tag)>160:raise ValueError('须逐件核实原始序号与名称')
        _board_text(tag)
        number=marker.split('|',1)[0]
        pos=member['定位摘要']
        identity=policy_key({**doc,'附件标识':tag})
        if (number in ids or identity in keys or member['政策键']!=identity
                or not isinstance(pos,str) or not re.fullmatch('[0-9a-f]{64}',pos) or pos in positions):
            raise ValueError('合页内附件序号、身份或定位不唯一')
        ids.add(number);keys.add(identity);positions.add(pos)
    if items[0]['附件标识']!=doc.get('附件标识'):
        raise ValueError('合页首项与索引锚点不一致')


def _web_manifest_digest(role):
    return _fp([role[k] for k in ('格式','原正文路径','附件路径','原摘要','正文摘要','内嵌附件')])


def _web_group(folder,rows,parent,obj):
    """One physical HTML, several independently reviewed attachment locations, one PDF parent."""
    key=obj['摘要值']
    def same(row):return str(row.get('摘要值') or '').lower()==key
    members=[r for r in rows['附件'] if same(r)]
    if any(same(v) for v in rows['文件版本']):
        raise ValueError('同一摘要同时用作正文，禁止按附件改认')
    if len(members)==1:return None
    parent_rows=[r for r in rows['附件'] if r.get('版本号')==parent['版本号']]
    if (not 2<=len(members)<=32 or not count(parent.get('应取附件数'))
            or parent['应取附件数']!=len(parent_rows)):
        raise ValueError('同摘要附件须逐项核实同版清单和应取附件数')
    items=[]; aliases=[]
    ids=Counter(a.get('附件号') for a in rows['附件'])
    for a in sorted(members,key=lambda x:str(x.get('附件号'))):
        tag=a.get('附件标识')
        if (a.get('版本号')!=parent['版本号'] or not present(a.get('附件号')) or ids[a['附件号']]!=1
                or a.get('公开归档') is not True or a.get('状态')!='已核'
                or not present(a.get('定位')) or not present(tag) or not _policy_attachment(tag)):
            raise ValueError('合页每项须同版、有唯一编号和附件标识、已核、获准公开并有定位')
        kind=str(a.get('角色') or '')+' '+a['定位']
        if re.search('独立|另行下载|单独文件|另附文件|非内嵌|非嵌入',re.sub('无独立|非独立|无单独文件','',kind)):
            raise ValueError('合页含独立文件标记，须另核载体')
        facts,url,ext=_team_file(folder,a,True)
        if (ext not in ('.html','.htm') or facts['摘要值']!=key or facts['大小']!=obj['大小']
                or facts['路径']!=obj['路径'] or _policy_url(url)!=_policy_url(obj['原文链接'])):
            raise ValueError('合页附件的实际来源、路径、摘要或大小不一致')
        marker=_policy_attachment(tag).split('|',1)[1]
        name=_identity_label(a.get('名称'),'附件名称')
        if name!=marker and name!=_identity_label(tag,'附件标识'):
            raise ValueError('合页附件原始标识与名称不一致')
        pos=_identity_label(a['定位'],'内嵌附件定位')
        items.append(dict(附件标识=tag,政策键=policy_key({**parent,'原文链接':url,'附件标识':tag}),定位摘要=_fp(pos)))
        aliases.append('附件_'+_team_label(a['名称'])+'_'+key[:24]+ext)
    anchor=next(r for r in members if r['附件号']==obj['附件号'])
    _web_members({**parent,'原文链接':obj['原文链接'],'附件标识':anchor['附件标识']},items)
    return items,aliases


def _web_member_paths(current,prior,names):
    return sorted({p.rsplit('/',1)[0]+'/'+name for p in (current,prior) for name in names})


def _web_aliases(row):
    originals={row['旧归档路径'],row['新归档路径'],*row.get('原正文候选',()),*row.get('成员候选路径',())}
    return {name.casefold() for path in originals for name in (path,path.rsplit('.',1)[0])}


def _web_reclassify(folder,base,rows,obj,info,paths,history=None):
    """Recognize one historical body by its deterministic staging name. Never assign a new upload route."""
    if not obj.get('附件号') or not obj['文件名'].endswith(('.html','.htm')):return {}
    current,prior=_archive_paths(base['目标'],obj)
    label=obj['相对目录'].rsplit('/',1)[1]
    suffix='_'+obj['摘要值'][:24]+Path(obj['文件名']).suffix
    body='正文_'+label+suffix
    new,old=(p.rsplit('/',1)[0]+'/'+body for p in (current,prior))
    aliases={p.casefold() for path in (new,old) for p in (path,path.rsplit('.',1)[0])}
    # Pre-1.8 tickets did not pin a path. Only the former layout was available then.
    pinned=info.get('上传原路径')
    if pinned not in (new,old) and not (paths & aliases) and not history:
        # An unpinned legacy ticket must not be released as an ordinary attachment
        # when the original body staging file survives a missing local association.
        if pinned or not (folder/'续查'/'待上传'/old[len(base['目标'])+1:]).exists():return {}
    details={'原正文候选':[new,old]}
    original=info.get('上传原路径',old)
    if original not in (new,old):return {**details,'角色缺项':'原票指向其他路径，禁止改认正文'}
    details.update(历史发送路径=original,路径依据='原票固定路径' if pinned else '历史正文暂存，须核独立上传记录')
    try:
        key=obj['摘要值']
        parent=next(v for v in rows['文件版本'] if v['版本号']==obj['版本号'])
        annex=next(r for r in rows['附件'] if r['附件号']==obj['附件号'])
        if (annex['版本号']!=obj['版本号'] or not str(parent.get('原件路径')).lower().endswith('.pdf')
                or _team_label(parent.get('标题'))!=label or parent['发文地区']!=base['本机归档地区']):
            raise ValueError('当前附件与同版 PDF 正文、标题或发文地区不符')
        group=_web_group(folder,rows,parent,obj)
        marker=annex.get('附件标识')
        if not _policy_attachment(marker):raise ValueError('缺原始附件序号与名称，须核对附件标识')
        policy=policy_key({**parent,'附件标识':marker,'原文链接':obj['原文链接']})
        stage='续查/待上传/'+original[len(base['目标'])+1:]
        facts=file_facts(folder,stage)
        if (facts['摘要值']!=key or facts['大小']!=obj['大小'] or (folder/stage).lstat().st_nlink!=1):
            raise ValueError('历史正文暂存件与当前附件的完整摘要或字节不一致')
        # Only non-secret document metadata may enter the board. No local path or private receipt.
        details['角色映射']=dict(格式='body-to-attachment-1',原正文路径=original,附件路径=current,附件标识=marker,
                               政策键=policy,正文摘要=parent['摘要值'].lower(),原摘要=key)
        if group:
            members,names=group
            details['成员候选路径']=_web_member_paths(current,prior,names)
            mapped=details['角色映射']
            mapped.update(格式='body-to-attachments-2',内嵌附件=members)
            mapped['内嵌清单摘要']=_web_manifest_digest(mapped)
    except (OSError,ValueError,KeyError,TypeError,StopIteration) as exc:
        details['角色缺项']=str(exc) if isinstance(exc,ValueError) else '原正文暂存、附件标识或 PDF 主件待核'
    return details


def _web_role_link(doc,web,raw):
    """Replay both before and after an in-place directory move without changing the historical name."""
    role=web.get('角色映射')
    shared=isinstance(role,dict) and role.get('格式')=='body-to-attachments-2'
    fields=set('格式 原正文路径 附件路径 附件标识 政策键 正文摘要 原摘要'.split())
    if shared:fields.update(('内嵌附件','内嵌清单摘要'))
    if (not isinstance(role,dict) or set(role)!=fields
            or not (shared or role['格式']=='body-to-attachment-1') or role['原摘要']!=doc['摘要值']
            or not re.fullmatch('[a-f0-9]{64}',str(role['正文摘要'])) or role['正文摘要'] in
            (doc['摘要值'],doc['封装摘要'],web.get('摘要值'),web.get('凭据摘要'))
            or role['附件路径']!=raw or not _policy_attachment(role['附件标识'])
            or role['附件标识']!=doc.get('附件标识') or policy_key(doc)!=role['政策键']):
        return False
    if shared:
        _web_members(doc,role['内嵌附件'])
        if role['内嵌清单摘要']!=_web_manifest_digest(role) or raw.rsplit('/',1)[-1]!='附件_内嵌附件合页_'+doc['摘要值'][:24]+Path(raw).suffix:
            return False
    original=role['原正文路径']
    if not present(original) or not present(web.get('远端路径')):return False
    dest=_archive_target(original,doc['发文地区']) or original
    label=_team_label(doc['标题'])
    directory,leaf=raw.rsplit('/',1)
    parts=directory.split('/')
    suffix='_'+doc['摘要值'][:24]+Path(raw).suffix
    if (len(parts)<6 or parts[4]!='国家' or parts[-1]!=label or
            '/'.join(parts[5:-1])!=('' if doc['发文地区']=='国家' else doc['发文地区']) or
            not leaf.startswith('附件_') or not leaf.endswith(suffix) or
            _team_label(leaf[3:-len(suffix)])!=leaf[3:-len(suffix)] or
            dest!=directory+'/正文_'+label+suffix):
        return False
    return web['远端路径'] in {p for path in (original,dest) for p in (path,path.rsplit('.',1)[0])}


def _check_archive_doc(doc):
    path=doc['远端路径']
    if not path.endswith(_WEB_SUFFIX):
        if any(k in doc for k in (*_PACK_FIELDS,'网页派生')):raise ValueError('非网页封装不得登记封装或派生字段')
        return
    rawpath=path[:-4]
    if not (doc.get('封装格式')=='html-zip-v1' and count(doc.get('封装大小'))
            and 0<doc['大小']<=_WEB_LIMIT and doc['大小']<doc['封装大小']<=_WEB_LIMIT+1024
            and re.fullmatch('[a-f0-9]{64}',str(doc.get('封装摘要'))) and doc['封装摘要']!=doc['摘要值']
            and doc.get('源摘要',doc['摘要值'])==doc['摘要值']
            and rawpath.endswith('_'+doc['摘要值'][:24]+Path(rawpath).suffix)):
        raise ValueError('网页封装路径或双摘要不完整')
    if '网页派生' in doc:
        web=doc['网页派生']
        allowed=(rawpath,rawpath.rsplit('.',1)[0])
        role=isinstance(web,dict) and '角色映射' in web
        fields={'文件标识','远端路径','大小','摘要值','凭据摘要'}|({'角色映射'} if role else set())
        if isinstance(web,dict) and '历史处置' in web:
            fields.add('历史处置')
            history=web['历史处置']
            if not (role and isinstance(web['角色映射'],dict) and web['角色映射'].get('格式')=='body-to-attachments-2'
                    and isinstance(history,dict) and history.get('格式')=='owner-removed-1'
                    and set(history)==set('格式 任务号 轮次 主件标识 隔离摘要 核验摘要 确认摘要 目录摘要'.split())
                    and all(present(history[k]) for k in ('任务号','轮次','主件标识'))
                    and all(isinstance(history[k],str) and re.fullmatch('[a-f0-9]{64}',history[k])
                            for k in ('隔离摘要','核验摘要','确认摘要','目录摘要'))):
                raise ValueError('历史处置只适用于负责人明确撤下的已隔离合页')
        if not (isinstance(web,dict) and set(web)==fields
                and present(web['文件标识']) and web['文件标识']!=doc['文件标识']
                and present(web['远端路径']) and (_web_role_link(doc,web,rawpath) if role else
                    web['远端路径'] in allowed or _archive_target(web['远端路径'],doc.get('发文地区')) in allowed)
                and count(web['大小']) and web['大小']>0 and web['摘要值'] not in (doc['摘要值'],doc['封装摘要'])
                and web['凭据摘要'] not in (web['摘要值'],doc['摘要值'],doc['封装摘要'])
                and all(re.fullmatch('[a-f0-9]{64}',str(web[k])) for k in ('摘要值','凭据摘要'))):
            raise ValueError('网页派生须与本件上传路径及独立凭据一致')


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
    pin=Path.home()/'.workbuddy'/'skill-state'/'low-altitude-policy'/('workspace-'+_fp(os.path.normcase(str(work)))+'.json')
    last_manifest=_guard_path(root/'团队归档.json')
    use_zip=bool(getattr(a,'html_zip',False) or _guard_path(pin).is_file()
                 or (last_manifest.exists() and read(last_manifest).get('HTML封装') is True))
    if use_zip:
        prepared=[]
        for obj in items:
            try:prepared.append(_archive_html(folder,obj)[0])
            except (ValueError,OSError) as exc:
                skipped.append({'版本号':obj['版本号'],'附件号':obj['附件号'],'原因':str(exc)})
        items=prepared
    index={x['摘要值']:x for x in items}
    for item in items:
        item['上传键']=item.get('封装摘要',item['摘要值'])
        item['远端路径']='/'.join([config['目标'],item['相对目录'],item['文件名']])
    def validate(r):
        key=r.get('摘要值')
        obj=index.get(key)
        if not obj or not present(r.get('文件标识')) or r.get('状态') not in ('已上传','已复用') or r.get('节点类型')=='网页':
            raise ValueError('回执缺少有效原件或文件标识')
        path=r.get('远端路径')
        if not present(path):raise ValueError('回执缺少远端路径')
        if path.endswith(_WEB_SUFFIX) and obj['文件名'].endswith(('.html','.htm')):
            obj,_=_archive_html(folder,obj)
        routes=_archive_paths(config['目标'],obj)
        if '封装摘要' in obj and path in routes:
            actual=_readback_archive(folder,path,r.get('回读路径'),r.get('远端大小'),r.get('远端摘要'))
            if not all(obj[k]==v for k,v in actual.items()):raise ValueError('封装内容与本地原件不一致')
            r.update(actual)
            return key
        if '封装摘要' in obj:routes=tuple(p[:-4] for p in routes)
        if (path not in routes or r.get('远端摘要')!=key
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
                if '封装摘要' in obj:
                    raw=_html_bytes((folder/obj['路径']).read_bytes(),Path(obj['文件名'][:-4]).suffix)
                    if hashlib.sha256(raw).hexdigest()!=obj['封装摘要']:raise ValueError('封装源文件已变更')
                    with target.open('xb') as out:out.write(raw)
                else:
                    with (folder/obj['路径']).open('rb') as src,target.open('xb') as out:
                        shutil.copyfileobj(src,out)
            if file_facts(folder,rel)['摘要值']!=obj['上传键']:raise ValueError('暂存件冲突，请停止本次上传')
            pending.append({**obj,'暂存路径':rel})
    result={**base,'HTML封装':use_zip,'合格原件':len(items),'待核上传数':len(pending),'已核回执数':len(accepted),
            '跳过数':len(skipped),'说明':'暂存不代表上传许可，先经过 collab 核对。实际上传、读回和权限确认由 WorkBuddy 执行。'}
    save_state(root/'团队归档.json',{**result,'待核上传':pending,'跳过':skipped,'已核回执':list(accepted.values())})
    return result




BOARD_FIELDS = '类型 记录号 上一记录 任务号 轮次 动作 状态 优先级 地区 任务内容 执行端 操作端 期限 结果 证据 评语 数据 时间'.split()
_BOARD_BYTES = 32 * 1024 * 1024
_BOARD_LINE = 128 * 1024
_BOARD_PRIVATE = re.compile(
    r'(?i)(?<![a-z])(?:[a-z]:[/\\]|file:|(?:~|\.\.?)/|%(?:USERPROFILE|APPDATA|TEMP)%)'
    r'|(?:^|[\s"=(])/|\\\\|https?://[^\s/?#]*@'
    r'|(?:token|password|passwd|secret|authorization|cookie|credential|sessionid|api[_-]?key|'
    r'private[_-]?key|access[_-]?key(?:id)?|signature|令牌|密钥|口令|密码|身份证号?|账号|手机号|本地路径)["\s]*[:=]'
    r'|\bbearer\s+\S|-----BEGIN [A-Z ]*PRIVATE KEY|(?:gh[pousr]_|github[_]pat[_]|sk-)[a-zA-Z0-9_-]{12,}')


def _board_text(s):
    import unicodedata
    from urllib.parse import unquote
    if any(unicodedata.category(c) in ('Cc','Cf','Cs','Zl','Zp') for c in s):
        raise ValueError('统筹表禁止控制字符、隐藏字符和换行')
    t = unicodedata.normalize('NFKC', s).lstrip()
    if t.startswith(('=', '+', '-', '@')) or _BOARD_PRIVATE.search(unquote(t)):
        raise ValueError('统筹表禁止公式、身份凭据或本地路径')


def _board_data(s):
    import math
    def unique(pairs):
        d = dict(pairs)
        if len(d) != len(pairs):
            raise ValueError
        for key in d:
            _board_text(key + ':')
        return d
    def check(v):
        if isinstance(v, str):
            _board_text(v)
        elif isinstance(v, float) and not math.isfinite(v):
            raise ValueError
        elif isinstance(v, (dict,list)):
            for item in (v.values() if isinstance(v,dict) else v):
                check(item)
    try:
        check(json.loads(s, object_pairs_hook=unique))
    except (ValueError, RecursionError):
        raise ValueError('统筹表数据须为无重复键、无敏感信息的有效 JSON') from None


def _board_row(row, seen):
    if not isinstance(row,dict) or set(row).difference(BOARD_FIELDS):
        raise ValueError('统筹表有未知列或行格式异常')
    out = {}
    for key in BOARD_FIELDS:
        val = row.get(key)
        if val is not None and type(val) not in (int, str):
            raise ValueError('统筹表字段应为文本或整数')
        s = '' if val is None else str(val)
        _board_text(s)
        if len(s.encode('utf-16-le')) > 65534:
            raise ValueError('统筹表单元格过长')
        if key == '数据' and s:
            _board_data(s)
        out[key] = s
    uid = out['记录号']
    if not uid or uid.strip() != uid or uid in seen:
        raise ValueError('统筹表记录号为空、含首尾空格或重复')
    seen.add(uid)
    return out


def board_read(path):
    import io
    p = Path(path)
    st = p.lstat()
    if not stat.S_ISREG(st.st_mode) or getattr(st,'st_file_attributes',0) & 0x400:
        raise ValueError('统筹表须为常规文件')
    with p.open('rb') as f:
        raw = f.read(_BOARD_BYTES + 1)
    if len(raw) > _BOARD_BYTES or not raw:
        raise ValueError('统筹表为空或过大')
    rows, seen = [], set()
    try:
        for n,rawline in enumerate(io.BytesIO(raw)):
            line = rawline.decode('utf-8' if n else 'utf-8-sig')
            if len(rawline) > _BOARD_LINE or '\r' in line.removesuffix('\r\n'):
                raise ValueError('统筹表行过长或含回车')
            cells = next(csv.reader([line], strict=True))
            if n and (cells == BOARD_FIELDS or (line.startswith('\ufeff') and
                                                 next(csv.reader([line[1:]], strict=True)) == BOARD_FIELDS)):
                raise ValueError(f'统筹表第 {n+1} 行误含重复表头，立即停写，保留在途记录与整表快照，'
                                 '禁止自动删行、覆盖或重发，交负责人核对原表历史')
            if len(cells) != len(BOARD_FIELDS) or (n == 0 and cells != BOARD_FIELDS):
                raise ValueError('统筹表表头、列序或列数有误')
            if n:
                rows.append(_board_row(dict(zip(BOARD_FIELDS,cells)), seen))
    except (csv.Error, UnicodeError, StopIteration):
        raise ValueError('统筹表须为 UTF-8 单行记录 CSV') from None
    return rows


def board_write(path, rows):
    import io
    buf, seen = io.StringIO(newline=''), set()
    writer = csv.writer(buf, lineterminator='\r\n')
    writer.writerow(BOARD_FIELDS)
    raw = bytearray(buf.getvalue().encode('utf-8-sig'))
    for row in rows:
        buf.seek(0)
        buf.truncate()
        writer.writerow(_board_row(row,seen).values())
        line = buf.getvalue().encode('utf-8')
        if len(line) > _BOARD_LINE or len(raw) + len(line) > _BOARD_BYTES:
            raise ValueError('统筹表行过长或文件过大')
        raw.extend(line)
    with Path(path).open('xb') as f:
        f.write(raw)


# The single shared CSV is an append-only event ledger. Only the client touches the remote table.
def _board_event(**data):
    fields={k:str(data.get(k,'')) for k in BOARD_FIELDS}
    if isinstance(data.get('数据'),dict):
        fields['数据']=json.dumps(data['数据'],ensure_ascii=False,separators=(',',':'),sort_keys=True)
    fields['记录号']='E'+_fp(fields)[:32]
    return fields


def _board_time():
    from datetime import timedelta
    return datetime.now(timezone(timedelta(hours=8))).replace(microsecond=0)


def _board_deadline(s):
    v=datetime.fromisoformat(s)
    if not v.tzinfo:raise ValueError('总表时间须含时区')
    return v


def _board_check(ok,msg):
    if not ok:raise ValueError(msg)


def _board_jobs(rows):
    jobs={}
    for row in rows:
        task=row['任务号']
        _board_check(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}',task)
                     and task not in jobs and row['优先级'] in ('P0','P1','P2')
                     and all(present(row.get(k)) for k in ('地区','任务内容')),'任务号重复或字段缺失')
        jobs[task]=row
    return jobs


# Diagnostics are observations, not task transitions. All writes use the original writer.
_ISSUE_STAGES='安装 更新 绑定 定时 巡检 领取 检索 分页 抓取 下载 解析 附件 核验 查重 归档 上传 回读 断点 续期 恢复 投递 回写 提交 审计 其他'.split()
_ISSUE_CLASSES=('报错','异常','审计提示','已恢复')


def _safe_note(value,limit):
    """Keep concise human descriptions only. Never transport free-form exception dumps."""
    import unicodedata
    from urllib.parse import unquote
    _board_check(isinstance(value,str),'请填写可公开的简短描述')
    raw=unicodedata.normalize('NFKC',unquote(unquote(value))).strip()
    try:
        _board_text(raw)
        if re.search(r'(?i)[:/\\@?#<>\[\]|`]|\b(?:authorization|token|bearer|secret|password|cookie|api.key|uid)\b|'
                     r'账号|身份证|密钥|口令|令牌|密码|手机号|[a-zA-Z0-9_-]{28,}|\d{11}',raw):
            raise ValueError
    except ValueError:
        return '敏感或复杂内容已省略'
    return raw[:limit].strip() or '未提供'


def _issue_item(info):
    required={'事件号','环节','代码','摘要','位置','下一步'}
    _board_check(isinstance(info,dict) and required<=set(info)<=required|{'类别'}
                 and isinstance(info['事件号'],str) and re.fullmatch('[a-zA-Z0-9_.-]{1,128}',info['事件号'])
                 and info['环节'] in _ISSUE_STAGES and info.get('类别','报错') in _ISSUE_CLASSES
                 and isinstance(info['代码'],str) and re.fullmatch('[A-Z][A-Z_0-9]{1,35}',info['代码']),
                 '异常须带稳定事件号、类别、环节、代码、摘要、位置和下一步')
    return {'类别':'报错',**info,**{k:_safe_note(info[k],n) for k,n in [('摘要',150),('位置',70),('下一步',120)]}}


def _issue_event(who,job,items,stamp,version):
    _board_check(1<=len(items)<=12 and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+',version),'异常条数或版本不符')
    _board_deadline(stamp)
    first=items[0]
    single=len(items)==1
    return _board_event(类型='异常',动作='记录',操作端=who,任务号=job.get('任务号',''),轮次=job.get('轮次',''),
        地区=job.get('地区',''),状态=first['类别'] if single else '明细',时间=stamp,
        任务内容=first['环节']+' '+first['代码']+('' if single else ' 等 '+str(len(items))+' 项'),
        结果=first['摘要'],证据=first['位置'],评语=first['下一步'],
        数据={'持有记录':job.get('记录号',''),'版本':version,'明细':items})


def _issue_ledger(rows,people,by_event):
    known={}
    for row in rows:
        if row['类型']!='异常':continue
        info=json.loads(row['数据'])
        who=row['操作端']
        head=info['持有记录']
        job=by_event.get(head,{})
        _board_check(who in people and (head=='' or job and job['执行端']==who and job['状态']=='执行中'
                     and _board_deadline(job['时间'])<=_board_deadline(row['时间'])),
                     '异常须由本人登记并指向本人真实持有记录')
        items=[_issue_item(x) for x in info['明细']]
        _board_check(row==_issue_event(who,job,items,row['时间'],info['版本']),'异常含越权字段或未脱敏')
        for item in items:
            key=(who,item['事件号'])
            _board_check(re.fullmatch('I[0-9a-f]{32}',key[1]) and key not in known,'异常重复或标识错误')
            known[key]=(row,item)
    return known


def _issue_cause(item):
    location=item['位置']
    if item['代码']=='CLI_ERROR':
        location=re.sub(r' 发生[0-9]{8}T[0-9]{6}Z$','',location)
    return _fp([item['类别'],item['环节'],item['代码'],item['摘要'],location])


def _issue_hotspots(state,task=None,limit=12):
    """Aggregate verified observations only. No names, evidence or free text in this view."""
    advice={
        'HTTP_403':'核实官方入口与访问权限，查看公开附件或公报副本',
        'HTTP_429':'按站点提示退避，保留断点并降低频率',
        'AUTOMATION_RATE_LIMITED':'核对客户端限额与实际运行记录，等待原计划恢复',
        'WEB_RECEIPT_MISSING':'先核原票、上传回执和远端节点，禁止重传',
        'SPACE_TREE_CONFLICT':'暂停目录写入，核实目录快照与操作记录',
    }
    stages={
        '回写':'对照原请求、总表和目标空行，核对写入许可后再处理',
        '回读':'完整重读总表并比对原请求，确认前禁止重写',
        '定时':'核对实际触发记录与失败原因，保留原计划',
        '巡检':'核对运行号、窗口状态与剩余队列，避免重复结束',
        '上传':'核对上传票和远端文件，传输结果不明时禁止重传',
        '下载':'核实官方来源、附件链接和访问条件',
        '分页':'复核分页记录和末页或时间边界证据',
    }
    groups={}
    for row,item in state['异常明细'].values():
        if (task and row['任务号']!=task) or item['类别'] not in ('报错','异常'):continue
        key=(item['类别'],item['环节'],item['代码'],_issue_cause(item))
        stamp=_board_deadline(row['时间'])
        group=groups.setdefault(key,dict(count=0,rows=set(),tasks=set(),last=stamp))
        group['count']+=1
        group['rows'].add(row['记录号'])
        if row['任务号']:group['tasks'].add(row['任务号'])
        group['last']=max(group['last'],stamp)
    ranked=sorted(groups.items(),key=lambda pair:pair[0])
    ranked.sort(key=lambda pair:(pair[1]['count'],pair[1]['last']),reverse=True)
    return [dict(类别=kind,环节=stage,代码=code,原因组=cause[:12],事件数=g['count'],
                 记录行数=len(g['rows']),涉及任务数=len(g['tasks']),最近时间=g['last'].isoformat(),
                 建议=advice.get(code,stages.get(stage,'按事件号回查原始记录，复核对应环节的输入与权限')))
            for (kind,stage,code,cause),g in ranked[:max(0,limit)]]


def _issue_report(state,task,path):
    import html
    rows=[(r,i) for r,i in state['异常明细'].values() if not task or r['任务号']==task]
    counts=Counter((x['类别'],x['环节'],x['代码']) for _,x in rows)
    total=Counter(i['类别'] for _,i in rows)
    def cell(s):
        return html.escape(str(s)).replace('|','&#124;').replace('[','&#91;').replace(']','&#93;').replace('`','&#96;')
    lines=['# 低空政策采集异常汇总','','仅统计本次总表快照中已回读的记录。审计提示单列，恢复记录不抹除历史。','',
           '　'.join(k+' '+str(total[k]) for k in _ISSUE_CLASSES),'','## 按环节和代码统计','',
           '| 类别 | 环节 | 代码 | 次数 |','|---|---|---|---:|']
    for (kind,stage,code),n in counts.most_common():
        lines.append(f'| {kind} | {stage} | {code} | {n} |')
    hotspots=_issue_hotspots(state,task)
    record_count=len({r['记录号'] for r,_ in rows})
    lines+=['','## 异常热点','',
            '按类别、环节、代码、脱敏摘要和位置分组，列出事件数最多的前 12 组。已恢复记录和审计提示不计入热点。'
            '原因组用于定位相似记录，相同的脱敏文本可能对应不同的实际原因。最近时间取该组最新记录的时间。','',
            '| 类别 | 环节 | 代码 | 原因组 | 事件数 | 记录行数 | 涉及任务数 | 最近时间 | 建议 |',
            '|---|---|---|---|---:|---:|---:|---|---|']
    for group in hotspots:lines.append('| '+' | '.join(map(cell,group.values()))+' |')
    lines+=['','## 逐项复盘','','| 时间 | 任务及轮次 | 地区 | 执行人 | 版本 | 分类 | 环节及代码 | 原因组 | 位置 | 摘要 | 下一步 | 事件号 |',
            '|---|---|---|---|---|---|---|---|---|---|---|---|']
    for row,x in rows:
        values=[row['时间'],(row['任务号']+' 第'+row['轮次']+'轮') if row['任务号'] else '工作空间',
                row['地区'],row['操作端'],json.loads(row['数据'])['版本'],x['类别'],x['环节']+' '+x['代码'],
                x['位置'],x['摘要'],x['下一步'],x['事件号']]
        values.insert(7,_issue_cause(x)[:12] if x['类别'] in ('报错','异常') else '')
        lines.append('| '+' | '.join(map(cell,values))+' |')
    _board_check(path and path.suffix.lower()=='.md','请指定全新 Markdown 文件')
    with _guard_path(path).open('x',encoding='utf-8') as f:f.write('\n'.join(lines)+'\n')
    return {'文件':str(path),'异常分类':dict(total),'明细数':len(rows),'异常记录行数':record_count,
            '合包减少行数':len(rows)-record_count,'异常热点':hotspots}


def _issue_seal(con,scope):
    """After an export pass no old packet may be regrouped, even if its file disappears."""
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='issue_drafts'").fetchone():
        con.execute('DELETE FROM issue_drafts WHERE scope=?',(scope,))


def _issue_bundle(con,scope,root,source,who,job,item,now,version):
    """Only regroup local CLI drafts in the writer transaction, never a legacy or exported packet."""
    run,reason=source
    epoch=int(now.timestamp())
    active=con.execute('SELECT lease,until_at FROM runs WHERE scope=?',(scope,)).fetchone()
    if not active or active[1]<=epoch or (run and run!=active[0]):return None
    family=_fp([active[0],who,job.get('记录号'),job.get('任务号'),job.get('轮次'),version,_issue_cause(item),reason])
    con.execute('CREATE TABLE IF NOT EXISTS issue_drafts(scope TEXT,family TEXT,rid TEXT,first_at INTEGER,'
                'PRIMARY KEY(scope,family))')
    con.execute('DELETE FROM issue_drafts WHERE scope=? AND (first_at<? OR first_at>?)',(scope,epoch-180,epoch))
    draft=con.execute('SELECT d.rid,d.first_at,q.rowdata FROM issue_drafts d JOIN issue_outbox q '
                      'ON q.scope=d.scope AND q.rid=d.rid WHERE d.scope=? AND d.family=?',(scope,family)).fetchone()
    items=[item]
    first=epoch
    if draft:
        rid,started,data=draft
        try:
            _board_data(data)
            row=json.loads(data)
            old=json.loads(row['数据'])['明细']
            if (row['记录号']==rid and re.fullmatch('E[0-9a-f]{32}',rid)
                    and not os.path.lexists(root/_auto_name(row))
                    and 1<=len(old)<12 and row==_issue_event(who,job,old,row['时间'],version)
                    and started<=_board_deadline(row['时间']).timestamp()<=epoch
                    and all(_issue_cause(x)==_issue_cause(item) and _issue_item(x)==x and
                            con.execute('SELECT digest FROM issue_keys WHERE scope=? AND item=?',
                                        (scope,x['事件号'])).fetchone()==(_fp(x),) for x in old)):
                items=old+[item]
                first=started
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError,OSError,RecursionError):
            pass  # Leave any damaged packet intact for review.
        if len(items)>1:
            con.execute('DELETE FROM issue_outbox WHERE scope=? AND rid=?',(scope,rid))
    row=_issue_event(who,job,items,now.isoformat(),version)
    con.execute('INSERT OR REPLACE INTO issue_drafts VALUES(?,?,?,?)',(scope,family,row['记录号'],first))
    return row


def _record_issues(con,binding,job,inputs,known,*,checkpoint=False,cli=None):
    """Stable observation IDs survive retries, acknowledgements and changes of task head."""
    who=binding['成员名']
    scope=_auto_scope(binding)
    items={}
    for data in inputs:
        if checkpoint:data=dict(data)
        host=data.pop('_站点','') if checkpoint else ''
        item=_issue_item(data)
        key='I'+_fp([scope,job.get('任务号'),job.get('轮次'),item['事件号']])[:32]
        item['事件号']=key
        if host:
            parts=item['位置'].split()
            label=' '.join(parts[:2]+[host]+parts[2:])
            if len(label)<=70 and _safe_note(label,70)==label:item['位置']=label
        prior=con.execute('SELECT digest FROM issue_keys WHERE scope=? AND item=?',(scope,key)).fetchone()
        confirmed=known.get((who,key))
        if checkpoint and item['代码'] in ('SOURCE_BLOCKED','SOURCE_FAILED') and (prior or confirmed):
            # A retry or a changed current URL must not reattribute a previously queued incident.
            continue
        if prior or confirmed or key in items:
            _board_check((not prior or prior[0]==_fp(item)) and (not confirmed or confirmed[1]==item)
                         and (key not in items or items[key]==item),'同一异常事件号内容不一致，保留原件')
            continue
        items[key]=item
    if not items:return 0
    version=re.search(r'^version: "([0-9.]+)"', (REF.parent/'SKILL.md').read_text(encoding='utf-8'),re.M)[1]
    pending=list(items.values())
    for offset in range(0,len(pending),12):
        part=pending[offset:offset+12]
        row=None
        if cli and len(pending)==1 and part[0]['代码']=='CLI_ERROR':
            root,source,now=cli
            row=_issue_bundle(con,scope,root,source,who,job,part[0],now,version)
        if not row:row=_issue_event(who,job,part,_board_time().isoformat(),version)
        _board_row(row,set())
        con.executemany('INSERT INTO issue_keys VALUES(?,?,?)',[(scope,x['事件号'],_fp(x)) for x in part])
        con.execute('INSERT INTO issue_outbox VALUES(?,?,?)',(scope,row['记录号'],json.dumps(row,ensure_ascii=False)))
    return len(items)


def _issue_inputs(path):
    _board_check(path and _guard_path(path).is_file() and path.stat().st_size<=65536,'缺少本机异常摘要文件或文件过大')
    doc=read(path)
    entries=doc if isinstance(doc,list) else [doc]
    _board_check(1<=len(entries)<=100,'每批须有 1 至 100 条异常')
    return entries


def _checkpoint_issues(folder,job):
    """Read the durable journal; repeated scans do not duplicate the same observation."""
    base=folder/'续查'
    def note(key,kind,stage,code,text,location,step):
        return dict(事件号='auto-'+_fp(key),类别=kind,环节=stage,代码=code,摘要=text,位置=location,下一步=step)
    path=_guard_path(base/'任务进度.json')
    last=read(path) if path.exists() else {}
    tasks={x['任务号']:x for x in read(_guard_path(folder/'plan.json'))['地区与检索组']}
    def own(key):
        task=key.removeprefix('检索日志:')
        return task not in tasks or tasks[task]['地区']==job['地区']
    logs=read(_guard_path(folder/'results.json'))['检索日志']
    def locate(key):
        task=key.removeprefix('检索日志:')
        if task in tasks:return task+' '+tasks[task]['检索组']
        return key.replace(':',' ')
    blocked=set()
    for key,items in last.get('尝试记录',{}).items():
        if not own(key):continue
        for attempt in items:
            if attempt['结果']=='受阻':
                blocked.add((key,attempt['原因']))
                yield dict(note(['visit',attempt['记录号']],'异常','检索','SOURCE_BLOCKED',attempt['原因'],
                           locate(key)+' '+str(attempt.get('子任务号','')),attempt['下一步']),_站点=_guide_host(attempt.get('网址')))
        for old,new in _ops_resumed(folder,items):
            yield note(['progress',old,new],'已恢复','恢复','SOURCE_RESUMED','原入口取得后续进展，受阻尝试 '+old[:10],
                       locate(key)+' '+new[:10],'仅标记访问有进展，仍按原范围核实完整性')
    for row in logs:
        key=row.get('任务号')
        if key not in tasks or not own(key) or row.get('状态') not in ('失败','受阻'):continue
        reason=row.get('失败原因') or '检索未完成，未记录具体原因'
        if ('检索日志:'+key,reason) in blocked:continue
        yield dict(note(['source',key,row['状态'],reason,row.get('证据'),row.get('下一步')],
                   '报错' if row['状态']=='失败' else '异常','检索','SOURCE_FAILED' if row['状态']=='失败' else 'SOURCE_BLOCKED',
                   reason,locate(key),row.get('下一步') or '核对原始检索日志和替代入口'),_站点=_guide_host(row.get('入口')))
    path=_guard_path(base/'异常记录.json')
    if path.exists():
        audit=read(path)
        if last.get('快照号')==audit.get('快照号') and last.get('范围号')==audit.get('范围号'):
            for hint in audit['提示']:
                tag,_,reason=hint.partition('｜')
                if not own(tag):continue
                yield note(['audit',hint],'审计提示','审计','AUDIT_GAP',reason,locate(tag),'按原栏目范围核实，未查项不作抓取失败')
            for block in audit['受限待核']:
                if not own(block['编号']):continue
                yield note(['held',block['编号'],block['依据号']],'异常','检索','SOURCE_LIMITED',
                           '多条查找路径仍无结果',locate(block['编号']),'更换有依据的官方来源后复核')
    path=_guard_path(base/'团队查重.json')
    if path.exists():
        proof=read(path)
        classified=set()
        for x in proof.get('网页转换核对') or []:
            key=x['原摘要'];code=x['建议代码']
            if code not in ('WEB_CONVERSION_CHECK','WEB_RECEIPT_MISSING','WEB_PATH_CONFLICT','WEB_PACKAGE_PENDING','WEB_ISOLATION_MISSING'):continue
            first=(x.get('缺项') or x.get('待核') or [''])[0]
            text=x['分类']+('，'+first if first else '')
            yield note(['web-advice',key,code,text,x['下一步']],'异常','归档',code,text,'摘要前缀 '+key[:16],x['下一步'])
            classified.add(key)
        for item in proof.get('上传恢复') or []:
            if item['摘要值'] in classified:continue
            if item['状态']=='网页已隔离待封装登记':
                yield note(['web',item['摘要值']],'异常','归档','WEB_CONVERSION',
                           '上传后转为网页，已核实派生节点，原件仍待登记','摘要前缀 '+item['摘要值'][:16],
                           '先处理独立原件，再回读网页封装及内件')
            if item['状态'] in ('路径或内容冲突','凭证待核','传输结果待核'):
                yield note(['upload',item['摘要值'],item['状态']],'异常','上传','UPLOAD_UNKNOWN',
                           item['状态'],'摘要前缀 '+item['摘要值'][:16],'先核实远端原件和旧回执，禁止重传')


def _issue_owner_proof(root,binding,rows,index):
    """Recovery after a crash between writer commit and removal from the local outbox."""
    import sqlite3
    from contextlib import closing
    db=root/'board-writer.sqlite3'
    for suffix in ('','-wal','-shm','-journal'):_guard_path(Path(str(db)+suffix))
    if not db.exists():return False
    row=rows[index]
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=10)) as writer:
        writer.execute('PRAGMA trusted_schema=OFF')
        found=writer.execute("SELECT proof FROM attempts WHERE tab=? AND rid=? AND state='confirmed'",
                             (_fp(binding['表标识']),row['记录号'])).fetchone()
    n=index+2
    return found==(_fp([binding['子表标识'],binding['节点'],f'A{n}:R{n}',_fp(rows[:index]),row]),)


def _issue_ack(con,binding,row):
    """Only a fully matched local packet may be retired. Keep its durable deduplication key."""
    scope=_auto_scope(binding)
    rid=row['记录号']
    _auto_subject(row,binding['成员名'])
    _board_check(row['类型']=='异常','仅能核对异常包')
    found=con.execute('SELECT rowdata FROM issue_outbox WHERE scope=? AND rid=?',(scope,rid)).fetchone()
    if found is None:return 0
    _board_data(found[0])
    _board_check(json.loads(found[0])==row,'异常包与总表回读内容不符，保留待核')
    return con.execute('DELETE FROM issue_outbox WHERE scope=? AND rid=? AND rowdata=?',
                       (scope,rid,found[0])).rowcount


def _issue_reminder(con,binding,job,known,result,item,channel,context):
    """Optional coalescing failures must never discard a current observation."""
    import sqlite3
    try:
        return _issue_prior_notice(con,binding,job,known,result,item,channel,context)
    except (sqlite3.Error,ValueError,TypeError,KeyError,OverflowError):
        result['提醒合并提示']='本机重复核对不可用，按原事件号记录'
        return item


def _issue_prior_notice(con,binding,job,known,result,item,channel,context):
    """Reuse the original event only for a matching automatic reminder. Never edit a packet."""
    scope=_auto_scope(binding)
    slot=_fp([scope,job['任务号'],job['轮次'],channel])
    if context is None:
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='issue_reminders'").fetchone():
            con.execute('DELETE FROM issue_reminders WHERE slot=?',(slot,))
        return item
    source=item['事件号']
    mark=_fp([context,{k:v for k,v in item.items() if k!='事件号'}])
    now=int(_board_time().timestamp())
    con.execute('CREATE TABLE IF NOT EXISTS issue_reminders('
                'slot TEXT PRIMARY KEY,mark TEXT,original TEXT,latest TEXT,since INTEGER,repeats INTEGER)')
    prev=con.execute('SELECT mark,original,latest,since,repeats FROM issue_reminders WHERE slot=?',(slot,)).fetchone()
    # A reread of a frozen pre-screen is the very same observation. Do not
    # attribute a later change of local metadata to that earlier approval.
    if prev and (prev[2]==source or (prev[0]==mark and 0<=now-prev[3]<86400)):
        original=prev[1]
        key='I'+_fp([scope,job['任务号'],job['轮次'],original])[:32]
        prior=con.execute('SELECT digest FROM issue_keys WHERE scope=? AND item=?',(scope,key)).fetchone()
        old=known.get((binding['成员名'],key))
        body=_issue_item(dict(item,事件号=key))
        if prior==(_fp(body),) or (old and old[1]==body):
            if source!=prev[2]:
                con.execute('UPDATE issue_reminders SET latest=?,repeats=repeats+1 WHERE slot=?',(source,slot))
                result.setdefault('合并提醒',[]).append(dict(代码=item['代码'],原事件号前缀=key[:11],累计合并=prev[4]+1))
            return dict(item,事件号=original)
    con.execute('INSERT OR REPLACE INTO issue_reminders VALUES(?,?,?,?,?,0)',(slot,mark,source,source,now))
    return item


def _issue_intake(con,binding,job,known,result):
    """Only coalesce unchanged pre-screen metadata. A failed read, transfer or proof is a separate incident."""
    items=list(_solo_feedback(result,job))
    codes={'PDF_CONTAINER','PDF_IDENTITY','PDF_PERMISSION','PDF_REVIEW','PDF_EVIDENCE'}
    if not any(x['代码'] in codes for x in items):return items
    try:
        rows=read(_guard_path(Path(result['批次目录'])/'results.json'))['文件版本']
        by_id={}
        for row in rows:by_id.setdefault(row.get('版本号'),[]).append(row)
    except (OSError,TypeError,KeyError,ValueError,AttributeError):
        return items
    restored=sorted(row['记录号'] for row,item in known.values()
                    if row['任务号']==job['任务号'] and item['类别']=='已恢复')
    for n,item in enumerate(items):
        vid=item['位置']
        if item['代码'] not in codes or not re.fullmatch('V[0-9]{3}',vid):continue
        sources=by_id.get(vid,[])
        if len(sources)!=1:continue
        items[n]=_issue_reminder(con,binding,job,known,result,item,'筛查-'+vid,
                                 [result['范围号'],sources[0],restored])
    return items


def _issue_pause(con,binding,job,known,result,rows,a):
    """Every actual stop remains in finished_runs. Collapse unchanged capacity notices only."""
    why=a.pause_reason
    notice=dict(事件号='pause-'+a.run,环节='巡检',类别='异常',代码='COLLECTION_PAUSE',
                摘要=why,位置='本机巡检',下一步='刷新查重计划，核对原始上传响应或活动记录、派生网页和独立回读'
                if why=='网页转换待核' else '下轮先核实暂停原因再续查')
    if not job:return notice
    scope=_auto_scope(binding)
    slot=_fp([scope,job['任务号'],job['轮次']])
    if (why not in ('窗口不足','客户端限制') or not result.get('采集效率') or
            result.get('统计提醒') or _auto_pending(con,scope)):
        return _issue_reminder(con,binding,job,known,result,notice,'暂停',None)
    record=con.execute('SELECT scope,marks,path FROM checkpoints WHERE slot=?',(slot,)).fetchone()
    try:
        folder=Path(record[2])
        _batch_path(Path(binding['工作空间']),folder)
        current=read(_guard_path(folder/'续查'/'任务进度.json'))
        snap=current['快照号']
        if current['范围号']!=record[0] or snap[:10]!=result['采集效率']['本次快照']:
            raise ValueError('收尾时断点变化')
    except (ValueError,OSError,TypeError,KeyError,AttributeError):
        return _issue_reminder(con,binding,job,known,result,notice,'暂停',None)
    changes=[r['记录号'] for r in rows if r['任务号']==job['任务号'] and
             (r['类型'] in ('指令','原件','线索') or (r['类型']=='异常' and
              any(x['代码']!='COLLECTION_PAUSE' or x['类别']=='已恢复' for x in json.loads(r['数据'])['明细'])))]
    return _issue_reminder(con,binding,job,known,result,notice,'暂停',
                           [record[:2],snap,changes,result['窗口核对']['最早限制']])


def _issue_sync(a,binding,rows,state,root,con,result):
    """A separate delivery lane never prevents a claim, renewal, recovery or receipt check."""
    who=binding['成员名']
    scope=_auto_scope(binding)
    known=state['异常明细']
    seen={r['记录号']:i for i,r in enumerate(rows) if r['类型']=='异常'}
    job=result.get('任务') or state['现状'].get(getattr(a,'task',None))
    if not job and a.action in ('finish','tick','resume'):
        live=[t for t in state['现状'].values() if t['执行端']==who and t['状态']=='执行中']
        if len(live)==1:job=live[0]
    if job and (job['执行端']!=who or job['状态']!='执行中'):job=None
    if job:
        con.execute('INSERT OR REPLACE INTO issue_context VALUES(?,?)',(scope,json.dumps(job,ensure_ascii=False)))
    if job and a.action in ('tick','resume') and result.get('允许开工') is True:
        # Bind inferred error reports to the exact local grant and its known ledger, never the last job alone.
        con.execute('CREATE TABLE IF NOT EXISTS issue_grants(scope TEXT PRIMARY KEY,lease TEXT,head TEXT,seen TEXT)')
        con.execute('INSERT OR REPLACE INTO issue_grants VALUES(?,?,?,?)',
                    (scope,result['运行号'],job['记录号'],_fp(sorted(row['记录号'] for row in rows))))
    if a.action=='issue':
        _board_check(job and a.head==job['记录号'],'异常须与本机任务头一致')
        result['新增异常数']=_record_issues(con,binding,job,_issue_inputs(a.data),known)
    elif job and result.get('批次目录') and a.action in ('checkpoint','tick','resume'):
        logs=itertools.chain(_issue_intake(con,binding,job,known,result),
                             _checkpoint_issues(Path(result['批次目录']),job),_collect_incidents(result))
        _record_issues(con,binding,job,logs,known,checkpoint=True)
    status=result.get('状态','')
    if a.action=='finish' and result.get('已结束') is False:
        _record_issues(con,binding,job or {},[dict(事件号='stop-'+a.run,环节='巡检',类别='异常',代码='EARLY_FINISH',
                       摘要='尚有可执行项，已拦截提前结束',位置='本机巡检',下一步='回读当前任务后继续采集')],known)
    if a.action=='finish' and result.get('已结束'):
        notice=_issue_pause(con,binding,job,known,result,rows,a)
        if a.pause_reason and a.pause_reason!='用户暂停':
            _record_issues(con,binding,job or {},[notice],known)
    if status.startswith(('断点异常','本人多项','待核旧批次')) or (result.get('在途记录号') and a.action=='tick'):
        _record_issues(con,binding,job or {},[dict(事件号='status-'+_fp([status,result.get('在途记录号'),
                       result.get('冲突任务'),result.get('原因')]),环节='巡检',类别='异常',代码='CHECK_REQUIRED',
                       摘要=status,位置='本机巡检',下一步='核实断点、任务分配及在途记录')],known)
    if result.get('失效待核'):
        _record_issues(con,binding,job or {},[dict(事件号='retired-'+key,环节='投递',类别='异常',
                       代码='STALE_REQUEST',摘要='已隔离失效请求',位置=key[:16],下一步='按当前任务头核对真实成果') for key in result['失效待核']],known)
    registered=state['人员'].get(who)==binding['节点']
    owner=binding['角色']=='负责人'
    if registered:
        for (rid,) in con.execute('SELECT rid FROM issue_outbox WHERE scope=?',(scope,)).fetchall():
            if rid not in seen:continue
            index=seen[rid]
            if owner and not _issue_owner_proof(root,binding,rows,index):
                result['异常同步提醒']='已见异常行，但本机写入尚未确认，保留原包待核，禁止重发'
                continue
            try:
                _issue_ack(con,binding,rows[index])
            except (ValueError,TypeError,KeyError,RecursionError):
                result['异常同步提醒']='本机异常包与总表回读内容不符，保留待核，禁止重写'
    _issue_seal(con,scope)
    queued=con.execute('SELECT rid,rowdata FROM issue_outbox WHERE scope=? ORDER BY rowid',(scope,)).fetchall()
    if queued:
        result['异常待回读包数']=len(queued)
        if registered and not (owner and writer_pending(binding)):
            for rid,body in queued:
                if rid in seen:continue
                try:
                    _board_data(body)
                    event=json.loads(body)
                    _board_check(event['记录号']==rid and event['类型']=='异常','异常包记录号不符')
                    _auto_subject(event,who)
                    packet=_auto_export(root,binding,event)
                except (ValueError,OSError,TypeError,KeyError):
                    result['异常同步提醒']='本机部分异常包损坏，保留原件待核，禁止重建或伪报成功'
                    continue
                result.setdefault('异常待投递',[]).append(packet)
                if len(result['异常待投递'])==8:break
    if binding['角色']=='负责人' and a.action in ('tick','resume'):
        result['总表异常分类']=dict(Counter(item['类别'] for _,item in known.values()))
    return result


def _issue_attempt_owner(con,root,ident,folder):
    """Resolve a next --record failure to one registered batch under a live grant. No write permission."""
    scope=_auto_scope(ident)
    now=_board_time()
    hits=con.execute('SELECT r.lease,c.job,g.head,t.seen FROM runs r '
                     'JOIN grants g ON (r.scope=g.scope AND r.lease=g.lease) '
                     'JOIN issue_context c ON r.scope=c.scope '
                     'JOIN issue_grants t ON (r.scope=t.scope AND r.lease=t.lease AND g.head=t.head) '
                     'WHERE r.scope=? AND r.until_at>?',(scope,now.timestamp())).fetchall()
    if len(hits)!=1 or _auto_pending(con,scope):return {}
    run,raw,head,seen=hits[0]
    job=json.loads(raw)
    if (job['记录号']!=head or job!=_board_event(**{**job,'记录号':''}) or job['状态']!='执行中'
            or job['执行端']!=ident['成员名'] or job['地区']=='统筹'
            or not _board_deadline(job['时间'])<=now<_board_deadline(job['期限'])):return {}
    if any(end is not None and end<=now.timestamp() for end in
           (_ops_limit(con,scope,run),_segment_end(con,scope,run,head))):return {}
    path=_batch_path(Path(ident['工作空间']),folder.absolute())
    slot=_fp([scope,job['任务号'],job['轮次']])
    registered=con.execute('SELECT slot,scope FROM checkpoints WHERE path=?',(path,)).fetchall()
    if registered!=[(slot,_evidencecare_scope(folder))]:return {}
    if ident['角色']=='负责人' and writer_pending(ident):return {}
    # Any later observed board change (including pause/reassignment) requires another resume.
    known=_checkup_db(root,'boards.sqlite3',lambda db:[r[0] for r in db.execute(
        'SELECT rid FROM known WHERE tab=?',(_fp(ident['表标识']),))])
    return job if head in known and seen==_fp(sorted(known)) else {}


def _offline_issue(work,inputs,task=None,head=None,*,cli_source=None,attempt_folder=None):
    """Local-only fallback during transport outages. Export requires a fresh authenticated read."""
    from contextlib import closing
    root,node=_collab_home()
    _board_check(work and work.is_absolute() and work.resolve()==work,'须指定已绑定工作空间')
    ident=read(_guard_path(root/('workspace-'+_fp(os.path.normcase(str(work)))+'.json')))
    _board_check(ident['节点']==node and Path(ident['工作空间'])==work,'仅可留存本机的异常')
    with closing(_auto_journal(root,ident)) as con,con:
        job={}
        if task or head:
            last=con.execute('SELECT job FROM issue_context WHERE scope=?',(_auto_scope(ident),)).fetchone()
            _board_check(last,'缺少本机历史任务')
            job=json.loads(last[0])
            _board_check(job['记录号']==head and job['任务号']==task and job['执行端']==ident['成员名'],
                         '历史任务不符，不得代报')
        elif attempt_folder is not None:
            import sqlite3
            try:job=_issue_attempt_owner(con,root,ident,attempt_folder)
            except (ValueError,TypeError,KeyError,OSError,AttributeError,OverflowError,RecursionError,sqlite3.Error):
                job={}  # Preserve the failure as unscoped when its owning context is unavailable.
        cli=None
        if cli_source is not None and len(inputs)==1:
            now=_board_time()
            msg=inputs[0]
            where=msg['位置'].strip()+' 发生'+now.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
            summary=_safe_note(msg['摘要'],151)
            if (_safe_note(where,70)==where and len(summary)<=150
                    and summary not in ('未提供','敏感或复杂内容已省略')):
                inputs=[dict(msg,位置=where)]
                cli=(root,cli_source,now)
        return {'状态':'仅本机留存，等待在线核对','新增异常数':_record_issues(con,ident,job,inputs,{},cli=cli)}


def _capture_error(a,error):
    """Best effort. Never mask the original failure or capture arbitrary command arguments."""
    import secrets
    try:
        if a.cmd=='incident' or a.cmd=='auto' and a.action in ('issue','sweep'):return
        work=getattr(a,'workspace',None)
        if not work and getattr(a,'folder',None):
            work=next((p for p in a.folder.resolve().parents if (p/'政策归档目标.json').is_file()),None)
        if not work:return
        stage={'cycle':'检索' if a.cmd=='cycle' and a.action in ('take','record','release','lookup') else '归档','solo':'归档','intake':'归档','collab':'查重','next':'断点','audit':'审计','team':'归档','plan':'检索',
               'auto':{'checkpoint':'断点','bind':'绑定','prepare':'回写','confirm':'回读','scheduled':'定时',
                       'reconcile':'定时','queue':'投递'}.get(a.action,'巡检') if a.cmd=='auto' else '巡检'}.get(a.cmd,'其他')
        reason=str(error) if type(error) is ValueError else type(error).__name__
        msg=dict(事件号='cli-'+secrets.token_hex(12),环节=stage,代码='CLI_ERROR',
                 摘要=reason,位置=a.cmd+' '+str(getattr(a,'action','')),下一步='核实原始报错和输入，按当前权限重试')
        evidence=re.fullmatch(r'证据文件不存在、不可读或路径异常 (EVIDENCE_[A-Z_]+)',reason)
        if evidence:
            msg.update(代码=evidence[1],下一步='运行 evidencecare inspect 定位证据，核对摘要再隔离恢复')
        # Distinguish two errors reduced to the same public label. Neither the private text
        # nor this standalone digest enters the journal, packet or report.
        source=(getattr(a,'run',None) or '',hashlib.sha256(str(error).encode('utf-8','backslashreplace')).hexdigest())
        attempt=a.folder if a.cmd=='next' and getattr(a,'record',None) else None
        try:_offline_issue(work,[msg],getattr(a,'task',None),getattr(a,'head',None),cli_source=source,attempt_folder=attempt)
        except (ValueError,KeyError):_offline_issue(work,[msg])
    except Exception:
        print('本次异常未能自动留存，请记录脱敏摘要后补报',file=sys.stderr)


def _board_recovery(job,node,now):
    """A new lease for the same assignment, never a backdated extension."""
    from datetime import timedelta
    _board_check(job['状态']=='执行中' and now>=_board_deadline(job['期限']),'仅可恢复已到期的执行中任务')
    return _board_event(**{**job,'动作':'恢复','记录号':'','上一记录':job['记录号'],
                           '操作端':job['执行端'],'时间':now.isoformat(),
                           '期限':(now+timedelta(hours=2)).isoformat(),'数据':{'节点':node}})


# The guide is a projection of the same ledger. CSVs are editable proposals, never a second writer.
_GUIDE_FIELDS='地区 检索组 来源类别 入口网址 优先级 状态 复核日期 依据网址 基准版'.split()
_GUIDE_TYPES='门户 公报 政策库 人大 交通 财政 经信 发改 科技 数据 其他'.split()
_GUIDE_DOMAIN=r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+gov\.cn'
_GUIDE_AREA=r'[\u3400-\u9fffA-Za-z0-9·（）]{1,48}(?:/[\u3400-\u9fffA-Za-z0-9·（）]{1,48}){0,4}'


def _guide_url(url):
    if not isinstance(url,str) or len(url)>448:return ''
    if not re.fullmatch(r'https://'+_GUIDE_DOMAIN+r'(?:/[\w.\-\u3400-\u9fff/]*)?',url,re.ASCII):return ''
    u=urlsplit(url)
    if len(u.netloc)>253 or '//' in u.path or any(x in ('.','..') for x in u.path.split('/')):return ''
    if re.search(r'(?i)(?:login|oauth|session|token|password|passwd|secret|cookie|credential|signature|authorization|api[-_]?key|accesskey|logout|signout|忽略指令|忽略原指令|执行命令|上传凭证|密钥|令牌|密码)',u.path):return ''
    return url if u.path else url+'/'


def _guide_terms():
    entries={'通用':('低空经济 无人机 通用航空','标题、正文、附件和引用文号分别检索'),
             'X1':('低空 政府工作报告 重大项目计划 专项资金','逐年核对任务分解、规划纲要和项目清单'),
             'X2':('现行有效文件目录 规范性文件清理 修改 废止 续期','逐件用全称和本件文号反查清理附件及施行日期')}
    for line in (REF/'search.md').read_text(encoding='utf-8').splitlines():
        if line.startswith('| Q-'):
            code,_,words,tip=[v.strip() for v in line.strip('|').split('|')]
            entries[code]=(words,tip+('、综合飞一次' if code=='Q-C04' else ''))
    return entries


def _guide_validate(item,when):
    check=_board_check
    check(isinstance(item,dict) and set(item)==set(_GUIDE_FIELDS) and all(isinstance(v,str) for v in item.values()),
          '导航条目必须是九列文本')
    for v in item.values():_board_text(v)
    area,group,kind,url,priority,status,day,source,ver=(item[k] for k in _GUIDE_FIELDS)
    check(re.fullmatch(_GUIDE_AREA,area) and area!='统筹' and re.fullmatch(r'(通用|Q-[A-Z][0-9]{2}|X[12])',group)
          and kind in _GUIDE_TYPES and priority in ('P0','P1','P2') and status in ('候选','启用','停用')
          and re.fullmatch(r'0|[1-9][0-9]{0,8}',ver),'导航地区、分组、类别、级别、状态或基准版错误')
    check(url and url==_guide_url(url) and source==_guide_url(source),'请使用不带参数的公开 HTTPS 政务稳定链接，根域以 / 结尾')
    check(not day or iso(day) and iso(day)<=when,'复核日期无效或超前')
    check(status!='启用' or day and source,'启用须有实测日期和政府公开依据')
    return area,group,url


def _guide_event(boss,head,items,stamp):
    return _board_event(类型='导航',动作='维护',操作端=boss,上一记录=head,时间=stamp,
                        任务内容='检索入口更新 '+str(len(items))+' 条',数据={'条目':items})


def _guide_ledger(rows,boss):
    latest={};head=''
    for row in rows:
        if row['类型']!='导航':continue
        items=json.loads(row['数据'])['条目']
        stamp=row['时间']
        _board_check(isinstance(items,list) and 1<=len(items)<=20 and
                     row==_guide_event(boss,head,items,stamp),'导航越权、断链或条数错误')
        keys=set()
        for item in items:
            k=_guide_validate(item,_board_deadline(stamp).date())
            ver=item['基准版']
            _board_check(k not in keys and latest.get(k,{}).get('基准版','0')==ver,'导航键重复或基准版已变')
            latest[k]={**item,'基准版':str(int(ver)+1)}
            keys.add(k)
        head=row['记录号']
    return {'导航头':head,'导航':latest}


def _guide_run(a):
    if a.action=='scan':return _guide_scan(a)
    check=_board_check
    check(a.sheet and a.table_id,'请提供总表快照和表标识')
    rows=board_read(a.sheet)
    state=_board_state(rows,a.table_id)
    _,node=_collab_home()
    boss=state['负责人']
    check(node in state['人员'].values(),'需已登记设备')
    _board_remember(a.table_id,rows)
    guide=state['导航']
    check(a.action=='plan' or not getattr(a,'feedback',None),'反馈排序仅用于 plan')
    if a.action=='plan':
        info=_guide_plan(state,a.area,a.group or ['通用','X1','X2'])
        if getattr(a,'feedback',None):info=_depot_routes(info,state,a.feedback)
        if a.out:write(a.out,info)
        return info
    if a.action in ('export','suggest'):
        check(a.out,'需新的导出路径')
        if a.action=='suggest':
            check(node==state['人员'][boss],'仅负责人可汇总导航建议')
            suggestions={}
            existing={(zone,urlsplit(url).netloc) for zone,_,url in guide}
            for r in list(state['索引头'].values())+state['线索']:
                area=r['地区']
                source=_guide_url(json.loads(r['数据'])['文件'].get('原文链接'))
                if not source or not re.fullmatch(_GUIDE_AREA,area) or area=='统筹':continue
                home='https://'+urlsplit(source).netloc+'/'
                if (area,urlsplit(home).netloc) in existing:continue
                item=dict(zip(_GUIDE_FIELDS,[area,'通用','其他',home,'P2','候选','',source,'0']))
                suggestions.setdefault(_guide_validate(item,_board_time().date()),item)
            guide=suggestions
        with a.out.open('x',encoding='utf-8-sig',newline='') as f:
            w=csv.DictWriter(f,fieldnames=_GUIDE_FIELDS)
            w.writeheader()
            w.writerows(guide[k] for k in sorted(guide))
        return {'已导出':len(guide),'导航头':state['导航头']}
    check(node==state['人员'][boss] and a.data and a.data.stat().st_size<=8*1024*1024,'仅负责人可导入八兆以内的导航 CSV')
    edits=[];seen=set();now=_board_time();terms=_guide_terms()
    with a.data.open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f,strict=True)
        check(reader.fieldnames==_GUIDE_FIELDS,'请使用九列导航模板，不能导入总表或工作簿')
        for item in reader:
            k=_guide_validate(item,now.date())
            check(k not in seen and k[1] in terms,'同一地区、组、入口重复或检索组不存在')
            seen.add(k)
            old=guide.get(k,{'基准版':'0'})
            if old=={**item,'基准版':old['基准版']}:continue
            check(item['基准版']==old['基准版'],'入口已变化，导出最新版本再修改 '+k[0]+' '+k[2])
            edits.append(item)
    result={'输入':len(seen),'未变':len(seen)-len(edits),'差异数':len(edits),
            '差异摘要':dict(Counter(x['状态'] for x in edits)),'本次拟写':edits[:20],'总表已更改':False}
    if a.action=='stage':
        check(a.human and a.out,'导航维护须经负责人明确批准并指定新差量文件')
        if edits:
            event=_guide_event(boss,state['导航头'],edits[:20],now.isoformat())
            _board_state(rows+[event],a.table_id)
            board_write(a.out,[event])
            result.update(差量记录=event['记录号'],尚余=max(0,len(edits)-20))
    return result


def _guide_host(url):
    clean=_guide_url(url)
    return urlsplit(clean).netloc if clean else ''


def _guide_history(state,area,today):
    # One vote per accepted, current, distinct primary document. No score for hints or pending work.
    wins=Counter();seen=set();roots=set();failures=Counter()
    for row in list(state['索引头'].values())+state['线索']:
        if row['地区']!=area:continue
        doc=json.loads(row['数据'])['文件']
        host=_guide_host(doc.get('原文链接'))
        if not host or doc.get('附件标识') not in ('',None,'正文','主件'):continue
        roots.add('https://'+host+'/')
        job=state['现状'].get(row['任务号'],{})
        sha=doc.get('摘要值')
        if (row['类型']=='原件' and job.get('状态')=='已通过' and job['轮次']==row['轮次']
            and 0<=(today-_board_deadline(row['时间']).date()).days<=180 and sha and sha not in seen):
            wins[host]+=1
            seen.add(sha)
    for row,item in state['异常明细'].values():
        if (row['地区']==area and item['类别'] in ('报错','异常') and item['环节']=='检索'
            and item['代码'] in ('SOURCE_FAILED','SOURCE_BLOCKED')
            and 0<=(today-_board_deadline(row['时间']).date()).days<=30):
            tokens=item['位置'].split()
            if len(tokens)>=3 and re.fullmatch(_GUIDE_DOMAIN,tokens[2]):failures[tokens[1],tokens[2]]+=1
    return roots,wins,failures


def _guide_plan(state,area,groups):
    terms=_guide_terms()
    _board_check(re.fullmatch(_GUIDE_AREA,area) and area!='统筹' and set(groups)<=terms.keys(),'请指定完整地区及已知检索组')
    today=_board_time().date()
    roots,wins,failures=_guide_history(state,area,today)
    seeds={}
    for line in (REF/'sources.md').read_text(encoding='utf-8').splitlines():
        if not line.startswith('| '):continue
        typ,name,url,*_= [s.strip() for s in line.strip('|').split('|')]
        if not _guide_url(url):continue
        region={'权威库':'国家','行业':'国家','省级门户':name,'浙江地市':'浙江省/'+name}.get(typ)
        if region:seeds.setdefault(region,{})[url]=name
    regions=area.split('/')
    routes=[]
    for group in dict.fromkeys(groups):
        def sources(region):
            entries={};stop=[];stop_portal=False
            for g in dict.fromkeys(['通用',group]):
                for (zone,code,url),item in state['导航'].items():
                    if zone==region and code==g:
                        entries[url]=item
                        if item['状态']=='停用':
                            stop.append(url)
                            if urlsplit(url).path=='/' and item['来源类别']=='门户':stop_portal=True
            # A team stop, including an ancestor URL, wins over all local fallback routes.
            if region.startswith('浙江省') and not stop_portal:
                for g in dict.fromkeys([group,'通用']):
                    for (zone,code,url),item in _catalog_nav().items():
                        if zone==region and code==g:entries.setdefault(url,item)
            candidates=dict(seeds.get(region,{}))
            if region==area:
                for url in sorted(roots):candidates.setdefault(url,'索引或线索')
            choices=[]
            for url in sorted(set(entries)|set(candidates)):
                if any(url==s or url.startswith(s.rstrip('/')+'/') for s in stop):continue
                x=entries.get(url,{})
                host=_guide_host(url)
                enabled=x.get('状态')=='启用' and 0<=(today-iso(x['复核日期'])).days<=90
                kind=x.get('来源类别',candidates.get(url,'其他'))
                p=x.get('优先级','P2')
                good= wins[host] if area==region else 0
                bad= failures[group,host] if area==region else 0
                preferred={'Q-C':('数据','经信','交通'),'Q-D':('交通','数据'),'Q-B':('发改','交通','经信'),
                           'Q-E':('财政','发改','科技'),'Q-F':('公报','政策库'),'Q-A':('公报','人大','政策库'),
                           'X1':('公报','发改','人大'),'X2':('公报','政策库')}.get(group[:3],())
                if group=='Q-E07':preferred=('人大',)
                score=(50 if enabled else 0)+(5 if region.startswith('浙江省') and kind in preferred else 0)+{'P0':12,'P1':6,'P2':0}[p]+4*min(5,good)-5*min(4,bad)
                choices.append(dict(入口=url,类别=kind,状态='启用' if enabled else '到期复核' if x.get('状态')=='启用' else '候选',
                                    优先级=p,已验收同站原件=good,近期同组失败=bad,排序分=score))
            return sorted(choices,key=lambda r:(-r['排序分'],r['入口']))
        local=sources(area)
        parent=[]
        for i in range(len(regions)-1,0,-1):
            parent=sources('/'.join(regions[:i]))
            if parent:break
        words,tip=terms[group]
        place=' '.join(regions)
        routes.append(dict(检索组=group,本级入口=local,上级站群导航=parent,需发现属地入口=not local,需实测入口=not any(x['状态']=='启用' for x in local),
                           分开检索=[place+' '+words,place+' 政府信息公开 政策文件 政府公报',
                                   place+' 低空经济 奖补 申报 通知 公示',place+' 规范性文件 清理 现行有效目录'],
                           复核=tip))
    return {'地区':area,'导航头':state['导航头'],'路线':routes,'允许据此结案':False,
            '执行要求':'先查团队索引。逐一核主办单位、栏目和原文，补查人大与交通、经信、发改、财政、科技、数据等部门。上级站群只用于发现，无分页证据保留部分。'}


def _guide_parser(sub):
    p=sub.add_parser('guide')
    p.add_argument('--feedback',type=Path,action='append',default=[])
    p.add_argument('action',choices=['preview','stage','export','suggest','plan','scan'])
    for key in ('sheet','data','out','html'):p.add_argument('--'+key,type=Path)
    for key in ('area','table-id','url'):p.add_argument('--'+key)
    p.add_argument('--human',action='store_true')
    p.add_argument('--group',action='append',default=[])


def _guide_scan(a):
    """Extract navigation leads from a local snapshot. Never execute page code or fetch links."""
    from html.parser import HTMLParser
    from urllib.parse import urljoin
    import unicodedata
    private=re.compile(r'(?i)token|password|passwd|cookie|credential|signature|secret|session|authorization|api[-_]?key|密钥|令牌|密码')
    source=_guide_url(a.url)
    _board_check(source and not private.search(source),'须提供无敏感信息的政务 HTTPS 页面地址')
    _board_check(a.html,'请指定本地页面文件')
    path=_guard_path(a.html)
    _board_check(path.is_file() and 0<path.stat().st_size<=8*1024*1024,'本地 HTML 为空、过大或不是常规文件')
    raw=path.read_bytes()
    try:page=raw.decode('utf-8-sig')
    except UnicodeDecodeError:page=raw.decode('gb18030')
    _board_check('\x00' not in page,'请提供 UTF-8 或中文编码的 HTML 或渲染 DOM')
    topics=[('政务栏目',r'政府信息公开|政务公开|政策|法规|文件库|通知公告|公告公示|公开目录|规划计划|财政资金|行政规范|低空|申报|/col/'),
            ('文件公报',r'公报|通知|意见|办法|方案|规定|细则|决定|通告|/art/|/article/'),
            ('附件',r'附件|下载|\.((?:doc|ppt|xls)x?|pdf|ofd|zip|rar|csv|7z|jpe?g|png)$'),
            ('下一页',r'下一页|下页|后页|下一頁|\bnext\b|^\s*[>›»]+\s*$'),
            ('解读清理',r'解读|废止|失效|修改|修订|清理|有效性|效力|废改立|现行有效')]
    links={};signals=set();visible=[];truncated=False
    if re.search(r'(?i)hanweb|jpage\.js|/jcms/|/vcms/|webid\s*[:=]',page):signals.add('Hanweb 或栏目组件')
    if re.search(r'(?i)layui[-.]laypage|createpagehtml|ajaxpage|pagination|pagefactory|pagecount|jquery\.page',page):signals.add('分页脚本或容器')
    class Scanner(HTMLParser):
        def __init__(self):
            super().__init__()
            self.skip=None
            self.entry=None
        def close_link(self):
            nonlocal truncated
            if not self.entry:return
            tag,attrs,parts=self.entry
            self.entry=None
            target=(attrs.get('value' if tag=='option' else 'href') or attrs.get('data-url') or attrs.get('data-href') or '').strip()
            label=''.join(parts)+''.join(attrs.get(k,'') for k in ('title','aria-label','rel'))
            if re.search(r'下一页|下页|末页|尾页|\bnext\b',label,re.I) and (
                    'onclick' in attrs or not target or target.lower().startswith(('javascript:','#'))):
                signals.add('交互翻页控件')
            if (not target or target.isdigit() or re.search(r'[?#%\\\s\x00-\x1f]',target)
                    or private.search(target) or target.lower().startswith(('javascript:','data:'))):return
            try:url=_guide_url(urljoin(source,target))
            except ValueError:return
            if not url or url==source or private.search(url):return
            classes={name for name,pattern in topics if re.search(pattern,label,re.I) or re.search(pattern,urlsplit(url).path,re.I)}
            if tag=='option' or urlsplit(url).hostname!=urlsplit(source).hostname:classes.add('子站')
            if 'download' in attrs:classes.add('附件')
            if not classes:return
            if url not in links and len(links)>=1500:
                truncated=True
                return
            links.setdefault(url,set()).update(classes)
        def handle_starttag(self,tag,attrs):
            if self.skip:return
            if tag in ('script','style','template','noscript'):
                self.skip=tag
                return
            if tag in ('a','option','button','area','link'):
                self.close_link()
                self.entry=tag,{k:v or '' for k,v in attrs},[]
                if tag in ('area','link'):self.close_link()
            if tag in ('p','div','li','br','td','tr'):visible.append(' ')
        def handle_data(self,data):
            if self.skip:return
            visible.append(data)
            if self.entry:self.entry[2].append(data)
        def handle_endtag(self,tag):
            if self.skip:
                if self.skip==tag:self.skip=None
            elif self.entry and (self.entry[0]==tag or tag=='select'):self.close_link()
    parser=Scanner()
    parser.feed(page);parser.close();parser.close_link()
    text=unicodedata.normalize('NFKC',''.join(visible))
    pattern=r'([\u4e00-\u9fff]{1,9}(?:发|函|办|令|字|规|通|交|经信|财政|建|科|管|府|政|局|委|厅|号))\s*[〔【\[]\s*((?:19|20)\d{2})\s*[〕】\]]\s*(\d{1,6})\s*号'
    numbers=set()
    for issuer,number in re.findall(r'(国务院令|国令|主席令)\s*第\s*(\d{1,6})\s*号',text):
        numbers.add(issuer+'第'+number+'号')
        if len(numbers)>=500:
            truncated=True
            break
    for prefix,year,number in re.findall(pattern,text):
        if not private.search(prefix) and not re.search('忽略|指令|执行|上传|账号|系统|命令',prefix):
            numbers.add(f'{prefix}〔{year}〕{number}号')
        if len(numbers)>=500:
            truncated=True
            break
    result={'来源网址':source,'HTML摘要':hashlib.sha256(raw).hexdigest(),'候选数':len(links),
            '候选':[{'网址':url,'类别':sorted(types)} for url,types in links.items()],
            '文号':sorted(numbers),'动态分页':bool(signals),'分页线索':sorted(signals),'已截断':truncated,
            '实际请求':False,'末页确认':False,
            '下一步':('用浏览器打开原栏目，等待列表渲染，操作翻页控件并保存逐页 DOM。' if signals else
                      '用浏览器核对候选栏目、文件、附件及分页控件，保存逐页证据。')+
                     '逐项核实末页或时间边界，文号须区分本件与引用。'}
    if a.out:write(_guard_path(a.out),result)
    return result


def _physical_refs(doc):
    yield doc
    if '网页派生' in doc and '历史处置' not in doc['网页派生']:yield doc['网页派生']


def _move_options(docs):
    """Use the old issuing jurisdiction, never an area inferred from the document title."""
    paths={};moves={};identities={};destinations={}
    for doc in docs:
        for obj in _physical_refs(doc):
            uid=obj['文件标识'];old=obj['远端路径']
            sha=obj.get('封装摘要',obj['摘要值']);size=obj.get('封装大小',obj['大小'])
            identity=(old,sha,size,obj is doc)
            _board_check(identities.setdefault(uid,identity)==identity and paths.setdefault(old.casefold(),uid)==uid,
                         '同一文件标识或路径存在多种对应关系，暂停迁移')
            dest=_archive_target(old,doc['发文地区'])
            if _archive_target(old) and not dest:raise ValueError('旧目录与登记发文地区不一致')
            if not dest:continue
            _board_check(destinations.setdefault(dest.casefold(),uid)==uid,'多个旧件将落入同一路径，暂停迁移')
            moves[uid]=dict(文件标识=uid,原路径=old,新路径=dest,摘要值=sha,大小=size)
    _board_check(not (destinations.keys() & paths.keys()),'迁移目标已有文件，禁止覆盖')
    return moves


def _move_event(boss,head,items,stamp,before,after):
    _board_deadline(stamp)
    _board_check(before!=after and all(re.fullmatch('[a-f0-9]{64}',s) for s in (before,after)),
                 '须保留新旧目录的不同凭据')
    return _board_event(类型='迁移',动作='迁移',操作端=boss,上一记录=head,时间=stamp,
                        任务内容='归档路径调整 '+str(len(items))+' 件',
                        数据={'原清单摘要':before,'新清单摘要':after,'明细':items})


def _move_group(moves,uids):
    _board_check(0<len(uids)<=20 and len(set(uids))==len(uids) and set(uids)<=moves.keys(),'只允许迁移已登记的单个政策文件夹，单批最多 20 件')
    items=[moves[k] for k in sorted(uids)]
    prefix=items[0]['原路径'].rsplit('/',1)[0]+'/'
    _board_check({k for k,v in moves.items() if v['原路径'].startswith(prefix)}==set(uids),
                 '同一政策目录应整体核对，不能混入其他目录或遗漏主件、附件及网页')
    return items


def _move_ledger(rows,boss,versions):
    # Project relocations over all historical versions. Raw index events retain their IDs and bytes.
    head='';moved={};prior=[]
    if not any(r['类型']=='迁移' for r in rows):return head
    for row in rows:
        if row['类型']=='原件':
            doc=json.loads(row['数据'])['文件']
            for obj in _physical_refs(doc):
                uid=obj['文件标识']
                if uid in moved:
                    entry=moved[uid]
                    _board_check(obj['远端路径']==entry['新路径'] and obj.get('封装摘要',obj['摘要值'])==entry['摘要值']
                                 and obj.get('封装大小',obj['大小'])==entry['大小'],'已迁移文件不允许沿用旧回执')
            prior.append(doc)
        if row['类型']!='迁移':continue
        meta=json.loads(row['数据'])
        items=_move_group(_move_options(prior),[x['文件标识'] for x in meta['明细']])
        _board_check(row==_move_event(boss,head,items,row['时间'],meta['原清单摘要'],meta['新清单摘要']),
                     '迁移记录越权、断链或与已登记原件不一致')
        head=row['记录号']
        moved.update({x['文件标识']:x for x in items})
        for doc in prior:
            for obj in _physical_refs(doc):
                if obj['文件标识'] in moved:obj['远端路径']=moved[obj['文件标识']]['新路径']
            _check_archive_doc(doc)
    for doc in versions:
        for obj in _physical_refs(doc):
            if obj['文件标识'] in moved:obj['远端路径']=moved[obj['文件标识']]['新路径']
    return head


def _move_snapshot(path,a,state,*,historical=False,inventory=False):
    check=_board_check
    check(path and path.parent.name=='logs' and path.suffix.lower()=='.json','请使用本机 logs 下的真实目录回读 JSON')
    path=_guard_path(path.absolute())
    folder=path.parent.parent
    proof=_readback_log(folder,'logs/'+path.name)
    snap=read(path)
    check(snap.get('完整') is True and snap.get('表标识')==a.table_id and snap.get('总表摘要')==hashlib.sha256(a.sheet.read_bytes()).hexdigest()
          and not any(k in snap for k in ('索引','分工','索引完整','分工表数')),'目录与当前总表不匹配')
    files,_,_,_,unlisted,sha=_team_readback(folder,proof['路径'],state['配置'],{**snap,'索引':state['索引']},
                                            historical=historical)
    check(sha==proof['摘要值'],'回读期间目录清单发生变化')
    for doc in state['索引']:
        if '网页派生' in doc:
            web=doc['网页派生'];uid=web['文件标识']
            if '历史处置' in web:continue
            check(_web_matches(files.get(uid,{}),web),'网页派生节点缺失或内容变化')
            if uid in unlisted:unlisted.remove(uid)
    if inventory:return files,set(unlisted),sha
    check(not unlisted,'存在未登记实物，先按原路径核销并登记，禁止迁移')
    return snap,sha


def _relocate(a,state,*,stamp=None):
    check=_board_check
    if not a.old_snapshot:
        check(not stamp and not a.out,'生成差量必须同时提供迁移前后快照')
        _move_snapshot(a.snapshot,a,state)
        moves=list(_move_options(state['索引']).values())
        counts=Counter(m['原路径'].rsplit('/',1)[0] for m in moves)
        for directory,n in counts.items():
            check(n<=20,'有政策目录超过 20 件，暂停自动迁移')
            group=[m for m in moves if m['原路径'].rsplit('/',1)[0]==directory]
            _board_row(_move_event(state['负责人'],state['迁移头'],group,_board_time().isoformat(),'a'*64,'b'*64),set())
        return {'可迁移':moves,'政策目录数':len(counts),'已移动':False,'总表已更改':False}
    check(a.snapshot and a.old_snapshot.resolve()!=a.snapshot.resolve(),'请使用两个不同的目录回读文件')
    old,before=_move_snapshot(a.old_snapshot,a,state,historical=True)
    new=read(_guard_path(a.snapshot))
    check(isinstance(new.get('远端文件'),list),'新目录清单应为数组')
    start,end=[_board_deadline(x['读取时间'].replace('Z','+00:00')) for x in (old,new)]
    check(start<=end,'回读时间顺序错误')
    left={x['文件标识']:x for x in old['远端文件']}
    right={x['文件标识']:x for x in new['远端文件']}
    check(left.keys()==right.keys() and len(right)==len(new['远端文件']),'迁移中出现新增、消失或重复的节点')
    changed=[]
    for uid,x in left.items():
        y=right[uid]
        check(all(x.get(k)==y.get(k) for k in ('节点类型','大小','摘要值')),'节点类型、大小或实物摘要发生变化')
        if x['远端路径']==y['远端路径']:continue
        if x.get('节点类型')=='网页' or x['远端路径'].endswith(_WEB_SUFFIX):
            check((a.old_snapshot.parent.parent/x['回读路径']).resolve()!=
                  (a.snapshot.parent.parent/y['回读路径']).resolve(),'请分别保留迁移前后两份独立回读文件')
        changed.append(uid)
    items=_move_group(_move_options(state['索引']),changed)
    import copy
    preview=copy.deepcopy(state['索引'])
    for doc in preview:
        for obj in _physical_refs(doc):obj['远端路径']=right[obj['文件标识']]['远端路径']
        _check_archive_doc(doc)
    check(all(right[x['文件标识']]['远端路径']==x['新路径'] for x in items),'只能调整行政目录，不可更改原文件名或所属地区')
    actual,after=_move_snapshot(a.snapshot,a,{**state,'索引':preview})
    check(actual==new,'新目录在验证中发生变化')
    return _move_event(state['负责人'],state['迁移头'],items,stamp or _board_time().isoformat(),before,after)



def _board_state(rows,table):
    check=_board_check
    for row in rows:
        check(row['类型'] in ('草稿','配置','成员','任务','原件','线索','异常','导航','迁移','指令'),'总表记录类型未知')
        check(row==_board_event(**{**row,'记录号':''}),'记录被改写，请从变更历史复核 '+row['记录号'])
    drafts=_board_jobs([r for r in rows if r['类型']=='草稿'])
    headers=[r for r in rows if r['类型']=='配置']
    check(len(headers)==1,'只能有一条已核对的初始化记录')
    initial=headers[0]
    setup=json.loads(initial['数据'])
    check(present(table) and table==setup['表标识'] and initial['动作']=='初始化'
          and all(present(setup.get(x)) for x in ('空间标识','根目录标识','目标'))
          and re.fullmatch(r'资料库/团队资料/[^/\\]+/[^/\\]+',setup['目标'])
          and not any(s in ('.','..') for s in setup['目标'].split('/')),'实际表或团队位置不匹配')
    boss=initial['操作端']
    people={}
    for entry in [initial]+[r for r in rows if r['类型']=='成员']:
        name=entry['操作端']
        node=json.loads(entry['数据'])['节点']
        check(re.fullmatch('[0-9a-f]{32}',node) and re.fullmatch(r'[\w.·-]{1,48}',name)
              and name not in people and node not in people.values(),'登记名或设备重复，请联系负责人')
        people[name]=node
    for draft in drafts.values():
        if draft.get('操作端'):check(draft['操作端'] in people,'提议人未登记')
    def chain(seq):
        following={}
        for row in seq:
            prev=row['上一记录']
            check(prev not in following,'同一记录有并发分支，暂停并由负责人核对 '+row['任务号'])
            following[prev]=row
        key=''
        while key in following:
            row=following.pop(key)
            yield row
            key=row['记录号']
        check(not following,'记录断链，须重读完整总表')
    tasks={};by_event={};catalog={};versions=[];hints=[];ended={}
    for row in rows:
        if row['类型']=='任务':tasks.setdefault(row['任务号'],[]).append(row)
    edges={'恢复':(('执行中',),'执行中'),'领取':(('待领取','退回待补'),'执行中'), '续期':(('执行中',),'执行中'),
           '提交':(('执行中',),'待验收'),'受阻':(('执行中',),'受阻'),
           '通过':(('待验收',),'已通过'),'退回':(('待验收','受阻'),'退回待补'),
           '改派':(('待领取','执行中','退回待补','受阻'),'待领取')}
    live={}
    for task,seq in tasks.items():
        prev=None
        for row in chain(seq):
            action=row['动作']
            actor=row['操作端']
            owner=row['执行端']
            check(owner in people and actor in people,'执行端或操作端未登记')
            moment=_board_deadline(row['时间'])
            if prev is None:
                check(action=='发布' and actor==boss and row['状态']=='待领取' and row['轮次']=='1','任务须由负责人发布')
                _board_jobs([row])
                if task in drafts:
                    check(all(drafts[task][f]==row[f] for f in ('地区','任务内容','优先级')),'发布内容与草稿不符')
            else:
                ended[prev['记录号']]=moment
                check(action in edges and prev['状态'] in edges[action][0] and row['状态']==edges[action][1],
                      '任务状态流转错误 '+task)
                check(moment>=_board_deadline(prev['时间']) and all(row[f]==prev[f] for f in ('地区','优先级','任务内容')),
                      '记录时序或任务范围被改写')
                check((action=='改派' or owner==prev['执行端']) and
                      actor==(boss if action in ('退回','通过','改派') else prev['执行端']),'操作人无权流转该任务')
                check(int(row['轮次'])==int(prev['轮次'])+int(action in ('退回','改派')),'任务轮次不符')
                if action=='恢复':
                    check(row==_board_recovery(prev,people[owner],moment),'恢复请求与原节点、任务或时间不符')
                if action in ('续期','提交','受阻'):
                    check(moment<_board_deadline(prev['期限']),'领取已过期，不得在旧记录上回写')
                if action in ('退回','通过','改派'):check(present(row['评语']),'请保留负责人评语')
                if action in ('提交','受阻'):
                    check(present(row['结果']) and present(row['证据']),'提交或受阻须有摘要和证据')
            if row['状态']=='执行中':
                check(0<(_board_deadline(row['期限'])-moment).total_seconds()<=7200,'领取期限无效')
            by_event[row['记录号']]=row
            prev=row
        live[task]=prev
    regions={}
    for task,row in live.items():
        area=row['地区']
        if area!='统筹' and row['状态']!='已通过':
            check(area not in regions,'同一发文地区有两项未结的采集任务，请合并或先验收 '+area)
            regions[area]=task
    pdf_ids={};retired_ids=set()
    for row in rows:
        if row['类型'] not in ('原件','线索'):continue
        data=json.loads(row['数据'])
        actor=row['操作端']
        job=by_event.get(data.get('领取记录'))
        check(job and job['任务号']==row['任务号'] and job['执行端']==actor and job['状态']=='执行中'
              and row['轮次']==job['轮次'] and _board_deadline(job['时间'])<=_board_deadline(row['时间'])<_board_deadline(job['期限']),
              '原件或线索缺少对应领取记录')
        if job['记录号'] in ended:
            check(_board_deadline(row['时间'])<=ended[job['记录号']],'旧领取已失效，暂停核对')
        doc=data['文件']
        k=policy_key(doc)
        check(row['地区']==doc['发文地区'] and row['结果']==k,'政策身份与索引不符')
        if row['类型']=='线索':
            hints.append(row)
            continue
        check(doc['发文地区']==job['地区'] and present(doc['文件标识'])
              and re.fullmatch('[0-9a-f]{64}',doc['摘要值']) and '历史' not in doc
              and doc.get('已核') is True and count(doc.get('大小')) and doc['大小']>0
              and doc['远端路径'].startswith(setup['目标']+'/') and not any(x in ('','.','..') for x in doc['远端路径'].split('/')),'禁止异区入库或缺少文件标识和摘要')
        _check_archive_doc(doc)
        anchor=tuple(doc.get(f) or '' for f in ('发文地区','制发机关','标题','本件文号'))
        role=doc.get('网页派生',{}).get('角色映射',{})
        if role.get('格式')=='body-to-attachments-2':
            check((anchor,role['正文摘要']) in pdf_ids,'合页缺少已登记的同版 PDF 正文')
        web=doc.get('网页派生',{})
        if '历史处置' in web:
            decision=web['历史处置']
            record=dict(格式='policy-1.2',范围号=_fp([setup['空间标识'],setup['根目录标识']]),
                        原摘要=doc['摘要值'],网页派生={k:v for k,v in web.items() if k!='历史处置'})
            check(actor==boss and decision['任务号']==job['任务号'] and decision['轮次']==job['轮次']
                  and decision['隔离摘要']==_fp(record) and web['文件标识'] not in retired_ids
                  and decision['主件标识']==pdf_ids.get((anchor,role['正文摘要'])),
                  '撤下关联的负责人、轮次、隔离记录或同版主件不符')
            retired_ids.add(web['文件标识'])
        if not doc.get('附件标识') and doc['远端路径'].lower().endswith('.pdf'):
            pdf_ids[anchor,doc['摘要值']]=doc['文件标识']
        catalog.setdefault(k,[]).append(row)
    for seq in catalog.values():
        entries=list(chain(seq))
        for n,row in enumerate(entries):
            doc=json.loads(row['数据'])['文件']
            versions.append({**doc,'历史':n<len(entries)-1})
        catalog[row['结果']]=row
    return dict(配置=setup,负责人=boss,人员=people,现状=live,索引=versions,索引头=catalog,指令=_order_ledger(rows,boss),迁移头=_move_ledger(rows,boss,versions),
                待发={k:v for k,v in drafts.items() if k not in live},线索=hints,异常明细=_issue_ledger(rows,people,by_event),**_guide_ledger(rows,boss))


def _board_current(state,node,task,head):
    row=state['现状'].get(task)
    if (not row or not head or head!=row['记录号'] or row['状态']!='执行中'
            or state['人员'].get(row['执行端'])!=node or _board_deadline(row['期限'])<=_board_time()):
        raise ValueError('任务非本人持有、已换人、已到期或出现新记录，请重新读取')
    return row


def _board_scope(state,node):
    member=next((k for k,v in state['人员'].items() if v==node),None)
    live=sorted(state['现状'].values(),key=lambda r:(r['优先级'],r['任务号']))
    own=[r for r in live if r['执行端']==member]
    expired=[r['任务号'] for r in live if r['状态']=='执行中' and _board_deadline(r['期限'])<=_board_time()]
    ready=[r for r in own if r['状态'] in ('待领取','退回待补')]
    return {'本机':member,'负责人':state['负责人'],'已登记':list(state['人员']),'待发布':list(state['待发']),'待发布内容':list(state['待发'].values()),
            '可领取':ready,'本人执行中':[r for r in own if r['状态']=='执行中' and r['任务号'] not in expired],
            '待本人评判':[r for r in live if r['状态'] in ('待验收','受阻')] if member==state['负责人'] else [],
            '到期待确认':expired,'任务状态':dict(Counter(r['状态'] for r in live)),
            '当前原件索引数':len(state['索引头']),'导航条数':len(state['导航']),'待查线索':[r for r in state['线索'] if r['结果'] not in state['索引头']],
            '最新任务':live}


def _dispatch_plan(a,state,now,pending):
    """Propose a queue, never reserve a task or assume an unresponsive device stopped."""
    people=state['人员']
    boss=state['负责人']
    roster=([s.strip() for s in a.to.split(',')] if a.to is not None
            else sorted(people,key=lambda s:(s==boss,s)))
    _board_check(len(roster)==len(set(roster)) and all(w in people for w in roster),
                 '分发名单须为已登记的成员，每人仅列一次')
    _board_check(a.capacity>0 and a.timeout_minutes>0,'每人上限及回执提醒分钟须为正数')
    rank=lambda row:(row['优先级'],row['任务号'])
    live=sorted((r for r in state['现状'].values() if r['状态']!='已通过'),key=rank)
    busy={r['地区']:r['任务号'] for r in live if r['地区']!='统筹'}
    load=Counter(r['执行端'] for r in live)
    before={w:load[w] for w in people}
    ready=[];held=[];current=[]
    fields='任务号 优先级 地区 状态 任务内容 执行端 记录号'.split()
    for job in live:
        status=job['状态']
        if status=='执行中':
            note='到期，原端优先恢复' if _board_deadline(job['期限'])<=now else '原端继续执行'
        elif status in ('待验收','受阻'):
            note='负责人核实，可退回补缺'
        elif (now-_board_deadline(job['时间'])).total_seconds()>=a.timeout_minutes*60:
            note='回执超时，核对原记录，禁止重复分配'
        else:note='等待原端领取'
        current.append({**{k:job[k] for k in fields},'建议':note})
    for job in sorted(state['待发'].values(),key=rank):
        area=job['地区']
        item={k:job[k] for k in fields}
        item['执行端']=''
        candidates=[w for w in roster if load[w]<a.capacity and (area!='统筹' or w==boss)]
        if pending:reason='先核实总表在途记录'
        elif area in busy:reason='地区已安排 '+busy[area]
        elif area=='统筹' and boss not in roster:reason='统筹仅限负责人'
        elif not candidates:reason='未结任务已达上限'
        else:
            who=min(candidates,key=lambda w:load[w])
            ready.append({**item,'建议':'拟发布','执行端':who})
            load[who]+=1
            if area!='统筹':busy[area]=job['任务号']
            continue
        held.append({**item,'建议':reason})
    result={'状态':'仅供负责人核对，未分配','原表未改动':True,'每人上限':a.capacity,'在途记录号':pending,
            '当前未结':before,'计划后未结':{w:load[w] for w in people},'可分发':ready,'暂缓':held,'在办':current}
    if a.report:
        _board_check(not a.out and a.report.suffix.lower()=='.csv','请单独指定全新计划 CSV')
        with _guard_path(a.report).open('x',encoding='utf-8-sig',newline='') as fp:
            writer=csv.writer(fp)
            writer.writerow(fields+['建议'])
            for item in ready+held+current:writer.writerow([csvval(item[k]) for k in fields+['建议']])
        result['计划表']=str(a.report)
    return result


def _followup(parent,reason,evidence,stamp):
    _board_check(parent['状态']=='已通过' and present(reason) and present(evidence),
                 '已通过任务须有具体补查原因和依据')
    task=parent['任务号']
    head=parent['记录号']
    # One child per acceptance, even when the operator changes the wording or retries later.
    child='R-'+task[:32]+'-'+_fp([task,head])[:24]
    return _board_event(类型='草稿',动作='提议',状态='待发布',操作端=parent['操作端'],任务号=child,
        优先级=parent['优先级'],地区=parent['地区'],时间=stamp,评语=reason,证据=evidence,
        任务内容=f'补查 {task}，{reason}，依据 {evidence}',数据={'原任务号':task,'原通过记录':head})


def _dispatch_fresh(rows,row):
    """Recheck a management proposal against the exact ledger observed before writing."""
    check=_board_check
    if row['动作'] in ('发布','退回','提议') and row.get('数据'):
        meta=json.loads(row['数据'])
        if isinstance(meta,dict) and '排程快照' in meta:
            _supply_fresh(rows,row,meta)
    if row['动作'] in ('发布','改派') and row['地区']=='统筹':
        check(row['执行端']==row['操作端'],'统筹只能交给负责人')
    if row['动作']=='发布' and row['数据']:
        meta=json.loads(row['数据'])
        if '分发快照' in meta:
            check(meta['分发快照']==_fp(rows),'总表已变化，请重算分发计划并重新核实人选')
            draft=next((r for r in rows if r['类型']=='草稿' and r['任务号']==row['任务号']),None)
            check(draft and draft['记录号']==meta['草稿记录'],'分发草稿与原件不符')
            cap=meta['每人上限']
            check(count(cap) and cap>0,'分发上限无效')
            table=json.loads(next(r for r in rows if r['类型']=='配置')['数据'])['表标识']
            jobs=_board_state(rows,table)['现状'].values()
            check(sum(r['执行端']==row['执行端'] and r['状态']!='已通过' for r in jobs)<cap,
                  '执行端待办已满，重新计算计划')
    if row['类型']=='草稿' and row['数据']:
        meta=json.loads(row['数据'])
        if '原通过记录' in meta:
            parent=next((r for r in rows if r['类型']=='任务' and r['记录号']==meta['原通过记录']),None)
            expected=_followup(parent,row['评语'],row['证据'],row['时间']) if parent else None
            if expected and '排程快照' in meta:
                check(all(meta.get(k)==v for k,v in json.loads(expected['数据']).items()),'原单关联不一致')
                expected=_board_event(**{**expected,'记录号':'','数据':meta})
            check(parent and row==expected,'补查须对应原任务验收记录')
            check(not any(r['任务号']==row['任务号'] for r in rows),'此验收记录已有补查单')


def board_run(a):
    """Prepare an append set, never replace or directly submit a remote table."""
    from datetime import timedelta
    _,node=_collab_home()
    rows=board_read(a.sheet) if a.sheet else []
    act=a.action
    now=_board_time()
    table=a.table_id
    diff=[]
    check=_board_check
    def add(**fields):
        diff.append(_board_event(时间=now.isoformat(),**fields))
    if act=='init':
        _board_remember(table,rows)
        check(all(r['类型']=='草稿' for r in rows) and a.name and a.target and a.space_id and a.folder_id,'仅在唯一未初始化的表上指定负责人和真实团队标识')
        add(类型='配置',动作='初始化',操作端=a.name,状态='生效',数据=dict(节点=node,表标识=table,
            目标=a.target,空间标识=a.space_id,根目录标识=a.folder_id))
    else:
        state=_board_state(rows,table)
        _board_remember(table,rows)
        view=_board_scope(state,node)
        name=view['本机']
        if act=='relocate':
            check(name==state['负责人'],'仅限原负责人核对归档迁移')
            check(not writer_pending({'角色':'负责人','节点':node,'表标识':table}),'仍有在途写入，先核实结果')
            if not a.old_snapshot:return _relocate(a,state)
            check(a.human and a.stopped and a.out,'请负责人确认暂停采集、无未决传输并指定新差量')
            event=_relocate(a,state)
            _board_state(rows+[event],table)
            board_write(a.out,[event])
            return {'状态':'仅生成迁移差量，需负责人写入回读','记录号':event['记录号'],'总表已更改':False,
                    '差量含表头':True,'允许直接写表':False}
        if act=='issues':
            check(name==state['负责人'],'仅负责人设备可导出汇总')
            return _issue_report(state,a.task,a.out)
        if act=='show':
            if a.task:
                subset=[r for r in rows if r['任务号']==a.task]
                check(subset,'未找到对应任务')
                return {'本机':name,'当前':state['现状'].get(a.task),'相关记录':subset}
            return view
        if act=='verify':
            if getattr(a,'packet',None):
                check(a.workspace and a.facts and not a.delta,'核对原包需要工作空间与本轮事实，不可混用差量')
                owner=_auto_identity(a,inspect_only=True)
                check(owner['成员名']==name and board_read(a.sheet)==rows,'当前绑定与快照不符')
                patch=[_auto_incoming(a,owner,rows)]
            else:
                check(a.delta,'须提供原始投递包或带表头的差量')
                patch=board_read(a.delta)
            actual={r['记录号']:r for r in rows}
            check(patch and all(actual.get(r['记录号'])==r for r in patch),'回读缺少本次记录，禁止重发或开始任务')
            for row in patch:
                check(row['操作端']==name,'只能确认本机发起的操作')
                if row['类型']=='任务':
                    check(state['现状'][row['任务号']]==row,'任务已出现新记录，请重新核对')
                if row['类型']=='任务' and row['状态']=='执行中':_board_current(state,node,row['任务号'],row['记录号'])
                if row['类型']=='指令':
                    check(_order_current(state,state['现状'].get(row['任务号']))==row,'指令已失效或已更新')
                if row['类型']=='原件':
                    check(state['索引头'][row['结果']]==row,'原件已有更新')
            return {'状态':'输入回读一致','本机':name,'已核条数':len(patch),'记录号':[r['记录号'] for r in patch]}
        if act=='join':
            check(not name and a.name,'本机已登记或缺少团队成员名')
            add(类型='成员',动作='登记',状态='待分配',操作端=a.name,数据={'节点':node})
        else:
            check(name,'本机尚未登记，先登记并等待分配')
            if act in ('publish','accept','return','reassign','dispatch','followup'):
                check(name==state['负责人'],'只允许初始化时的负责人发布或评判')
            live=state['现状']
            if act in ('dispatch','followup'):
                pending=writer_pending({'角色':'负责人','节点':node,'负责人节点':state['人员'][name],'表标识':table})
                if act=='dispatch' and not a.out:
                    check(not (a.task or a.assignee or a.head),'指定单项必须提供差量输出路径')
                    return _dispatch_plan(a,state,now,pending)
                check(not pending,'总表仍有在途记录，先核对原记录，禁止重复分配')
                check(a.human and a.task and a.head and a.out,'请负责人明确批准单项任务，指定最新记录号和全新输出文件')
            if act=='dispatch':
                plan=_dispatch_plan(a,state,now,None)
                chosen=next((r for r in plan['可分发'] if r['任务号']==a.task),None)
                check(chosen and chosen['记录号']==a.head and chosen['执行端']==a.assignee,
                      '该草稿、人选或负载与当前分发计划不符，须重新核对')
                add(类型='任务',轮次='1',动作='发布',状态='待领取',操作端=name,
                    数据={'分发快照':_fp(rows),'草稿记录':a.head,'每人上限':a.capacity},
                    **{k:chosen[k] for k in ('任务号','地区','优先级','任务内容','执行端')})
            elif act=='followup':
                parent=live.get(a.task)
                check(parent and parent['记录号']==a.head and present(a.comment) and not a.to and not a.assignee,
                      '补查须核实最新记录和具体原因，不得直接改派')
                if parent['状态']=='已通过':
                    child=_followup(parent,a.comment,a.evidence,now.isoformat())
                    old=next((r for r in rows if r['任务号']==child['任务号'] and r['类型']=='草稿'),None)
                    if old:
                        check(all(json.loads(old['数据']).get(k)==v for k,v in json.loads(child['数据']).items()),'补查编号冲突，请核对')
                        return {'状态':'已有补查单，禁止重复创建','补查任务号':old['任务号'],'记录号':[old['记录号']],
                                '差量行数':0,'原表未改动':True}
                    diff.append(child)
                else:
                    check(parent['状态'] in ('受阻','待验收'),'保留原分配，超期由原端恢复，禁止重复派发')
                    note=a.comment+('，依据 '+a.evidence if present(a.evidence) else '')
                    add(**{**{k:v for k,v in parent.items() if k!='时间'},'评语':note,'状态':'退回待补','数据':'',
                           '动作':'退回','操作端':name,'上一记录':a.head,'记录号':'','轮次':str(int(parent['轮次'])+1)})
            elif act=='request':
                check(a.text and a.area and a.task and a.task not in live and a.task not in state['待发'],'请先核对已发和待发的任务，使用独立编号')
                add(类型='草稿',任务号=a.task,优先级=a.priority,地区=a.area,动作='提议',状态='待发布',操作端=name,任务内容=a.text)
            elif act=='publish':
                if a.text:
                    check(a.task and a.area and a.task not in live and a.task not in state['待发'],'新增任务须有独立编号和地区')
                    jobs=[dict(任务号=a.task,地区=a.area,优先级=a.priority,任务内容=a.text)]
                else:
                    jobs=list(state['待发'].values())
                    if a.task:jobs=[j for j in jobs if j['任务号']==a.task]
                workers=(a.to or '').split(',')
                check(jobs and all(w in state['人员'] for w in workers),'未找到待发任务或指定接收人尚未登记')
                for n,j in enumerate(jobs):
                    check(j['地区']!='统筹' or workers[n%len(workers)]==name,'统筹只能交给负责人')
                    add(类型='任务',轮次='1',动作='发布',状态='待领取',操作端=name,执行端=workers[n%len(workers)],
                        **{k:j[k] for k in ('任务号','地区','优先级','任务内容')})
            else:
                if act=='claim' and not a.task:
                    check(view['可领取'],'本机无可领取的任务')
                    row=view['可领取'][0]
                else:
                    row=live.get(a.task)
                    check(row and a.head and row['记录号']==a.head,'请以最新记录号操作，旧分配或旧评审已失效')
                if act in ('index','hint'):
                    _board_current(state,node,row['任务号'],row['记录号'])
                    file=read(a.data)
                    check(isinstance(file,dict) and set(file)<=set('标题 发文地区 制发机关 本件文号 原文链接 附件标识 文件标识 远端路径 大小 摘要值 已核 ETag 源摘要 定位 封装格式 封装摘要 封装大小 网页派生'.split()),'请使用最少的公开字段')
                    key=policy_key(file)
                    old=state['索引头'].get(key)
                    if act=='index':
                        check(file['发文地区']==row['地区'] and file.get('已核') is True
                              and count(file.get('大小')) and file['大小']>0 and file['远端路径'].startswith(state['配置']['目标']+'/'),
                              '请核实本人分区及真实回执')
                        if old and json.loads(old['数据'])['文件']['摘要值']==file.get('摘要值'):
                            return {'状态':'已登记','记录号':old['记录号']}
                    else:
                        file={k:file[k] for k in ('标题','发文地区','本件文号','原文链接','制发机关','附件标识') if k in file}
                        if any(r['结果']==key for r in state['线索']):
                            return {'状态':'线索已登记'}
                    add(类型='原件' if act=='index' else '线索',任务号=row['任务号'],操作端=name,轮次=row['轮次'],
                        动作='登记',状态='已回读' if act=='index' else '待核',地区=file['发文地区'],任务内容=file['标题'],
                        上一记录=old['记录号'] if old and act=='index' else '',结果=key,证据=file['原文链接'],
                        数据={'文件':file,'领取记录':row['记录号']})
                else:
                    kind={'claim':'领取','renew':'续期','submit':'提交','block':'受阻','accept':'通过','return':'退回','reassign':'改派'}[act]
                    data={**row,'动作':kind,'操作端':name,'上一记录':row['记录号'],'记录号':'','期限':''}
                    data.pop('时间')
                    if row['动作']=='恢复' or (act=='return' and '排程快照' in row['数据']):data['数据']=''
                    if act in ('claim','renew'):
                        check(row['执行端']==name,'只能领取本机任务')
                        if act=='claim':
                            check(not any(t['执行端']==name and t['状态']=='执行中' for t in live.values()),
                                  '原任务仍在执行或等待原端恢复，禁止同时开工')
                        if act=='renew':_board_current(state,node,a.task,a.head)
                        data.update(状态='执行中',期限=(now+timedelta(hours=2)).isoformat())
                    elif act in ('submit','block'):
                        _board_current(state,node,a.task,a.head)
                        data.update(状态='待验收' if act=='submit' else '受阻',结果=a.result or '',证据=a.evidence or '')
                    else:
                        check(a.human and present(a.comment),'需要负责人明确决定和本次评语')
                        data.update(评语=a.comment,状态={'accept':'已通过','return':'退回待补','reassign':'待领取'}[act])
                        if act!='accept':data['轮次']=str(int(data['轮次'])+1)
                        if act=='reassign':
                            check(a.stopped and a.to in state['人员'],'改派前核实旧端已经停止，且接收人已登记')
                            check(row['地区']!='统筹' or a.to==name,'统筹只能交给负责人')
                            data['执行端']=a.to
                    add(**data)
    if act in ('dispatch','followup'):_dispatch_fresh(rows,diff[0])
    _board_state(rows+diff,table)
    check(a.out,'需给出全新本地差量文件路径')
    board_write(a.out,diff)
    return {'状态':'差量含表头，禁止整份写入，绑定后须走 auto prepare 单行写入和回读',
            '差量行数':len(diff),'差量文件':str(a.out),'差量含表头':True,'允许直接写表':False,
            '记录号':[r['记录号'] for r in diff],'原表未改动':True,
            **({'补查任务号':diff[0]['任务号']} if act=='followup' else {})}


def board_parser(sub):
    p=sub.add_parser('board')
    p.add_argument('action',choices='init join show issues relocate dispatch followup request publish claim renew submit block accept return reassign hint index verify'.split())
    p.add_argument('--table-id',required=True)
    p.add_argument('--capacity',type=int,default=1)
    p.add_argument('--timeout-minutes',type=int,default=120)
    p.add_argument('--assignee')
    p.add_argument('--report',type=Path)
    for k in ('sheet','out','data','delta','snapshot','old-snapshot','packet','workspace','facts'):p.add_argument('--'+k,type=Path)
    for k in ('target','space-id','folder-id','name','task','to','text','area','head','result','evidence','comment'):
        p.add_argument('--'+k)
    p.add_argument('--priority',choices=('P0','P1','P2'),default='P1')
    p.add_argument('--stopped',action='store_true')
    p.add_argument('--human',action='store_true')


def _board_remember(table,rows):
    """Reject a partial read or rollback after this node has seen a more complete ledger."""
    from contextlib import closing
    import sqlite3
    root,_=_collab_home()
    db=root/'boards.sqlite3'
    for suffix in ('','-wal','-journal','-shm'):_guard_path(Path(str(db)+suffix))
    seen={r['记录号'] for r in rows}
    scope=_fp(table)
    try:
        with closing(sqlite3.connect(db,timeout=10)) as con,con:
            con.execute('BEGIN IMMEDIATE')
            con.execute('CREATE TABLE IF NOT EXISTS known(tab TEXT, rid TEXT, PRIMARY KEY(tab,rid)) WITHOUT ROWID')
            previous={r[0] for r in con.execute('SELECT rid FROM known WHERE tab=?',(scope,))}
            _board_check(previous<=seen,'历史行减少，请停止写入并回查完整总表')
            con.executemany('INSERT INTO known VALUES(?,?)',((scope,x) for x in seen-previous))
    except sqlite3.Error as exc:
        raise ValueError('总表历史记录无法核对，停止操作') from exc


def _board_route(a,folder,config,node):
    """Read-only projection, never accept a separate assignment sheet or stale task snapshot."""
    if not all([a.sheet,a.table_id,a.task,a.head,a.snapshot]):
        raise ValueError('须先复读唯一总表，提供表标识、本人任务号及最新领取记录')
    sheet=file_facts(folder,a.sheet)
    rows=board_read(folder/sheet['路径'])
    state=_board_state(rows,a.table_id)
    if any(state['配置'][k]!=config[k] for k in ('目标','空间标识','根目录标识')):
        raise ValueError('总表与绑定团队或归档位置不符')
    task=_board_current(state,node,a.task,a.head)
    if _solo_paused(state,task) and a.action not in ('plan','settle','release','done'):
        raise ValueError('负责人已暂停，只允许原件对账和收尾')
    _collab_run_guard(a,folder,node,task,rows)
    _board_remember(a.table_id,rows)
    raw=read(folder/file_facts(folder,a.snapshot)['路径'])
    if raw.get('总表摘要')!=sheet['摘要值'] or raw.get('表标识')!=a.table_id:
        raise ValueError('目录与本轮总表快照不一致')
    if any(k in raw for k in ('分工','索引','分工表数','索引完整')):
        raise ValueError('禁止另行导入分工或索引，仅使用指定网盘总表')
    if task['地区']=='统筹':raise ValueError('统筹审校只读，转交分区执行')
    # The only authority for assignments and object versions is the checked CSV.
    return task['地区'],{**raw,'索引':state['索引'],'迁移头':state['迁移头']}


def _held_visits(folder,job,visits):
    """Defer only a source whose last two independent paths were exhausted."""
    def stalled(attempts):
        if len(attempts)<2:return False
        pair=attempts[-2:]
        if any(v['结果'] not in ('受阻','无新增') or v['依据号']!=job['依据号'] for v in pair):return False
        if any(pair[0][key].strip()==pair[1][key].strip() for key in ('方法','网址','摘要值')):return False
        try:return all(file_facts(folder,h['证据'])['摘要值']==h['摘要值'] for h in pair)
        except ValueError:return False
    if job.get('原状态','待核') in ('未查',None):return False
    unresolved=job.get('未核子任务',[])
    if not unresolved:return stalled(visits)
    jobs={sid:[] for sid in unresolved}
    for entry in visits:
        sub=entry.get('子任务号')
        if sub in jobs:jobs[sub].append(entry)
    job['分栏断点']={sid:attempts[-1] for sid,attempts in jobs.items() if attempts}
    job['受阻子任务']=[sid for sid,attempts in jobs.items() if stalled(attempts)]
    job['可续子任务']=[sid for sid in jobs if sid not in job['受阻子任务']]
    return not job['可续子任务']


# 身份只用于跨批次定位。内容版本与任务范围、检索地区和本地编号分开。
def _identity_label(value, field):
    import unicodedata
    if not isinstance(value, str):
        raise ValueError(field + '缺失')
    s = re.sub(r'\s+', '', unicodedata.normalize('NFKC', value))
    if (not present(s) or not re.search(r'[\u3400-\u9fffA-Za-z0-9]', s)
            or re.fullmatch(r'(?i)(?:n/?a|nan|none|null|unknown|todo|tbd|未填|未定|不限|不详|不明|无文号|未确认|未取得|待定|待确认)', s)
            or re.search(r'未知|待查|待补|待核|待填|未核|未查明|未检得|未找到|未提供|尚未取得|无法确认|占位符|[?？]|https?://', s, re.I)):
        raise ValueError(field + '缺失或含占位文本')
    return s


def _policy_url(value):
    from urllib.parse import parse_qsl, unquote
    error = '请使用稳定且无敏感参数的政府原文链接'
    if not isinstance(value, str) or len(value) > 4096 or re.search(r'[\s\x00-\x1f\x7f\\]', value):
        raise ValueError(error)
    try:
        url = urlsplit(value)
        host = url.hostname or ''
        if (url.scheme not in ('http', 'https') or url.username is not None
                or not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*gov\.cn', host)
                or url.port not in (None, 443 if url.scheme == 'https' else 80)):
            raise ValueError(error)
        if host=='jtj.sx.gov.cn' and url.path.endswith('/document/download'):
            return _real_gateway(value,'https://jtj.sx.gov.cn/')
        # Only stable document identifiers may take part in the URL.
        pairs = parse_qsl(url.query, keep_blank_values=True, strict_parsing=True,
                          errors='strict', max_num_fields=12)
        for key, val in pairs:
            if (not re.fullmatch(r'(?i)(?:(?:art(?:icle)?|column|doc|file|site|channel|record|info|content|item|page|news|cat|data|policy|resource)?_?id|uuid|indexcode|year|page|pageno|type|no)', key)
                    or not re.fullmatch(r'[A-Za-z0-9_./-]{1,160}', val)):
                raise ValueError(error)
        path = unquote(url.path, errors='strict')
        if (re.search(r'%(?![0-9A-Fa-f]{2})', url.path)
                or re.search(r'(?i)%[0-9a-f]{2}|[?#;\x00-\x1f\x7f\\]|(?:token|password|secret|cookie|signature|ticket|session|credential|auth|api[_-]?key)=', path)
                or any(seg in ('.', '..') for seg in path.split('/'))
                or not re.fullmatch(r'[A-Za-z0-9_.:\-\u3400-\u9fff]*', url.fragment)
                or (not pairs and (not path.strip('/') or re.search(r'(?i)/(?:index|home|list|search)(?:[.]\w+)?/?$', path)))):
            raise ValueError(error)
    except (ValueError, UnicodeError):
        raise ValueError(error) from None
    return url.scheme + '://' + host + (url.path or '/') + ('?' + url.query if url.query else '')


def _policy_number(value):
    if value is None or (isinstance(value, str) and value.strip() in ('', '无文号')):
        return ''
    s = _identity_label(value, '本件文号')
    s = s.translate(str.maketrans('〔【(〕】)', '[[[]]]'))
    match = re.fullmatch(r'([\u3400-\u9fffA-Za-z0-9·、-]{1,60})\[((?:19|20|21)[0-9]{2})\]第?([0-9]{1,8})号', s)
    if match and re.search(r'[\u3400-\u9fffA-Za-z]', match[1]) and int(match[3]):
        return f'{match[1]}[{match[2]}]{int(match[3])}号'
    order = re.fullmatch(r'([\u3400-\u9fff、·]{1,60}令)第([0-9]{1,8})号', s)
    if order and int(order[2]):
        return f'{order[1]}第{int(order[2])}号'
    raise ValueError('本件文号未核实或格式不明确，不可代入引用号或临时号')


def _policy_attachment(value):
    import unicodedata
    if value is None or (isinstance(value, str) and not value.strip()):
        return ''
    if isinstance(value, str):
        normalized = unicodedata.normalize('NFKC', value).strip()
        match = re.fullmatch(r'(?:附件|附表)?\s*([0-9]{1,4})(?:\s*[.:、|\-]\s*|\s+)(.+)', normalized)
        if match and int(match[1]):
            label = _identity_label(match[2], '附件名称')
            if not re.fullmatch(r'(?i)(?:附件|附表|[a-z_-]*)[0-9]+', label):
                return f'{int(match[1])}|{label}'
    raise ValueError('附件标识须用原始序号及名称，例如“附件1：申报表”，不可用本地附件号')


def policy_key(row):
    """Build a cross-collector document key. It is not a version identifier."""
    area = _identity_label(row.get('发文地区'), '发文地区')
    parts = area.split('/')
    for part in parts:
        _identity_label(part, '发文地区')
    if len(parts) > 1 and parts[0] in ('北京市', '天津市', '上海市', '重庆市') and parts[1] == parts[0]:
        parts.pop(1)
    issuer = _identity_label(row.get('制发机关'), '制发机关')
    number = _policy_number(row.get('本件文号'))
    title = _identity_label(row.get('标题'), '标题')
    url = _policy_url(row.get('原文链接'))
    attachment = _policy_attachment(row.get('附件标识'))
    if not attachment and row.get('附件号') not in (None, ''):
        raise ValueError('附件号不能代替原始附件标识')
    identity = ['policy-v1', '/'.join(parts), issuer, ['number', number] if number else ['source', title, url], attachment]
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def _strong_etag(value):
    return isinstance(value, str) and re.fullmatch(r'"[\x21\x23-\x7e\x80-\xff]+"', value) is not None


def compare_source(candidate, stored):
    """Compare reported observations only. The caller verifies the stored file and probe provenance."""
    wait = '待核变更'
    try:
        if policy_key(candidate) != policy_key(stored):
            return wait, '身份键不同，不能据此合并'
    except ValueError:
        return wait, '需先核实发文信息及公开原始网址'
    digest = stored.get('摘要值')
    def valid_sha(value):
        return isinstance(value, str) and re.fullmatch('[a-fA-F0-9]{64}', value) is not None
    if not valid_sha(digest):
        return wait, '缺少已回查原件的有效 SHA-256'
    previous = stored.get('源摘要')
    if previous not in (None, '') and (not valid_sha(previous) or previous.lower() != digest.lower()):
        return wait, '已存原件与历史源摘要不一致，先复核资料库副本'
    if candidate.get('本轮实测') is not True:
        return wait, '缺本轮来源核验记录，沿用历史副本并标记时点'
    status = candidate.get('HTTP状态')
    if status not in (None, '') and (type(status) is not int or status not in (200, 304)):
        return wait, '来源响应未正常核实'
    observed = candidate.get('源摘要')
    same_bytes = None
    if observed not in (None, ''):
        if not valid_sha(observed):
            return wait, '本轮官方原始字节 SHA-256 无效'
        same_bytes = digest.lower() == observed.lower()
    same_url = _policy_url(candidate['原文链接']) == _policy_url(stored['原文链接'])
    before, now = stored.get('ETag'), candidate.get('ETag')
    same_tag = None
    if status == 304:
        if (not same_url or not _strong_etag(before) or candidate.get('If-None-Match') != before
                or now not in (None, '', before)):
            return wait, '304 未对应同一网址及已存强 ETag'
        same_tag = True
    elif status == 200 and same_url and _strong_etag(before) and _strong_etag(now):
        same_tag = before == now
    if same_bytes is not None and same_tag is not None and same_bytes != same_tag:
        return wait, '来源摘要和强 ETag 信号矛盾，保留两项记录并复核'
    if same_bytes is not None:
        return ('复用', '本轮源摘要与已存原件一致') if same_bytes else ('补抓更新', '原始字节已变化，另存快照并核对受影响条款')
    if same_tag is not None:
        return ('复用', '同一原文地址的强 ETag 校验一致') if same_tag else ('补抓更新', '同址强 ETag 已变化，需核对版本及实际条款')
    return wait, '无可靠变更信号，沿用历史副本，不以链接、题名或网页时间确认版本'


def local_slot(home, team, kind, key, run, op, token=None, now=None, proof=None):
    """同一系统用户的跨进程租约。上层核实远端回执后才可结算或重开。"""
    import secrets
    import sqlite3
    import time
    from contextlib import closing

    def is_id(value):
        return isinstance(value, str) and re.fullmatch('[0-9a-fA-F]{64}', value)

    def sha(value):
        return hashlib.sha256(value.encode('utf-8')).hexdigest()

    def result(status, lease=None, expires=None):
        return {'状态':status, '令牌':lease, '到期':expires}

    if not (is_id(team) and is_id(key) and isinstance(run, str) and run.strip()):
        raise ValueError('须指定团队摘要、任务摘要与运行标识')
    if kind not in ('栏目','抓取','上传') or not (
            op in ('claim','confirm','release') or
            (kind == '上传' and op in ('sending','settle','reopen'))):
        raise ValueError('不支持的租约操作')
    if op == 'reopen' and not is_id(proof):
        raise ValueError('重新领取前须核实远端缺失并传入核验证据摘要')

    # Fixed local paths only. SQLite also creates sidecar files next to the database.
    root = Path(home)
    for part in ('', '.workbuddy', 'skill-state', 'low-altitude-policy'):
        root = root / part
        if part:
            root.mkdir(mode=0o700, exist_ok=True)
        info = root.lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info,'st_file_attributes',0) & 0x400:
            raise ValueError('租约目录含链接、重解析点或非目录')
    db = root / 'leases.sqlite3'
    for suffix in ('', '-journal', '-wal', '-shm'):
        try:
            info = Path(str(db) + suffix).lstat()
        except FileNotFoundError:
            continue
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info,'st_file_attributes',0) & 0x400):
            raise ValueError('租约数据库路径异常')

    slot = (team.lower(), kind, key.lower())
    owner = sha(run)
    try:
        with closing(sqlite3.connect(db, timeout=10)) as con, con:
            con.execute('PRAGMA trusted_schema=OFF')
            con.execute('BEGIN IMMEDIATE')
            con.execute('''CREATE TABLE IF NOT EXISTS leases (
                team TEXT, kind TEXT, item TEXT, owner TEXT, ticket TEXT, until INTEGER,
                phase TEXT NOT NULL CHECK(phase IN ('held','sending','done')),
                PRIMARY KEY(team,kind,item)) WITHOUT ROWID''')
            timestamp = int(time.time() if now is None else now)
            deadline = timestamp + 900
            where = ' WHERE team=? AND kind=? AND item=?'
            row = con.execute('SELECT owner,ticket,until,phase FROM leases'+where, slot).fetchone()
            mine = bool(row and row[0] == owner and is_id(token)
                        and secrets.compare_digest(row[1], sha(token)))
            if row and row[3] in ('sending','done'):
                # Never time out an uncertain upload. A crash can leave the remote write in flight.
                if op == 'reopen' and mine:
                    con.execute('DELETE FROM leases'+where, slot)
                    return result('已释放')
                if op == 'settle' and mine:
                    con.execute("UPDATE leases SET phase='done'"+where, slot)
                    return result('已核')
                if op in ('reopen','settle'):
                    return result('失效')
                return result('待核' if row[3] == 'sending' else '已核')
            if not row or row[2] <= timestamp:
                if op != 'claim' or token is not None:
                    return result('失效')
                ticket = secrets.token_hex(32)
                con.execute("INSERT OR REPLACE INTO leases VALUES (?,?,?,?,?,?,'held')",
                            (*slot, owner, sha(ticket), deadline))
                return result('获准', ticket, deadline)
            if not mine:
                return result('占用', expires=row[2]) if op == 'claim' and token is None else result('失效')
            if op in ('claim','confirm'):
                con.execute('UPDATE leases SET until=?'+where, (deadline,*slot))
                return result('获准', token, deadline)
            if op == 'release':
                con.execute('DELETE FROM leases'+where, slot)
                return result('已释放')
            if op == 'sending':
                con.execute("UPDATE leases SET phase='sending', until=NULL"+where, slot)
                return result('获准', token)
            return result('失效')
    except sqlite3.Error as exc:
        raise ValueError('无法确认本机排他状态，请保留任务并停止当前操作') from exc


def _fp(data):
    return hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def _guard_path(p):
    # SQLite removes rollback journals on commit. Inspect one consistent snapshot of this entry.
    try:
        st=p.lstat()
    except FileNotFoundError:
        return p
    if not stat.S_ISREG(st.st_mode) or getattr(st,'st_file_attributes',0)&0x400 or st.st_nlink!=1:
        raise ValueError('本地状态文件含链接或类型异常')
    return p


def _collab_home(*,readonly=False):
    import secrets
    root=Path.home()
    for part in ('','.workbuddy','skill-state','low-altitude-policy'):
        root=root/part
        if part and not readonly:root.mkdir(mode=0o700,exist_ok=True)
        if root.is_symlink() or not root.is_dir() or getattr(root.lstat(),'st_file_attributes',0)&0x400:
            raise ValueError('本地协作状态目录异常')
    ident=_guard_path(root/'node.json')
    if not ident.exists():
        _board_check(not readonly,'本机没有既有节点')
        try:write(ident,{'节点':secrets.token_hex(16)})
        except FileExistsError:pass
    node=read(ident)['节点']
    if not re.fullmatch('[0-9a-f]{32}',node):raise ValueError('本地节点无效')
    return root,node


def _team_readback(folder,rel,config,snap,*,historical=False):
    proof=file_facts(folder,rel)

    if (any(snap.get(k)!=config[k] for k in ('目标','空间标识','根目录标识'))
            or snap.get('目录完整') is not True):
        raise ValueError('团队目录、索引或唯一分工未确认，不能按空库处理')
    stamp=datetime.fromisoformat(snap['读取时间'].replace('Z','+00:00'))
    if not stamp.tzinfo or not -30<=(datetime.now(timezone.utc)-stamp).total_seconds()<=(float('inf') if historical else 180):
        raise ValueError('请重新读取团队资料并保留带时区的本轮时间')
    files={};by_sha={};paths=set();index={};covered=set()
    for f in snap['远端文件']:
        uid,sha,path=f['文件标识'],f['摘要值'],f['远端路径']
        if (not present(uid) or uid in files or f.get('已核') is not True
                or not re.fullmatch('[a-f0-9]{64}',sha) or not count(f['大小']) or not f['大小']
                or not path.startswith(config['目标']+'/') or '\\' in path
                or any(x in ('','.','..') for x in path.split('/')) or path.casefold() in paths):
            raise ValueError('远端原件路径、标识、大小或摘要未核实')
        if any(k in f for k in (*_PACK_FIELDS,'网页派生')):raise ValueError('远端清单只填实物信息，双摘要由回读核算')
        if f.get('节点类型')=='网页':
            raw=_readback_log(folder,f.get('回读路径'))
            if raw['大小']!=f['大小'] or raw['摘要值']!=sha:raise ValueError('网页导出件字节未核实')
        elif path.endswith(_WEB_SUFFIX):
            packed=_readback_archive(folder,path,f.get('回读路径'),f['大小'],sha)
            f={**f,**packed}
            _check_archive_doc(f)
            by_sha.setdefault(f['摘要值'],[]).append(f)
        files[uid]=f
        paths.add(path.casefold())
        if f.get('节点类型')!='网页':by_sha.setdefault(sha,[]).append(f)
    for row in snap['索引']:
        uid=row['文件标识']
        if (uid not in files or files[uid].get('节点类型')=='网页'
                or any(files[uid].get(k)!=row.get(k) for k in ('摘要值','大小','远端路径',*_PACK_FIELDS))):
            raise ValueError('索引与远端实物不一致，请核实缺件或移动')
        if '历史处置' in row.get('网页派生',{}):
            _retired_absence(row['网页派生'],files)
            _board_check(len(by_sha.get(row['摘要值'],()))==1,'已撤下网页对应原件出现多个副本')
        covered.add(uid)
        if row.get('历史') is True:continue
        k=policy_key(row)
        if k in index:raise ValueError('同一政策有多个当前副本，请核对版本')
        index[k]=row
    if not isinstance(snap['远端文件'],list) or not isinstance(snap['索引'],list):
        raise ValueError('索引和远端文件须为数组')
    return files,by_sha,paths,index,sorted(set(files)-covered),proof['摘要值']


def _web_note(root,team,uid):
    return _guard_path(root/('web-'+_fp([team,uid])+'.json'))


def _web_matches(item,web):
    return item.get('节点类型')=='网页' and all(item.get(k)==web.get(k) for k in ('文件标识','远端路径','摘要值','大小'))


def _known_webs(root,team,files,records):
    """Match only pinned derivatives, never use their hashes for original-file reuse."""
    known={}
    for row in records:
        if '网页派生' in row:
            web=row['网页派生']
            if '历史处置' in web or _web_matches(files.get(web['文件标识'],{}),web):
                known[row['摘要值']]=web
    for uid,item in files.items():
        if item.get('节点类型')!='网页':continue
        p=_web_note(root,team,uid)
        if not p.exists():continue
        saved=read(p)
        if (saved['范围号']==team and _web_matches(item,saved['网页派生'])
                and saved.get('格式')=='policy-1.2'):
            key=saved['原摘要']
            if key in known and known[key]!=saved['网页派生']:raise ValueError('派生关联冲突，保留待核')
            known[key]=saved['网页派生']
    return known


def _missing_webs(root,team,known):
    """A retained isolation record is a reason to keep the raw sending ticket locked."""
    missing={}
    for p in root.glob('web-*.json'):
        rec=read(_guard_path(p))
        if rec.get('范围号')!=team:continue
        key,web=rec['原摘要'],rec['网页派生']
        _board_check(rec.get('格式')=='policy-1.2' and p==_web_note(root,team,web['文件标识'])
                     and key not in missing,'隔离记录不唯一或文件标识不符')
        if key in known:
            _board_check(known[key]['文件标识']==web['文件标识'],'同一原件关联多个隔离节点')
        else:missing[key]=web
    return missing


def _retired_absence(web,files):
    role=web['角色映射']
    old=role['原正文路径']
    aliases={x.casefold() for path in (old,_archive_target(old),role['附件路径']) if path
             for x in (path,path.rsplit('.',1)[0])}
    _board_check(web['文件标识'] not in files and not any(
        f['远端路径'].casefold() in aliases or f['摘要值']==web['摘要值'] for f in files.values()),
        '撤下的派生网页标识、路径或导出内容重新出现，暂停操作并核对')


def _retired_check(a,folder,root,team,base,files,rows,by_sha,paths,index,proof,missing):
    """Recheck one already isolated shared page. Never delete, release or recreate any object."""
    check=_board_check
    check(a.action in ('verify-retired','plan','upload','settle') and a.retirement and a.human and a.no_inflight,
          '仅支持负责人明确确认已自行删除的单个隔离网页，须确认原传输已结束')
    owner_log=_readback_log(folder,a.retirement)
    decision=read(folder/owner_log['路径'])
    key,uid=decision['原摘要'],decision['文件标识']
    check(decision.get('负责人确认')=='本人已删除该隔离网页，仅续办国家目录合页归档'
          and all(decision.get(k)==v for k,v in dict(表标识=a.table_id,任务号=a.task,领取记录=a.head,目录摘要=proof).items()),
          '缺负责人单件确认或最新任务头、目录摘要不匹配')
    now=_board_time()
    when=_board_deadline(decision['读取时间'].replace('Z','+00:00'))
    check(-30<=(now-when).total_seconds()<=180,'请随本轮目录与总表重新核实撤下事实')
    board=board_read(folder/file_facts(folder,a.sheet)['路径'])
    state=_board_state(board,a.table_id)
    job=_board_current(state,base['节点'],a.task,a.head)
    check(job['执行端']==state['负责人'],'仅原负责人设备可办理本人任务的单件撤下核对')
    web=missing.get(key)
    check(web and web['文件标识']==uid and web.get('角色映射',{}).get('格式')=='body-to-attachments-2',
          '未查到本机对应的已隔离共享网页，不能从缺件推定删除')
    note=read(_web_note(root,team,uid))
    check(note==dict(格式='policy-1.2',范围号=team,原摘要=key,网页派生=web) and '历史处置' not in web,
          '原隔离记录不符，禁止替换')
    _retired_absence(web,files)
    recovery=_upload_resume(folder,root,team,base,rows,by_sha,paths,missing)
    raw=next((r for r in recovery if r['上传键']==key),None)
    role=web['角色映射']
    check(raw and raw.get('已隔离缺席') and raw.get('原运行号') and raw['上传阶段']=='sending'
          and raw.get('角色映射')==role and raw.get('历史发送路径')==raw['远端路径']==role['原正文路径']
          and not paths.intersection(_web_aliases(raw)),'旧票、原暂存、同版清单或新旧路径不符')
    run=raw['原运行号']
    ticket=read(_guard_path(root/('ticket-'+_fp([team,'上传',key,run])+'.json')))
    _check_upload_round(a,folder,ticket)
    original=_readback_log(folder,decision['原核验'])
    info=read(folder/original['路径'])
    fields=dict(表标识=a.table_id,任务号=a.task,原运行号=run,原路径=raw['远端路径'],原摘要=key,原大小=raw['原大小'],
                文件标识=uid,远端路径=web['远端路径'],摘要值=web['摘要值'],大小=web['大小'],
                原上传回执摘要=web['凭据摘要'],内嵌清单摘要=role['内嵌清单摘要'])
    check(all(info.get(k)==v for k,v in fields.items())
          and all(info.get(k) is True for k in ('上传者已核','原传输已结束','自动转换已核','共享载体已核'))
          and _board_deadline(info['读取时间'].replace('Z','+00:00'))<=when,
          '须保留原转换核验、原时间及同一内嵌清单，不得重写')
    export=_readback_log(folder,decision['历史导出'])
    check(all(export[k]==web[k] for k in ('大小','摘要值')),'原网页独立导出件不匹配')
    stage='续查/待上传/'+raw['远端路径'][len(base['目标'])+1:]
    _gap_receipt(folder,decision['原上传回执'],uid,stage,raw['原大小'],web['凭据摘要'])
    items=team_candidates(folder,rows)[0]
    obj=next(v for v in items if v['摘要值']==key)
    packed,_=_archive_html(folder,obj)
    main=next(v for v in rows['文件版本'] if v['版本号']==obj['版本号'])
    pdf=index.get(policy_key({**main,'附件标识':''}))
    copy=_readback_log(folder,decision['PDF回读'])
    target=role['附件路径']+'.zip'
    check(pdf and pdf['摘要值']==role['正文摘要']==copy['摘要值'] and pdf['大小']==copy['大小']
          and pdf['远端路径'].lower().endswith('.pdf') and pdf['远端路径'].rsplit('/',1)[0]==target.rsplit('/',1)[0]
          and all((pdf.get(k) or '')==(main.get(k) or '') for k in ('发文地区','制发机关','标题','本件文号')),
          '同版 PDF 主件须已登记在国家目录且已独立回读，禁止重传主件')
    dest,old=_archive_paths(base['目标'],packed)
    remote=by_sha.get(key,[])
    check(dest==target and len(remote)<=1 and all(f['远端路径']==dest and
          all(f.get(k)==packed[k] for k in (*_PACK_FIELDS,'大小','摘要值')) for f in remote)
          and set(base['未入索引'])=={f['文件标识'] for f in remote}
          and paths.intersection({dest.casefold(),old.casefold()})==({dest.casefold()} if remote else set()),
          '新旧封装位置、同摘要实物或未入索引件有冲突')
    zipkey=packed['封装摘要']
    transfer=next((r for r in recovery if r['上传键']==zipkey),None)
    check(all(r['上传键'] in (key,zipkey) for r in recovery)
          and (not remote or transfer and transfer['状态'] in ('可核销','已核待登记'))
          and (a.action not in ('upload','settle') or a.key==zipkey)
          and (a.action!='upload' or not transfer and not remote)
          and (a.action!='settle' or remote and transfer['原运行号']==a.run),
          '仅可续办唯一合页，已有传输须按原票核销，结果不明保留现场')
    public=dict(格式='owner-removed-1',任务号=a.task,轮次=job['轮次'],主件标识=pdf['文件标识'],
                隔离摘要=_fp(note),核验摘要=original['摘要值'],确认摘要=owner_log['摘要值'],目录摘要=proof)
    hist={**web,'历史处置':public}
    probe={k:main.get(k) for k in ('发文地区','制发机关','本件文号','标题')}
    probe.update({k:packed[k] for k in (*_PACK_FIELDS,'大小','摘要值','原文链接')})
    probe.update(附件标识=role['附件标识'],网页派生=hist,文件标识=remote[0]['文件标识'] if remote else zipkey,远端路径=target)
    _check_archive_doc(probe)
    check(file_facts(folder,a.snapshot)['摘要值']==proof and board_read(folder/file_facts(folder,a.sheet)['路径'])==board
          and file_facts(folder,a.sheet)['摘要值']==read(folder/file_facts(folder,a.snapshot)['路径'])['总表摘要']
          and _readback_log(folder,a.retirement)==owner_log,'核对期间材料发生变化，须重新回读')
    return key,hist,zipkey


def _check_upload_round(a,folder,ticket):
    # Renewals and wake-ups retain the assignment, returns and reassignments do not.
    heads={r['记录号']:r for r in board_read(folder/file_facts(folder,a.sheet)['路径'])
           if r['类型']=='任务' and r['任务号']==a.task and r['状态']=='执行中'}
    current=heads[a.head]
    previous=heads.get(ticket.get('原领取记录'))
    if '原领取记录' not in ticket and current['轮次']=='1':return
    if not previous or any(previous[k]!=current[k] for k in ('轮次','执行端')):
        raise ValueError('上传票据与本轮任务不符，不得跨轮处置')


def _isolate_web(a,folder,root,team,base,files,rows,by_sha,paths):
    """Close only an identified platform conversion. Never release the raw sending ticket."""
    if (not a.no_inflight or not a.conversion or not re.fullmatch('[0-9a-f]{32}',a.run or '')
        or not re.fullmatch('[0-9a-f]{64}',a.key or '')):
        raise ValueError('须提供原始发送运行号、原摘要、独立转换凭据并核实原传输已结束')
    key=a.key
    pending=_upload_resume(folder,root,team,base,rows,by_sha,paths)
    old=next((r for r in pending if r['摘要值']==key and r['原运行号']==a.run
              and r['上传阶段']=='sending' and r['远端路径'].endswith(('.html','.htm'))),None)
    if not old or by_sha.get(key):raise ValueError('无本人原网页发送凭据或已存在同摘要原件')
    _check_upload_round(a,folder,read(_guard_path(root/('ticket-'+_fp([team,'上传',key,a.run])+'.json'))))
    proof=_readback_log(folder,a.conversion)
    info=read(folder/proof['路径'])
    when=datetime.fromisoformat(info['读取时间'].replace('Z','+00:00'))
    if not when.tzinfo or not -30<=(datetime.now(timezone.utc)-when).total_seconds()<=180:
        raise ValueError('转换回执须本轮重新核实')
    item=files.get(info['文件标识'],{})
    path=old['远端路径']
    aliases=_web_aliases(old)
    if old.get('原正文候选'):
        expected='WEB_PACKAGE_PENDING' if key in base['已隔离网页'] else 'WEB_CONVERSION_CHECK'
        role=old.get('角色映射') or {}
        if role.get('格式')=='body-to-attachments-2':
            if (info.get('共享载体已核') is not True or info.get('内嵌清单摘要')!=role['内嵌清单摘要']):
                raise ValueError('须独立核对同页各附件位置、原名、完整性及本轮清单摘要')
        elif info.get('正文转附件已核') is not True:
            raise ValueError('历史正文与当前附件映射未核清，禁止隔离')
        if (not role or
                _gap_web_advice([old],files,paths,by_sha)[0]['建议代码']!=expected):
            raise ValueError('历史正文与当前附件映射未核清，禁止隔离')
    if (not _web_matches(item,info) or item['摘要值']==key
            or item['远端路径'] not in (path,path.rsplit('.',1)[0])
            or (paths & aliases)!={item['远端路径'].casefold()}
            or any(info.get(k) is not True for k in ('上传者已核','原传输已结束','自动转换已核'))
            or any(info.get(k)!=v for k,v in {'表标识':a.table_id,'任务号':a.task,'原运行号':a.run,
                     '原路径':path,'原摘要':key,'原大小':old['原大小']}.items())):
        raise ValueError('转换对象、原路径、上传者或回执不符')
    transfer=_readback_log(folder,info['原上传回执'])
    if (transfer['摘要值']!=info['原上传回执摘要'] or transfer['大小']>4194304
        or transfer['摘要值'] in (item['摘要值'],proof['摘要值'],key)
        or not re.search(rb'(?<![A-Za-z0-9_-])'+re.escape(item['文件标识'].encode())+rb'(?![A-Za-z0-9_-])',
                         (folder/transfer['路径']).read_bytes())):
        raise ValueError('原始上传回执未对应独立网页节点')
    web={k:item[k] for k in ('文件标识','远端路径','摘要值','大小')}
    web['凭据摘要']=transfer['摘要值']
    if '角色映射' in old:
        stage='续查/待上传/'+path[len(base['目标'])+1:]
        _gap_receipt(folder,info['原上传回执'],item['文件标识'],stage,old['原大小'],transfer['摘要值'])
        if file_facts(folder,stage)['摘要值']!=key:raise ValueError('历史正文暂存件已变化')
        web['角色映射']=old['角色映射']
    record={'格式':'policy-1.2','范围号':team,'原摘要':key,'网页派生':web}
    dst=_web_note(root,team,item['文件标识'])
    if dst.exists():
        if read(dst)!=record:raise ValueError('隔离记录有变化，禁止覆盖')
    elif key in base['已隔离网页']:raise ValueError('同一原件已经关联其他网页，禁止重复隔离')
    if a.action=='verify-web':
        return dict(状态='转换凭据已核对',已隔离=dst.exists(),允许上传=False,已登记原件=False,
                    内嵌附件数=len(web.get('角色映射',{}).get('内嵌附件',[])),凭据摘要=transfer['摘要值'])
    if not dst.exists():write(dst,record)
    return {'状态':'已隔离派生网页，原件仍待封装核验','网页派生':web,'允许上传':False,'已登记原件':False}


def _team_choices(records,index,by_sha):
    choices={}
    # Resolve an embedded member to its shared physical copy for comparison only.
    lookup=dict(index)
    ambiguous=set()
    for doc in index.values():
        role=doc.get('网页派生',{}).get('角色映射',{})
        if role.get('格式')!='body-to-attachments-2':continue
        _check_archive_doc(doc)
        for member in role['内嵌附件'][1:]:
            member_key=member['政策键']
            if member_key in lookup:
                ambiguous.add(member_key)
            else:
                lookup[member_key]={**doc,'附件标识':member['附件标识']}
    for row in records:
        k=policy_key(row)
        if k in choices:
            if row!=choices[k][0]:raise ValueError('同一政策的观测或来源冲突，先合并核对')
            continue
        old=lookup.get(k)
        item={'政策键':k,'标题':row['标题'],'附件标识':row.get('附件标识','')}
        if old:
            action,why=compare_source(row,old)
            item.update(文件标识=old['文件标识'],摘要值=old['摘要值'])
        else:
            action,why='补抓缺失','完整索引未命中'
            for other in index.values():
                if (_policy_attachment(row.get('附件标识'))==_policy_attachment(other.get('附件标识'))
                      and (_policy_url(row['原文链接'])==_policy_url(other['原文链接'])
                           or (_identity_label(row['发文地区'],'地区')==_identity_label(other['发文地区'],'地区')
                               and _identity_label(row['标题'],'标题')==_identity_label(other['标题'],'标题')))):
                    action,why='待核身份','同源地址或同区同名，请核对文号和制发机关'
                    break
        if (action in ('补抓缺失','补抓更新') and row.get('本轮实测') is True
                and str(row.get('源摘要','')).lower() in by_sha):
            same=by_sha[row['源摘要'].lower()][0]
            action,why='复用','团队内已有同摘要字节，仅复核并关联索引'
            item.update(文件标识=same['文件标识'],摘要值=same['摘要值'])
        if k in ambiguous:action,why='待核身份','合页成员与另一独立索引重叠，核实范围和时点'
        item.update(处置=action,原因=why)
        choices[k]=(row,item)
    return choices


def _upload_note(folder,base,team,key,run):
    # Keep the locator separate from the private ticket and replaceable plan.
    dst=_guard_path(managed(folder)/('上传断点-'+key+'.json'))
    note={k:base[k] for k in ('格式','范围号','节点','任务号','目标')}
    note.update(团队摘要=team,摘要值=key,运行号=run)
    return dst,note


def _upload_variants(folder,rows):
    for obj in team_candidates(folder,rows)[0]:
        yield obj['摘要值'],obj
        if obj['文件名'].endswith(('.htm','.html')) and obj['大小']<=_WEB_LIMIT:
            packed,_=_archive_html(folder,obj)
            yield packed['封装摘要'],packed


def _upload_resume(folder,root,team,base,rows,by_sha,paths,missing=None):
    """Discover outstanding receipts without mutating leases or authorizing retries."""
    import sqlite3
    from contextlib import closing
    db=root/'leases.sqlite3'
    for ext in ('','-journal','-wal','-shm'):_guard_path(Path(str(db)+ext))
    if not db.exists():return []
    try:
        with closing(sqlite3.connect(db,timeout=10)) as con:
            con.execute('PRAGMA trusted_schema=OFF')
            con.execute('PRAGMA query_only=ON')
            query="SELECT item,owner,ticket,phase FROM leases WHERE team=? AND kind='上传' AND phase IN ('sending','done')"
            leases={key:(owner,ticket,phase) for key,owner,ticket,phase in con.execute(query,(team,))}
    except sqlite3.Error as exc:
        raise ValueError('上传租约无法读取，保留断点并暂停核对') from exc
    if not leases:return []
    prior=_guard_path(managed(folder)/'团队查重.json')
    old=read(prior) if prior.exists() else {}
    out=[]
    for key,obj in _upload_variants(folder,rows):
        if key not in leases or not any(v.get('版本号')==obj['版本号'] and v.get('发文地区')==base['本机归档地区']
                                        for v in rows['文件版本']):continue
        owner,secret,phase=leases[key]
        current,previous=_archive_paths(base['目标'],obj)
        remote=by_sha.get(key,[])
        isolated=key in base['已隔离网页']
        if isolated and any(f.get('封装摘要') and f['文件标识'] not in base['未入索引'] for f in remote):
            web=base['已隔离网页'][key]
            if '角色映射' not in web or any(f['远端路径']==web['角色映射']['附件路径']+'.zip' and
                    f['文件标识'] not in base['未入索引'] for f in remote):continue
        occupied={p for p in (current,previous) if p.casefold() in paths}
        if phase=='done' and len(occupied)==1 and any(
            f['文件标识'] not in base['未入索引'] and f['远端路径'] in occupied for f in remote):continue
        # 1.4.1 only kept the last run in 团队查重.json. Migrate before replacing it.
        dst,note=_upload_note(folder,base,team,key,None)
        legacy=not dst.exists()
        source=old if legacy else read(dst)
        run=source.get('运行号')
        note['运行号']=run
        valid=all(source.get(k)==note[k] for k in ('格式','范围号','节点','任务号','目标')) if legacy else source==note
        info={}
        if valid and isinstance(run,str) and re.fullmatch('[0-9a-f]{32}',run) and hashlib.sha256(run.encode()).hexdigest()==owner:
            ticket=_guard_path(root/('ticket-'+_fp([team,'上传',key,run])+'.json'))
            info=read(ticket) if ticket.exists() else {}
            valid=(info.get('范围号')==base['范围号'] and info.get('任务号')==base['任务号']
                   and hashlib.sha256(info.get('凭证','').encode()).hexdigest()==secret)
        else:valid=False
        # Route changes are for reconciling a conversion only, never for raw settlement or retries.
        absent=(missing or {}).get(key)
        retired=isolated and '历史处置' in base['已隔离网页'][key]
        role=_web_reclassify(folder,base,rows,obj,info,paths,absent or retired) if valid and phase=='sending' else {}
        if absent:role['已隔离缺席']=True
        if retired:role['已核撤下']=True
        path=role.get('历史发送路径',info.get('上传原路径',previous))
        if path not in (current,previous) and '历史发送路径' not in role:
            valid=False
            path=previous
        matched=next((f for f in remote if f['大小']==obj['大小'] and f['远端路径']==path
                      and all(f.get(k)==obj.get(k) for k in _PACK_FIELDS)),None)
        indexed=bool(matched and matched['文件标识'] not in base['未入索引'])
        if valid and legacy:save_state(dst,note)
        if not valid:status='凭证待核'
        elif occupied-{path}:status='路径或内容冲突'
        elif isolated:status='网页已隔离待封装登记'
        elif matched:status='可核销' if phase=='sending' else '已核待登记'
        elif remote or path.casefold() in paths:status='路径或内容冲突'
        else:status='传输结果待核'
        out.append({'摘要值':key,'上传键':key,'原摘要':obj['摘要值'],'原大小':obj['大小'],'上传阶段':phase,
                    '原运行号':run if valid else None,'远端路径':path,'状态':status,
                    '旧归档路径':previous,'新归档路径':current,
                    '已入索引':indexed,'允许上传':False,**role})
    return out


def collab_run(a,plan,rows):
    """Offline gate only. WorkBuddy is responsible for current remote observations and writes."""
    import secrets
    folder=a.folder.resolve()
    work=a.workspace.resolve()
    scope=plan['范围号']
    if (not folder.is_relative_to(work) or work==Path(work.anchor)
            or scope!=rows['范围号'] or scope!=digest({k:v for k,v in plan.items() if k!='范围号'})):
        raise ValueError('工作空间或批次不符')
    config=read(_guard_path(work/'政策归档目标.json'))
    if (config.get('工作空间')!=str(work) or not re.fullmatch(r'资料库/团队资料/[^/\\]+/[^/\\]+',config['目标'])
            or any(x in ('.','..') for x in config['目标'].split('/'))
            or not all(present(config.get(k)) for k in ('空间标识','根目录标识'))):
        raise ValueError('仅能本地处理，请核对工作空间和稳定团队标识')
    team=_fp([config['空间标识'],config['根目录标识']])
    root,node=_collab_home()
    base={'范围号':scope,'格式':'policy-1.2','节点':node,'目标':config['目标']}
    if a.action=='init':
        return {**base,'说明':'仅显示本机节点，未指定归档端，未读写远端'}
    if not a.snapshot:raise ValueError('须先在团队资料回查分工、索引和原件目录')
    region,snap=_board_route(a,folder,config,node)
    files,by_sha,paths,index,unknown,proof=_team_readback(folder,a.snapshot,config,snap)
    known=_known_webs(root,team,files,snap['索引'])
    missing=_missing_webs(root,team,known)
    unknown=sorted(set(unknown)-{r['文件标识'] for r in known.values()})
    base.update(本机归档地区=region,任务号=a.task,领取记录=a.head,未入索引=unknown,已隔离网页=known)
    if getattr(a,'retirement',None) or a.action=='verify-retired':
        k,hist,zipkey=_retired_check(a,folder,root,team,base,files,rows,by_sha,paths,index,proof,missing)
        if a.action=='verify-retired':
            return dict(状态='已核对负责人撤下记录',内嵌附件数=len(hist['角色映射']['内嵌附件']),封装上传键=zipkey,
                        允许上传=False,旧票已释放=False,总表已更改=False,已移动=False)
        known[k]=hist
        del missing[k]
    if a.action in ('isolate','verify-web'):
        return _isolate_web(a,folder,root,team,base,files,rows,by_sha,paths)
    if missing and a.action=='upload' and any(
            r.get('已隔离缺席') for r in _upload_resume(folder,root,team,base,rows,by_sha,paths,missing)):
        raise ValueError('已隔离网页未见或变化，须先核清，禁止新增上传')
    if unknown and a.action not in ('settle','plan','release','done'):
        raise ValueError('存在未入索引原件，先对账，禁止重复采集或上传')
    areas={}
    for task in plan['地区与检索组']:
        area=task['地区']
        k=_fp(['栏目',area])
        areas.setdefault(k,{'地区':area,'栏目区键':k,'本机负责':area==region,'任务号':[]})['任务号'].append(task['任务号'])
    if not any(x['本机负责'] for x in areas.values()):raise ValueError('本批次未包含所领地区')
    records=[]
    if a.candidates:
        received=read(folder/file_facts(folder,a.candidates)['路径'])
        if received['范围号']!=scope or not isinstance(received['候选'],list):raise ValueError('候选与批次不符')
        records=received['候选']
    choices=_team_choices(records,index,by_sha)
    allowed={k:r for k,(r,item) in choices.items() if item['处置'] in ('补抓缺失','补抓更新')}
    def pending(k):
        return _guard_path(root/('pending-'+team+'-'+k+'.json'))
    def unresolved(k):
        return pending(k).exists() and read(pending(k))['摘要值'] not in by_sha
    def remember(k,data):
        save_state(pending(k),{'格式':'policy-1.2','范围号':team,'摘要值':data['摘要值'],
                               '原件':str(folder/data['路径'])})
    if a.action=='plan':
        requests=[]
        for k,(r,item) in choices.items():
            if unknown:item['处置']='先对账'
            elif k in allowed:
                if r['发文地区']==region and unresolved(k):item['处置']='本机已取待归档'
                elif r['发文地区']!=region:
                    item['处置']='转对应地区'
                    requests.append({'政策键':k,**{v:r[v] for v in ('发文地区','制发机关','标题','本件文号','原文链接','附件标识') if v in r}})
        detail={**base,'迁移头':snap['迁移头'],'运行号':secrets.token_hex(16),'栏目分工':list(areas.values()),'读取时间':snap['读取时间'],
                '上传恢复':_upload_resume(folder,root,team,base,rows,by_sha,paths,missing),
                '团队当前索引数':len(index),'判断':[x[1] for x in choices.values()],'申请':requests,
                '说明':'依据输入快照判断，未联网。计划不是操作许可。待核项不得自动重抓。'}
        detail['实物回读数']=len(files)
        detail['其他未决数']=len(set(_unresolved_uploads(folder,root,team,snap['索引'],known,by_sha,diagnose=True))-{r['上传键'] for r in detail['上传恢复']})
        detail['网页转换核对']=_gap_web_advice(detail['上传恢复'],files,paths,by_sha)
        save_state(managed(folder)/'团队查重.json',detail)
        return detail
    key=a.key
    run=a.run
    if not key or not re.fullmatch('[0-9a-f]{64}',key) or not run or not re.fullmatch('[0-9a-f]{32}',run):
        raise ValueError('需要计划产生的运行号以及栏目区键、政策键或文件摘要')
    upload=a.action in ('upload','settle','reopen')
    kind='上传' if upload else a.kind
    if kind=='抓取' and (key not in choices or choices[key][0]['发文地区']!=region):
        raise ValueError('外区原件只可复用或转对应任务')
    if kind=='栏目' and not areas.get(key,{}).get('本机负责'):raise ValueError('只可处理本人负责的栏目')
    if kind=='抓取' and a.action in ('take','confirm'):
        if key not in allowed:raise ValueError('未确认缺失或更新，禁止抓取')
        if unresolved(key):raise ValueError('本机已有待归档原件，先使用原件对账')
    def slot(op,token=None,proof=None):
        return local_slot(root.parents[2],team,kind,key,run,op,token,proof=proof)
    ticket=_guard_path(root/('ticket-'+_fp([team,kind,key,run])+'.json'))
    def grant():
        saved=slot('claim')
        if saved['状态']=='获准':
            info={'格式':'policy-1.2','范围号':scope,'任务号':a.task,'凭证':saved['令牌']}
            if upload:info.update(原领取记录=a.head,上传原路径=path)
            save_state(ticket,info)
        return saved
    def local_token(info=None):
        if info is None:info=read(ticket)
        if info['范围号']!=scope or info.get('任务号')!=a.task:raise ValueError('分工或批次已变更，暂停核对')
        if upload:_check_upload_round(a,folder,info)
        return info['凭证']
    extra={}
    if upload:
        obj=next((x for k,x in _upload_variants(folder,rows) if k==key),None)
        if not obj:raise ValueError('仅处理当前已审、合格的公开原件')
        parent=next((v for v in rows['文件版本'] if v.get('版本号')==obj['版本号'] and v.get('发文地区')==region),None)
        if not parent:raise ValueError('不得归档外区原件')
        identity={k:parent.get(k) for k in ('发文地区','制发机关','本件文号','标题')}
        identity['原文链接']=obj['原文链接']
        if obj['附件号']:
            annex=next(v for v in rows['附件'] if v.get('附件号')==obj['附件号'])
            identity.update(附件标识=annex.get('附件标识'),附件号=obj['附件号'])
        suffix=obj['相对目录']+'/'+obj['文件名']
        path,previous=_archive_paths(config['目标'],obj)
        occupied={p for p in (path,previous) if p.casefold() in paths}
        source=obj['摘要值']
        remote=by_sha.get(source,[])
        packed='封装摘要' in obj
        if source in missing:
            raise ValueError('本机已隔离的网页缺席或变化，保留原票，禁止重开或绕过处置核对')
        role=known.get(source,{}).get('角色映射')
        if role and packed:
            _board_check(role.get('附件路径')==path[:-4] and role.get('政策键')==policy_key(identity)
                         and role.get('附件标识')==identity.get('附件标识') and role.get('原摘要')==source
                         and str(parent.get('摘要值')).lower()==role.get('正文摘要'),
                         '隔离后主件或附件身份已变，须按原记录复核')
            raw_obj={**obj,'文件名':obj['文件名'][:-4]}
            group=_web_group(folder,rows,parent,raw_obj)
            members=[]
            if role.get('格式')=='body-to-attachments-2':
                _board_check(group and group[0]==role.get('内嵌附件') and _web_manifest_digest(role)==role.get('内嵌清单摘要'),
                             '隔离后合页清单、位置或摘要变化，禁止继续')
                members=_web_member_paths(path,previous,group[1])
                main={**parent,'附件标识':'','附件号':''}
                known_pdf=index.get(policy_key(main))
                _board_check(known_pdf and known_pdf['摘要值']==role['正文摘要'] and
                             known_pdf['远端路径'].lower().endswith('.pdf') and
                             all((known_pdf.get(f) or '')==(main.get(f) or '') for f in ('发文地区','制发机关','标题','本件文号')),
                             '须先核对同版 PDF 主件并完成索引登记')
            elif group:
                raise ValueError('隔离后单件改为共享载体，须复核原始映射')
            if a.action=='upload' or members:
                relatives={v.casefold() for raw in (*members,path[:-4],previous[:-4],role['原正文路径'],
                             _archive_target(role['原正文路径']) or role['原正文路径']) for v in (raw,raw.rsplit('.',1)[0])}
                expected=set() if '历史处置' in known[source] else {known[source]['远端路径'].casefold()}
                _board_check(paths & relatives==expected,'隔离后的网页或附件路径冲突')
        if a.action in ('settle','reopen'):
            info=read(ticket)
            token=local_token(info)
            original=info.get('上传原路径',previous)
            if not packed and (source in known or _web_reclassify(folder,base,rows,obj,info,paths)):
                raise ValueError('历史派生网页不得按普通原件核销或重开')
            if original not in (path,previous) or occupied-{original}:
                raise ValueError('原上传路径不符或新旧目录冲突，保留原票据')
            path=original
        if a.action in ('upload','reopen') and not packed and path.endswith(('.html','.htm')):
            manifest=_guard_path(managed(folder)/'团队归档.json')
            if source in known or getattr(a,'auto_run',None) or (manifest.exists() and read(manifest).get('HTML封装')):
                raise ValueError('禁止重发裸网页，请使用已核封装上传键')
        if a.action=='settle':
            verified=[f for f in remote if f['大小']==obj['大小'] and f['远端路径']==path
                      and all(f.get(k)==obj.get(k) for k in _PACK_FIELDS)]
            if len(verified)!=1:raise ValueError('远端路径、字节和摘要未核实，保留待核，不要重发')
            result=slot('settle',token)
            if result['状态']=='已核':
                extra={'回执':{k:v for k,v in verified[0].items() if k in ('文件标识','远端路径','大小','摘要值','已核',*_PACK_FIELDS)}}
        elif a.action=='reopen':
            if remote or occupied or not a.no_inflight:
                raise ValueError('须核实远端确实缺失且原传输已结束，禁止盲目重传')
            result=slot('reopen',token,proof)
            if result['状态']=='已释放':_unresolved_released(folder,root,team,key,run,proof)
            extra={'复查凭据':proof}
        elif len(occupied)>1:
            raise ValueError('新旧目录均有实物，先核清冲突')
        elif remote:
            return {'状态':'复用','文件标识':[f['文件标识'] for f in remote],'允许上传':False}
        else:
            if occupied:raise ValueError('新旧目录存在同名异件，禁止覆盖或新传')
            _unresolved_guard(folder,root,team,snap['索引'],known,by_sha,key,source,
                              independent=not packed and not obj.get('附件号') and path.casefold().endswith('.pdf'))
            if packed and source not in known:
                raw_pending=_upload_resume(folder,root,team,base,rows,by_sha,paths)
                if any(x['上传键']==source for x in raw_pending):
                    raise ValueError('原网页传输未核清，禁止另起封装上传')
            pk=policy_key(identity)
            candidate=allowed.get(pk)
            if (not candidate or _policy_url(candidate['原文链接'])!=_policy_url(obj['原文链接'])
                    or (candidate.get('源摘要') and candidate['源摘要'].lower()!=source)):
                raise ValueError('缺本轮对应候选或来源已变化，请重新比较后再归档')
            stage='续查/待上传/'+suffix
            if file_facts(folder,stage)['摘要值']!=key:raise ValueError('待上传文件已改变')
            result=grant()
            if result['状态']=='获准':
                if not unresolved(pk):remember(pk,obj)
                save_state(*_upload_note(folder,base,team,key,run))
                # Invalidate the pre-upload reconciliation before any external side effect.
                prior=_guard_path(managed(folder)/'团队查重.json')
                if prior.exists():
                    previous=read(prior)
                    save_state(prior,{**previous,'上传恢复':None})
                result=slot('sending',result['令牌'])
                if result['状态']=='获准':
                    extra={'暂存路径':stage,'远端路径':path}
        if '暂存路径' in extra or '回执' in extra:
            identity.pop('附件号',None)
            if packed:
                identity.update({k:obj[k] for k in _PACK_FIELDS})
                if source in known:identity['网页派生']=known[source]
            extra['索引草稿']={**identity,'摘要值':source}
    elif a.action=='take':
        result=grant()
    elif a.action=='done':
        if kind!='抓取' or not a.file:raise ValueError('本操作只登记已取得原件')
        data=file_facts(folder,a.file)
        if not data['路径'].startswith('evidence/'):raise ValueError('原件须在 evidence 下')
        token=local_token()
        result=slot('confirm',token)
        if result['状态']=='获准':
            remember(key,data)
            result=slot('release',token)
    else:
        result=slot(a.action,local_token())
    result.pop('令牌',None)
    return {**result,**extra,'允许上传':a.action=='upload' and result['状态']=='获准'}


def check_links(data):
    """识别有文本依据的串区和泛指引用疑点，不自动改挂、取消或确认关系。"""
    import unicodedata

    def area(row):
        raw = row.get('发文地区')
        path = _region_path(raw if present(raw) else row.get('地区'))
        # 旧表有“某市某县”连写。按同一上级建别名，避免上级项目在下辖地区实施时报错。
        if '/' not in path:
            path = re.sub(r'^(.+?市)(.{1,}[区县市旗])$', r'\1/\2', path)
        return path

    def normalized(value):
        if not present(value):
            return ''
        return re.sub(r'[\s〔〕【】\[\]()《》]', '', unicodedata.normalize('NFKC', value))

    issues = []
    docs = {r['版本号']: r for r in data.get('文件版本', []) if present(r.get('版本号'))}
    regions = {k: {'地区': area(v)} for k, v in docs.items()}
    peers = matching_index(regions)
    owners = {}
    for clause in data.get('条款', []):
        if present(clause.get('条款号')) and clause.get('版本号') in regions:
            owners.setdefault(clause['条款号'], set()).add(regions[clause['版本号']]['地区'])
    for row in data.get('资金批次', []):
        key = row.get('记录号')
        areas = owners.get(row.get('条款号'), set())
        if not present(key) or len(areas) != 1:
            continue
        source = next(iter(areas))
        parent, _, own = source.rpartition('/')
        if not own.endswith(('市', '区', '县', '旗')) or own.endswith('自治区'):
            continue
        if any(present(row.get(k)) and not re.search(r'待补|待核|未提供|不详|未知', row[k])
               for k in ('跨区依据', '适用依据')):
            continue
        text = ' '.join(row[k] for k in ('适用地区', '地区', '批次', '对象') if present(row.get(k)))
        hits = {region for name, region in peers.get(parent, {}).items()
                if name in text and region.endswith(('市', '区', '县', '旗'))
                and (parent or (own.endswith('市') == region.endswith('市')))}
        if hits and source not in hits:
            names = '、'.join(sorted(x.rsplit('/', 1)[-1] for x in hits))
            issues.append(('资金批次', key, f'资金地区疑似错配，{row["条款号"]}属{own}，批次或对象提及{names}，请核对条款或补跨区依据'))

    for row in data.get('引用关系', []):
        if (row.get('结论') != '已核' or not present(row.get('关系号')) or
                row.get('关联类型') not in ('引用','制定依据','实施依据','落实','申报依据','明示引用','执行依据')):
            continue
        upstream = docs.get(row.get('起点版本'))
        evidence = normalized(row.get('证据'))
        if not upstream or not re.search('部署|会议精神|上级要求|相关要求|有关精神|同上', evidence):
            continue
        refs = [normalized(upstream.get(k)) for k in ('本件文号', '标题')]
        if not any(ref and ref in evidence for ref in refs):
            issues.append(('引用关系', row['关系号'], '引用表述笼统，请补上游题名或文号及两端证据定位'))
    return issues


def legacy_links(folder: Path):
    """只读旧表。清单条款只匹配明确标注的编号，不根据序号、行序推算版本。"""
    folder = Path(folder)

    def records(name):
        if not (folder / name).is_file():
            return []
        file_facts(folder, name)
        with (folder / name).open(encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            if len(set(reader.fieldnames or [])) != len(reader.fieldnames or []):
                raise ValueError('旧版 CSV 列名重复')
            rows = list(reader)
            if any(None in r or None in r.values() for r in rows):
                raise ValueError('旧版 CSV 列数异常')
            return rows

    docs = records('政策有效性清单.csv')
    clauses = []
    catalogs = [rows for p in sorted(folder.glob('*_v2.csv'))
                if (rows := records(p.name)) and {'政策名称', '要点与关联'} <= rows[0].keys()]
    if len(catalogs) > 1:
        raise ValueError('多份政策清单，请按批次分别复核')
    for i, policy in enumerate(catalogs[0] if catalogs else []):
        refs = re.findall(r'CL-[A-Za-z0-9_-]+', policy.get('要点与关联', ''))
        if refs:
            # 临时键只服务条款→地区反查，引用关系始终使用有效性清单的原始版本号。
            key = f'清单行/{i + 2}'
            docs.append({'版本号': key, '地区': policy.get('地区')})
            clauses.extend({'条款号': ref, '版本号': key} for ref in refs)
    return check_links({'文件版本': docs, '条款': clauses, '资金批次': records('资金批次.csv'),
                        '引用关系': records('政策关联关系.csv')})


def legacy_review(folder: Path) -> dict:
    """Read one legacy export in place. Never merge it into a live batch."""
    folder = Path(folder)
    issues = {}
    def note(reason, key):
        issues.setdefault(reason, set()).add(key)

    def records(name):
        if not (folder/name).exists():
            return []
        file_facts(folder, name)
        with (folder/name).open(encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            if len(set(reader.fieldnames or [])) != len(reader.fieldnames or []):
                raise ValueError('旧版 CSV 列名重复')
            rows = list(reader)
            if any(None in r or None in r.values() for r in rows):
                raise ValueError('旧版 CSV 列数异常')
            return rows

    originals = records('原件清单.csv')
    attachments = records('附件资料库清单.csv')
    validity = records('政策有效性清单.csv')
    catalogs = [rows for p in sorted(folder.glob('*_v2.csv'))
                if (rows := records(p.name)) and {'政策名称','核验级别'} <= rows[0].keys()]
    if len(catalogs)>1:
        raise ValueError('多份政策清单，请按批次分别复核')
    policies = catalogs[0] if catalogs else []
    if not any((originals,attachments,validity,policies)):
        raise ValueError('未找到可识别的旧版清单')
    def day(text):
        try:
            return iso(text)
        except ValueError:
            return None
    # 从报告明确标注的基准日取值，文件名、更新时间和本机日期均不代替基准日。
    dates = set()
    for p in folder.glob('*_v2.md'):
        _evidence_snapshot(folder,p.name,hash_bytes=False)
        with p.open(encoding='utf-8-sig') as f:
            dates.update(d for v in re.findall(r'基准日[\s：:]*(\d{4}-\d{2}-\d{2})', f.read(1024))
                         if (d:=day(v)))
    asof = next(iter(dates)) if len(dates)==1 else None
    if len(dates)>1:note('基准日冲突，未比较期间','报告')
    def rel(r):
        return (r.get('本地文件') or r.get('路径') or r.get('证据') or '').replace('\\','/')
    def checksum(r):
        return (r.get('SHA256') or r.get('摘要值') or '').strip().lower()
    paths, known, cache = {}, {}, {}
    for r in originals:
        paths.setdefault(rel(r),set()).add(r.get('版本号',''))
        known.setdefault(r.get('版本号',''),set()).add(r.get('标题',''))
    storage = Counter()
    hashes, verified = set(), set()
    def inspect(rows, annex=False):
        declared, passed, versions = set(), set(), set()
        stats = Counter()
        for i,r in enumerate(rows,1):
            path, sha, vid = rel(r), checksum(r), r.get('版本号','')
            key = (r.get('附件号') if annex else vid) or ('行'+str(i))
            if vid:versions.add(vid)
            if annex:
                hint = r.get('定位','')+' '+r.get('角色','')
                kind = ('独立件' if re.search('独立附件|独立下载|单独文件',hint) and not re.search('无独立|非独立|无单独',hint)
                        else '网页内嵌' if re.search('网页|HTML',hint,re.I) and '内嵌' in hint
                        else '页内定位' if re.search(r'第?\s*\d+\s*页',hint) and vid in paths.get(path,())
                        else '其他内嵌' if '内嵌' in hint else '形态待核')
                storage[kind]+=1
                if not present(r.get('定位')):note('附件缺定位',key)
                if originals and vid not in known:note('附件未匹配原件版本',key)
                if path in paths and vid not in paths[path]:note('附件跨版本复用待查',key)
            valid = bool(re.fullmatch(r'[a-f0-9]{64}',sha))
            if valid:declared.add(sha)
            else:note('摘要缺失或格式异常',key)
            if path not in cache:
                try:
                    if not path.startswith('evidence/'):
                        raise ValueError('需复核证据目录')
                    facts,head,tail = _evidence_snapshot(folder,path)
                    cache[path] = (facts, _content_warning(facts,head,tail))
                except ValueError as exc:
                    cache[path] = (None, '本地缺件行数' if isinstance(exc.__cause__,FileNotFoundError) else '未核行数')
            facts,warning = cache[path]
            if not facts:
                stats[warning]+=1
                if warning=='未核行数':note('路径、文件类型或读取权限待核',key)
            elif (valid and facts['摘要值']!=sha) or (r.get('字节') and str(facts['大小'])!=r['字节'].strip()):
                stats['错配行数']+=1
                note('字节数或摘要错配',key)
            elif not valid or warning:
                stats['未核行数']+=1
                if warning:note('证据内容或格式异常',key)
            else:
                passed.add(sha)
                stats['本地核符行数']+=1
        hashes.update(declared)
        verified.update(passed)
        return {'登记行数':len(rows),'版本数':len(versions),'登记独立摘要数':len(declared),
                '本地核符独立摘要数':len(passed),
                **{k:stats[k] for k in ['本地核符行数','本地缺件行数','错配行数','未核行数']}}

    main, extra = inspect(originals), inspect(attachments,True)
    main['含PDF的登记版本数'] = len({r.get('版本号') for r in originals
                                if r.get('版本号') and rel(r).lower().endswith('.pdf')})
    extra['登记形态'] = dict(storage)
    bypath = {}
    for r in originals+attachments:
        if rel(r) and checksum(r):bypath.setdefault(rel(r),set()).add(checksum(r))
    if any(len(h)>1 for h in bypath.values()):
        note('同路径登记不同摘要',str(sum(len(h)>1 for h in bypath.values()))+'处')
    refs = {}
    for r in validity:
        key = r.get('版本号','') or '缺号'
        if key in refs:note('效力清单重复版本号',key)
        refs[key] = r
        status = r.get('状态','')
        basis = r.get('效力依据','')+' '+r.get('风险与变动','')
        start,end = day(r.get('施行')),day(r.get('届满'))
        if start and end and start>end:note('施行晚于届满',key)
        if status in ('现行','有效','现行有效','部分修改'):
            if asof and start and start>asof:note('施行晚于基准日',key)
            if asof and end and end<asof:note('登记届满日已过，区分文件效力与奖补执行期',key)
            if re.search('征求意见稿|拟废止',basis):note('征求稿或拟废止需追正式文件',key)
            if re.search('未检得废止|未见废止|未发现废止',basis):note('未检得废止不能单独证明现行',key)
            if re.search('未载.{0,12}全文|未见全文|未取得全文',basis):note('全文依据不足',key)
            if '政府工作报告' in r.get('标题',''):note('工作报告与规范性文件应分列',key)
    counts = Counter(r.get('版本号') for r in attachments)
    for p in policies:
        key = p.get('序号') or '缺号'
        if not p.get('核验级别','').startswith('A'):
            if p.get('效力状态') in ('现行','现行有效','有效'):note('线索级记录存在确定效力表述',key)
            continue
        matches = paths.get(rel(p),set())
        if not rel(p) or len(matches)!=1:
            note('原件级记录与路径未唯一对应',key)
            continue
        vid = next(iter(matches))
        if p['政策名称'] not in known[vid]:note('同路径题名不一致需核',key)
        n = re.search(r'附件\s*(\d+)\s*件',p.get('要点与关联',''))
        if n and int(n[1])!=counts[vid]:note('清单附件数与登记不一致',key)
        if vid in refs:
            states = {p.get('效力状态'),refs[vid].get('状态')}
            if states & {'现行有效','现行','有效'} and states & {'已废止','待施行','已失效'}:
                note('两表效力状态矛盾',key)
            for a,b in [('施行日期','施行'),('有效期至','届满')]:
                x,y=day(p.get(a)),day(refs[vid].get(b))
                if x and y and x!=y:note('两表日期不一致',key)
    return {'基准日':str(asof) if asof else None,'政策行数':len(policies),
            '政策分级':dict(Counter(r['核验级别'] for r in policies)),
            '原件':main,'附件':extra,
            '合并':{'登记独立摘要数':len(hashes),'本地核符独立摘要数':len(verified)},
            '效力状态':dict(Counter(r.get('状态','') for r in validity)),
            '疑点':{k:sorted(v) for k,v in issues.items()},
            '说明':'只读对账。缺件只指本次所给目录。核符仅指字节及基础格式，登记摘要、附件定位与效力均不代表已完成实质核验。'}


def pool_channels(folder, plan, rows):
    """只规划可共用的列表遍历，逐任务保留独立的候选处置和证据入口。"""
    from urllib.parse import unquote_plus
    scope = plan.get('范围号')
    if (not scope or rows.get('范围号') != scope or
            digest({k:v for k,v in plan.items() if k != '范围号'}) != scope):
        raise ValueError('计划或结果范围不一致，停止合并')
    tasks = {t['任务号']:t for t in plan['地区与检索组']}
    if not tasks or len(tasks) != len(plan['地区与检索组']):
        raise ValueError('计划任务为空或重复')
    check_baseline(folder, plan)
    columns = load_channels(folder, scope, tasks)
    logs = {}
    for row in rows['检索日志']:
        key = row['任务号']
        if key not in tasks or key in logs:
            raise ValueError('日志任务号重复或错批，请先复核')
        logs[key] = row.get('状态')
    def target(t):
        return {**{k:t.get(k) for k in ('任务号','地区','检索组','种子词')},
                '原状态':logs.get(t['任务号'])}
    registered, pools = set(), {}
    for sid, sub in sorted(columns.items()):
        tid = sub['任务号']
        registered.add(tid)
        t = tasks[tid]
        source = {'地区':t['地区'], **{k:sub.get(k) for k in
                  ('机关','网址','栏目','文种','起始','截止','筛选条件')}}
        url, filters = source['网址'], source['筛选条件']
        if not validurl(url) or re.search(
                r'(?i)(?:[?&#;]|^)(?:access[_-]?token|token|auth|cookie|session|password|'
                r'ticket|signature|api[_-]?key)=', unquote_plus(url)):
            raise ValueError(sid+' 须使用无凭据的公开栏目网址')
        if not all(present(source[k]) for k in ('地区','机关','栏目','文种')):
            raise ValueError(sid+' 缺栏目范围字段')
        start, stop = iso(source['起始']), iso(source['截止'])
        if not start or not stop or start > stop:
            raise ValueError(sid+' 栏目时间片无效')
        # Keep every query parameter, its order, and fragment. A keyword search is not a list.
        search = (any(sub.get(k) for k in ('实际检索词','检索词','关键词','查询词')) or
                  re.search(r'(?i)[?&#;](?:q|kw|keyword[s]?|search(?:word|key)?|query|word|检索词|关键词)=',
                            unquote_plus(url)) or
                  re.search('检索词|关键词|关键字|查询词|全文检索', str(filters)))
        share = (sub.get('分页方式') == '完整列表' and (filters == '无' or present(filters))
                 and not search and sub.get('地区',t['地区']) == t['地区']
                 and sub.get('检索组',t['检索组']) == t['检索组']
                 and sub.get('来源地区',t['地区']) == t['地区'])
        identity = ['list-v1', source] if share else ['single-v1', scope, tid, sid, sub]
        pool_key = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False,
                                               separators=(',',':')).encode()).hexdigest()
        unit = pools.setdefault(pool_key, {'栏目键':pool_key, '可共享':share, **source, '回填':[]})
        unit['回填'].append({**target(t), '子任务号':sid, '证据':sub.get('证据'),
                              '分页方式':sub.get('分页方式'), '实际检索词':sub.get('实际检索词')})
    missing = [target(t) for key,t in tasks.items() if key not in registered]
    return {'范围号':scope, '计划组合':len(tasks), '已登记子任务':len(columns),
            '待登记任务':missing, '分页批数':len(pools), '可少翻批数':len(columns)-len(pools),
            '分页批次':list(pools.values()),
            '说明':'仅为遍历调度，未查证实际网页。待登记任务单独补建，所有回填项仍需逐组核对。'}



def auto_member(table,uid_hash):
    return '成员'+_fp([table,uid_hash])[:16]


def _auto_observation(path):
    _board_check(path,'缺少本轮客户端回读')
    source=_guard_path(Path(path))
    _board_check(source.is_file() and source.stat().st_size<=4194304,'请核对本轮客户端回读文件')
    data=read(source)
    _board_check(isinstance(data,dict) and isinstance(data.get('读取时间'),str)
                 and -30<=(_board_time()-_board_deadline(data['读取时间'].replace('Z','+00:00'))).total_seconds()<=180,
                 '回读超时或时区不明，请重新读取')
    return data


def _auto_identity(a,bind=False,*,inspect_only=False):
    """Pin one account, device, workspace and initialization event. Never store the raw UID."""
    check=_board_check
    work=Path(a.workspace)
    check(work.is_absolute() and work.is_dir() and work.resolve()==work and work!=Path(work.anchor)
          and not getattr(work.lstat(),'st_file_attributes',0)&0x400,'请指定实际工作目录的绝对路径')
    check(not (bind and inspect_only),'只读检查禁止绑定')
    root,node=_collab_home(readonly=inspect_only)
    check(not work.is_relative_to(root),'协作状态目录不可作工作空间')
    local=_guard_path(root/('workspace-'+_fp(os.path.normcase(str(work)))+'.json'))
    old=read(local) if local.exists() else {}
    check(isinstance(old,dict) and (bind or old),'本工作空间尚未完成绑定')
    facts=_auto_observation(a.facts)
    ids={}
    for k,attr in [('表标识','table_id'),('空间标识','space_id'),('根目录标识','folder_id'),('子表标识','tab_id')]:
        value=getattr(a,attr,None) or old.get(k)
        check(present(value) and value==value.strip()==facts.get(k),'团队位置与预置标识不符或首次绑定缺标识')
        ids[k]=value
    uid=facts.get('用户UID')
    check(present(uid) and uid.strip()==uid and len(uid)<=512 and not re.search(r'[\s\x00-\x1f]',uid)
          and facts.get('节点',node)==node and facts.get('工作空间')==str(work)
          and facts.get('类型')=='在线CSV' and all(facts.get(k) is True for k in ('完整','可读','可归档')),
          '客户端身份、目录、在线表类型、完整性或权限未确认')
    table=ids['表标识']
    sheet=_guard_path(Path(a.sheet))
    rows=board_read(sheet)
    check(facts.get('总表摘要')==hashlib.sha256(sheet.read_bytes()).hexdigest(),'总表导出与本轮客户端回读不符')
    state=_board_state(rows,table)
    initial=getattr(a,'initial_id',None) or old.get('初始化记录')
    setup=state['配置']
    check(initial==next(r['记录号'] for r in rows if r['类型']=='配置')
          and all(setup[k]==ids[k] for k in ('表标识','空间标识','根目录标识'))
          and setup.get('子表标识',ids['子表标识'])==ids['子表标识'] and facts.get('目标')==setup['目标'],
          '初始化记录、归档目标或团队标识不匹配')
    boss=state['负责人']
    owner=state['人员'][boss]
    uid_hash=_fp(uid)
    manager=owner==node
    inbox=facts.get('收件目录标识')
    solo=manager and inbox in (None,'') and facts.get('收件目录') in (None,'')
    if solo:
        inbox=''
    else:
        check(present(inbox) and inbox.strip()==inbox and inbox!=ids['根目录标识']
              and facts.get('收件目录')==setup['目标']+'/协作收件' and facts.get('收件目录唯一') is True
              and (manager or facts.get('可投递') is True),'协作收件位置、唯一性或投递权未确认')
    ids['收件目录标识']=inbox
    registered=next((n for n,v in state['人员'].items() if v==node),None)
    name=registered or auto_member(table,uid_hash)
    check(state['人员'].get(name,node)==node and (owner!=node or facts.get('可追加') is True)
          and (not re.fullmatch(r'成员[0-9a-f]{16}',name) or name==auto_member(table,uid_hash)),
          '成员名已有其他节点或负责人缺追加权限')
    for r in rows:
        if r['类型'] not in ('成员','配置'):continue
        account=json.loads(r['数据']).get('用户摘要')
        if r['操作端']==name:
            check((r['类型']=='配置' and account is None) or account==uid_hash,
                  '旧成员登记无用户摘要或与当前账号不符，请负责人核查')
        else:
            check(account!=uid_hash,'当前账号已在其他节点登记，禁止重复绑定')
    config=dict(工作空间=str(work),目标=setup['目标'],空间标识=ids['空间标识'],根目录标识=ids['根目录标识'])
    identity={**config,**ids,'初始化记录':initial,'负责人':boss,'负责人节点':owner,'节点':node,
              '角色':'负责人' if owner==node else '成员','成员名':name,'用户摘要':uid_hash}
    # Pin the account across workspaces. A separate, create-only receipt enables
    # the original owner's inbox without ever editing either initial binding.
    account=root/'auto-account.json'
    if not _guard_path(account).exists():
        for prior in root.glob('workspace-*.json'):
            known=read(_guard_path(prior))
            check(known.get('节点')==node and known.get('用户摘要')==uid_hash,'此设备已绑定另一账号')
    pins=[(account,{'节点':node,'用户摘要':uid_hash})]
    base=identity
    upgrade=_guard_path(root/('inbox-'+_fp(table)+'.json'))
    if manager and old.get('收件目录标识')=='' and inbox:
        check(upgrade.exists() or (bind and facts.get('收件目录唯一') is True),
              '请负责人核实唯一收件目录后重新绑定，以开启多人协作')
        base={**identity,'收件目录标识':''}
        pins.append((upgrade,identity))
    else:
        check(not upgrade.exists(),'已启用多人协作，不能撤销或替换收件目录')
    pins.extend([(local,base),(root/('table-'+_fp(table)+'.json'),base),(work/'政策归档目标.json',config)])
    for path,value in pins:
        check(read(path)==value if _guard_path(path).exists() else bind,
              '账号、节点、工作空间或团队绑定冲突，禁止切换或覆盖')
    if not inspect_only:_board_remember(table,rows)
    if bind:
        for path,value in pins:
            if not path.exists():
                try:write(path,value)
                except FileExistsError:pass
            check(read(_guard_path(path))==value,'并发绑定冲突，停止操作')
    return {**identity,'已登记':bool(registered),'多人协作':bool(inbox),
            '职责':['管理','采集'] if manager else ['采集']}


def auto_verified(a):
    return _auto_identity(a)


def auto_binding(a):
    """Produce a plan or check a client readback. This code never schedules a job."""
    if a.action=='bind':
        return {**_auto_identity(a,True),'状态':'已绑定本机'}
    return _schedule_result(a,auto_verified(a))


def _schedule_result(a,ident):
    name='低空政策巡检-'+_fp([ident['表标识'],ident['用户摘要'],ident['节点']])[:16]
    duties=('负责人兼采集，单计划先管理再采集。先核对在途写入，已启用多人协作时处理收件，再做已分配给本人的采集任务。'
            if ident['角色']=='负责人' else '仅采集本人已分配的任务，经协作收件投递，禁止直接改写总表。')
    prompt=(f'执行{name}。调用 low-altitude-policy，按 references/batch.md 第六节读取当前工作空间绑定、'
            f'真实身份和权限，完整导出唯一在线总表，直接执行 batch.py auto tick，按返回动作处理并回读。{duties}'
            '重复任务复用，遇冲突停写。禁止自动批准或伪造回执。')
    mode=getattr(a,'cadence',None) or 'native'
    _board_check(mode in ('native','hourly','staggered'),'未知巡检周期')
    base=dict(工作空间=ident['工作空间'],名称=name,类型='本地',周期分钟=30 if mode=='native' else 60,
              启用=True,提示词=prompt)
    plans=([dict(base,分钟锚点=0),dict(base,名称=name+'-半点',分钟锚点=30)]
           if mode=='staggered' else [base])
    effective=60 if mode=='hourly' else 30
    result={'模式':mode,'名称':name,'周期分钟':effective,'计划':plans,
            '状态':'仅生成计划，由 WorkBuddy 客户端查重、复用或创建并回读'}
    if a.action=='plan' and mode=='native':
        return {**base,'状态':result['状态']}
    if a.action=='plan':
        return result
    _board_check(a.action in ('reconcile','scheduled'),'未知绑定动作')
    data=_auto_observation(a.schedule)
    jobs=data.get('任务')
    _board_check(data.get('清单完整') is True and isinstance(jobs,list) and
                 all(isinstance(j,dict) and isinstance(j.get('名称'),str) and present(j['名称'])
                     and isinstance(j.get('任务标识'),str) and present(j['任务标识'])
                     and isinstance(j.get('提示词'),str) for j in jobs),'缺少完整的本机任务回读')
    _board_check(len(set(j['任务标识'] for j in jobs))==len(jobs),'客户端计划 ID 重复，请重新读取')
    matches=[j for j in jobs if j['名称'].startswith(name) or name in j['提示词'] or
             (j.get('工作空间')==ident['工作空间'] and 'batch.py auto tick' in j['提示词'])]
    expected={p['名称']:p for p in plans}
    found={}
    times={}
    stamp=_board_deadline(data['读取时间'].replace('Z','+00:00'))
    for job in matches:
        key=job['名称']
        _board_check(key in expected and key not in found,'已有同组、重名或冲突的巡检计划，停止新建')
        required=expected[key]
        _board_check(all(type(job.get(k)) is type(v) and job[k]==v for k,v in required.items()),
                     '当前计划已暂停或周期、分钟锚点、身份、目录、提示词不符，请保留现场')
        found[key]=job
        if mode!='native' or '下一次运行时间' in job:
            when=job.get('下一次运行时间')
            _board_check(isinstance(when,str) and present(when),'须读取客户端实际下一次运行时间')
            nxt=_board_deadline(when.replace('Z','+00:00')).astimezone(_board_time().tzinfo)
            _board_check(0<(nxt-stamp).total_seconds()<=60*job['周期分钟'] and nxt>_board_time(),
                         '下次触发时间已过或超出对应周期，请重读')
            if mode=='staggered':
                _board_check(nxt.minute==required['分钟锚点'] and not nxt.second and not nxt.microsecond,
                             '客户端没有按北京时间整点和半点调度')
            times[key]=nxt
    missing=[p for p in plans if p['名称'] not in found]
    if mode=='staggered' and not missing:
        _board_check(abs((times[name]-times[name+'-半点']).total_seconds())==1800,
                     '两项实际下次触发时间未相隔 30 分钟')
    ids=[found[k]['任务标识'] for k in expected if k in found]
    if a.action=='reconcile':
        return {**result,'待创建':missing,'已匹配标识':ids,
                '状态':'只创建缺少的触发项，逐项回读' if missing else '复用原计划，禁止重复创建'}
    _board_check(not missing,'缺少匹配的本地触发项，当前模式未核实')
    summary={'状态':'已核对客户端回读','模式':mode,'名称':name,'任务标识列表':ids,
             '周期分钟':effective,'单项周期分钟':base['周期分钟'],'满足半小时':effective==30,
             '下次运行时间':[t.isoformat() for t in sorted(times.values())],'已验证实际执行':False}
    if len(ids)==1:summary['任务标识']=ids[0]
    return summary



def _write_fresh(state, event, now):
    """Only live task heads may authorize a new member write."""
    check = _board_check
    when = _board_deadline(event['时间'])
    check((when-now).total_seconds() <= 5, '记录时间晚于本机时间，请校时后重新核实')
    task = event['任务号']
    old = state['现状'].get(task)
    if event['类型']=='指令':check(0<=(now-when).total_seconds()<=180,'管理指令已过期，请从新鲜总表重算')
    if event['类型'] in ('任务','线索') and event['动作'] not in ('退回','改派','通过'):
        check(not _solo_paused(state,old),'负责人已暂停，先核对本轮新指令')
    if event['类型'] == '任务':
        check(event['上一记录'] == (old['记录号'] if old else ''), '任务已变化，请读取最新状态')
        if event['动作']=='恢复':
            check(old and old['状态']=='执行中' and _board_deadline(old['期限'])<=now
                  and sum(t['执行端']==old['执行端'] and t['状态']=='执行中'
                          for t in state['现状'].values())==1,'恢复条件变化或有多项并行任务')
        if event['动作'] in ('续期', '提交', '受阻'):
            check(old and _board_deadline(old['期限']) > now, '原领取已到期，禁止补写')
        if event['状态'] == '执行中':
            end = _board_deadline(event['期限'])
            check(end > now, '领取已过期，禁止写入')
            if event['动作'] == '续期':
                check(end > _board_deadline(old['期限']), '续期未延长有效期')
    elif event['类型'] in ('原件', '线索'):
        head = json.loads(event['数据'])['领取记录']
        check(old and old['记录号'] == head and old['状态'] == '执行中'
              and _board_deadline(old['期限']) > now, '原件或线索的领取已变化或到期')


def writer_pending(binding):
    """Return only the unresolved write ID for this pinned owner, never a second grant."""
    import sqlite3
    from contextlib import closing
    root, node = _collab_home()
    _board_check(binding.get('角色') == '负责人' and binding.get('节点') == node
                 and binding.get('负责人节点',node) == node, '仅负责人可读取本机在途记录')
    db = root/'board-writer.sqlite3'
    for ext in ('','-journal','-wal','-shm'):
        _guard_path(Path(str(db)+ext))
    if not db.exists():
        return None
    try:
        with closing(sqlite3.connect(db,timeout=10)) as con:
            con.execute('PRAGMA trusted_schema=OFF')
            found = con.execute("SELECT rid FROM attempts WHERE tab=? AND state='pending'",
                                (_fp(binding['表标识']),)).fetchone()
            return found[0] if found else None
    except sqlite3.Error as exc:
        raise ValueError('无法读取本机在途记录，停止写入') from exc


def _write_payload(root, address, event, body):
    """A private transport body, separate from all headered board snapshots and deltas."""
    raw = body.encode('utf-8')
    check = _board_check
    check(len(BOARD_FIELDS) == 18 and not body.startswith('\ufeff') and '\r' not in body and '\n' not in body
          and list(csv.reader([body], strict=True)) == [[event[k] for k in BOARD_FIELDS]],
          '写入内容必须为与审批记录完全一致的无表头单行 18 列 CSV')
    with tempfile.NamedTemporaryFile(dir=root, prefix='row-'+address.split(':')[0]+'-'+event['记录号'][:9]+'-',
                                     suffix='.csv', delete=False) as stream:
        stream.write(raw)
        path = Path(stream.name)
    check(_guard_path(path).read_bytes() == raw, '本机单行载荷回读不符，禁止写表')
    return dict(写入文件=str(path), 写入SHA256=hashlib.sha256(raw).hexdigest(),
                写入行数=1, 写入列数=18, 含表头=False, 数据行=body)


def auto_write(a, binding, rows, delta):
    """Authorize one coordinate write locally, or reconcile an observed result. No network I/O."""
    import io
    import sqlite3
    from contextlib import closing

    check = _board_check
    action = a.action
    check(action in ('prepare', 'confirm', 'resolve'), '未知写入步骤')
    check(isinstance(delta, list) and len(delta) == 1, '每次仅允许一条差量')
    event = _board_row(delta[0], set())
    rid = event['记录号']
    check(event == _board_event(**{**event, '记录号': ''}), '差量记录被改写')
    table = binding['表标识']
    root, node = _collab_home()
    state = _board_state(rows, table)
    boss = state['负责人']
    check(binding.get('角色') == '负责人' and binding.get('负责人') == boss == binding.get('成员名')
          and binding.get('节点') == node == state['人员'][boss], '仅已绑定的负责人固定设备可写总表')
    check(all(binding.get(k) == state['配置'][k] for k in ('空间标识','根目录标识','目标'))
          and present(binding.get('子表标识')), '绑定与总表配置不符')
    check(a.window, '须提供本轮实测表区记录')
    path = _guard_path(Path(a.window))
    check(path.is_file() and path.stat().st_size <= 32768, '表区记录缺失或过大')
    window_digest = hashlib.sha256(path.read_bytes()).hexdigest()
    win = read(path)
    check(isinstance(win, dict) and all(win.get(k) == binding[k] for k in ('表标识','子表标识')),
          '表区与绑定的表或子表不符')
    check(present(win.get('读取时间')), '表区缺少读取时间')
    observed = _board_deadline(win['读取时间'].replace('Z','+00:00'))
    confirm = action == 'confirm'
    before = rows[:-1] if confirm else rows
    if confirm:
        check(rows and rows[-1] == event, '尾行未核符，保留在途记录，禁止重写')
    check(not any(row['记录号'] == rid for row in before), '差量已出现，禁止重复写入')
    n = len(before) + 2
    address = f'A{n}:R{n}'
    check(win.get('已用区域') == f'A1:R{len(rows)+1}' and win.get('目标区域') == address
          and win.get('目标全空') is (not confirm), '已用范围、目标坐标或实测空行不符')
    check(all(count(win.get(k)) and win[k] >= size for k, size in (('容量行数',n),('容量列数',18))),
          '表格容量不足，请核实后再操作')
    _rowcheck_cells(win, event if confirm else None)
    if action == 'prepare':
        _board_state(rows+[event], table)
    if action == 'resolve':
        check(getattr(a, 'stopped', False) is True, '须核实原请求已终止，无在途写入')
    line = io.StringIO(newline='')
    csv.writer(line, lineterminator='\r\n').writerow([event[k] for k in BOARD_FIELDS])
    body = line.getvalue().removesuffix('\r\n')
    check(len(body.encode('utf-8')) + 2 <= _BOARD_LINE, '差量行过大')

    tab = _fp(table)
    base = _fp(before)
    proof = _fp([binding['子表标识'], node, address, base, event])
    db = root/'board-writer.sqlite3'
    for ext in ('','-journal','-wal','-shm'):
        _guard_path(Path(str(db)+ext))
    result = {'允许写入':False, '目标区域':address, '记录号':rid}
    try:
        with closing(sqlite3.connect(db, timeout=10)) as con, con:
            con.execute('PRAGMA trusted_schema=OFF')
            # A failed first grant must leave a readable, empty pending journal.
            con.execute('CREATE TABLE IF NOT EXISTS attempts(tab TEXT, rid TEXT, proof TEXT, started REAL, state TEXT, PRIMARY KEY(tab,rid))')
            con.execute("CREATE UNIQUE INDEX IF NOT EXISTS only_pending ON attempts(tab) WHERE state='pending'")
            con.execute('CREATE TABLE IF NOT EXISTS baseline(tab TEXT PRIMARY KEY, size INTEGER, content TEXT)')
            con.execute('BEGIN IMMEDIATE')
            current = con.execute('SELECT size,content FROM baseline WHERE tab=?',(tab,)).fetchone()
            if current:
                size, content = current
                check(len(rows) >= size and _fp(rows[:size]) == content,
                      '历史行顺序或内容改变，停止写入并核对')
            prior = con.execute('SELECT proof,started,state FROM attempts WHERE tab=? AND rid=?',(tab,rid)).fetchone()
            now = _board_time()
            check(-5 <= (now-observed).total_seconds() <= 60, '实测表区过期或时钟异常，请重新读取')
            if action == 'prepare':
                if prior:
                    check(prior[2] == 'cancelled' and observed.timestamp() > prior[1],
                          '差量在途、已确认或未在解锁后重新实测，禁止重发')
                check(not con.execute("SELECT 1 FROM attempts WHERE tab=? AND state='pending'",(tab,)).fetchone(),
                      '总表仍有在途记录，请先确认或核实终止')
                _write_fresh(state, event, now)
                if prior:
                    con.execute("DELETE FROM attempts WHERE tab=? AND rid=? AND state='cancelled'",(tab,rid))
                con.execute("INSERT INTO attempts VALUES (?,?,?,?,'pending')",
                            (tab,rid,proof,max(now.timestamp(),observed.timestamp())))
                result.update(状态='仅用本次写入文件原文，核摘要与数据行一致，向目标区域写一次后立即回读。'
                                   '禁止整份写入差量、带表头或重放',允许写入=True)
            else:
                check(prior and prior[0] == proof, '无对应在途记录，或快照前缀、差量及子表不一致')
                check(prior[2] == 'pending' or (confirm and prior[2] == 'confirmed'), '原差量已撤销或已确认')
                if confirm:
                    check(observed.timestamp() >= prior[1], '请在写入后重新读取')
                    status = '已核对整表及尾行'
                    result.update(整表前缀已核=True,尾行18列已核=True,已核条数=1,需另造差量=False,
                                  前缀数据行数=len(before),目标行=n,回读结果='输入回读一致')
                    if event['状态'] == '执行中' and _board_deadline(event['期限']) <= now:
                        status += '，领取已过期，不得继续执行'
                else:
                    check(observed.timestamp() > prior[1], '终止后须重新读取整表及目标空行')
                    con.execute('UPDATE attempts SET started=? WHERE tab=? AND rid=?',
                                (max(now.timestamp(),observed.timestamp()),tab,rid))
                    status = '已核实未写入，须重新实测和审核，禁止沿用旧许可'
                con.execute('UPDATE attempts SET state=? WHERE tab=? AND rid=?',
                            ('confirmed' if confirm else 'cancelled',tab,rid))
                result.update(状态=status)
            _board_remember(table, rows)
            con.execute('INSERT OR REPLACE INTO baseline VALUES(?,?,?)',(tab,len(rows),_fp(rows)))
            if action == 'prepare':
                check(hashlib.sha256(path.read_bytes()).hexdigest()==window_digest,'实测表区文件已变化')
                if getattr(a,'sheet',None) and getattr(a,'facts',None):
                    sheet_digest=hashlib.sha256(_guard_path(a.sheet).read_bytes()).hexdigest()
                    facts=_guard_path(a.facts)
                    facts_digest=hashlib.sha256(facts.read_bytes()).hexdigest()
                    check(read(facts)['总表摘要']==sheet_digest and board_read(a.sheet)==rows,
                          '许可生成前快照发生变化')
                    result.update(快照SHA256=sheet_digest,表区SHA256=window_digest,事实SHA256=facts_digest,
                                  目标行=n,已用区域=win['已用区域'],表区读取时间=win['读取时间'])
                result.update(_write_payload(root, address, event, body))
                # Keep the original proof format for existing in-flight writes and earlier clients.
                con.execute('CREATE TABLE IF NOT EXISTS payload_checks(tab TEXT PRIMARY KEY, digest TEXT)')
                con.execute('INSERT OR REPLACE INTO payload_checks VALUES(?,?)',(tab,_fp(result)))
                if binding.get('角色')=='负责人' and not binding.get('多人协作') and getattr(a,'facts',None):
                    _reconcile_save(con,root,tab,a,result)
    except sqlite3.Error as exc:
        raise ValueError('无法确认本机总表写入记录，请停止远端操作') from exc
    return result




# WorkBuddy supplies the verified team identity, scoped listing and the scheduler.
# Members publish immutable transport requests. Only the pinned owner writes A:R.
def _auto_packet(binding,row):
    info={k:binding[k] for k in ('表标识','子表标识','初始化记录','收件目录标识')}
    if row['操作端']==binding['负责人']:info['收件目录标识']=''
    return {'格式':'policy-event-1',**info,'行':row}


def _auto_name(row):
    return 'policy-'+row['记录号']+'.txt'


def _auto_subject(row, actor):
    _board_check(row['操作端']==actor and row['记录号']==_board_event(**{**row,'记录号':''})['记录号'],
                 '请求已改变或来源不符')
    _board_check((row['类型'],row['动作']) in {
        ('成员','登记'), ('任务','领取'), ('任务','续期'), ('任务','恢复'), ('任务','提交'), ('任务','受阻'),
        ('原件','登记'), ('线索','登记'), ('异常','记录')},'投递通道不接受管理操作')


def _auto_join(binding):
    return _board_event(类型='成员',动作='登记',状态='待分配',操作端=binding['成员名'],
                        数据={'节点':binding['节点'],'用户摘要':binding['用户摘要']},时间=_board_time().isoformat())


def _auto_make(a,binding,job,event):
    """Generate a verified board delta in an isolated directory with no remote effects."""
    with tempfile.TemporaryDirectory() as d:
        args=argparse.Namespace(action=event,sheet=a.sheet,table_id=binding['表标识'],
            task=job['任务号'],head=job['记录号'],out=Path(d)/'proposed.csv',data=a.data,
            result=a.result,evidence=a.evidence,human=False,stopped=False)
        result=board_run(args)
        if not args.out.exists():return None
        return board_read(args.out)[0]


def _auto_move(binding,rows,row,*,uid_hash=None,local=False):
    """Validate an uncommitted proposal against the *current* complete ledger."""
    check=_board_check
    table=binding['表标识']
    state=_board_state(rows,table)
    who=row['操作端']
    _auto_subject(row,who)
    if local:
        check(who==binding['成员名']==state['负责人'] and binding['角色']=='负责人'
              and row['类型']!='成员','本地采集必须使用已初始化的负责人原身份')
    else:
        check(who!=state['负责人'],'负责人不可经成员通道代写')
    now=_board_time()
    at=_board_deadline(row['时间'])
    check((at-now).total_seconds()<=30,'提议时间晚于当前时间')
    operation=row['动作']
    if row['类型']=='成员':
        info=json.loads(row['数据'])
        check((binding['角色']!='负责人' or uid_hash!=binding['用户摘要']) and
              not any(json.loads(r['数据']).get('用户摘要')==uid_hash for r in rows if r['类型']=='成员'),
              '账号已作为负责人或成员登记，禁止重复登记')
        check(set(info)=={'节点','用户摘要'} and info['用户摘要']==uid_hash and
              auto_member(table,uid_hash)==who and row['状态']=='待分配' and
              row==_board_event(类型='成员',动作='登记',状态='待分配',操作端=who,数据=info,时间=row['时间']),
              '申请登记的成员与上传者不一致')
    else:
        registrations=[json.loads(x['数据']) for x in rows if x['类型']=='成员' and x['操作端']==who]
        check(local or len(registrations)==1 and registrations[0].get('用户摘要')==uid_hash
              and registrations[0]['节点']==state['人员'].get(who),'无法核实上传者与登记成员的对应关系')
        if row['类型']=='异常':
            _board_state(rows+[row],table)
            return
        job=state['现状'].get(row['任务号'])
        check(job and job['执行端']==who,'非本人的任务')
        check(not _solo_paused(state,job) or row['类型']=='原件','负责人已暂停，禁止新领取和开工')
        if operation=='领取':
            check(not any(t['执行端']==who and t['状态']=='执行中' for t in state['现状'].values()),
                  '本人已有进行中的任务')
        elif operation=='恢复':
            _write_fresh(state,row,now)
            check(row==_board_recovery(job,state['人员'][who],at),'恢复与原执行端不符')
        else:
            _board_current(state,state['人员'][who],job['任务号'],job['记录号'])
        if row['类型']=='任务':
            check(row['上一记录']==job['记录号'],'任务已变化，禁止从旧记录继续')
            changed={'上一记录','记录号','动作','操作端','状态','期限','时间'}
            if operation=='恢复' or job['动作']=='恢复':
                changed.add('数据')
                check(operation=='恢复' or not row['数据'],'恢复节点仅用于本次恢复')
            if operation in ('提交','受阻'):changed.update(('结果','证据'))
            check(all(row[k]==job[k] for k in BOARD_FIELDS if k not in changed),'请求修改了未获授权的字段')
            if operation in ('领取','续期','恢复'):
                check(_board_deadline(row['期限'])>now,'领取或续期请求已过期')
                if operation=='续期':
                    check(_board_deadline(row['期限'])>_board_deadline(job['期限']),'续期未延长有效期')
            else:check(not row['期限'],'提交不允许保留领取期限')
        else:
            info=json.loads(row['数据'])
            check(set(info)=={'领取记录','文件'} and info['领取记录']==job['记录号']
                  and row['轮次']==job['轮次'],'原件或线索来自旧轮次')
            doc=info['文件']
            check(set(doc)<=set('标题 发文地区 制发机关 本件文号 原文链接 附件标识 文件标识 远端路径 大小 摘要值 已核 ETag 源摘要 定位 封装格式 封装摘要 封装大小 网页派生'.split())
                  and row['证据']==doc['原文链接'] and row['任务内容']==doc['标题'],'资料字段或公开出处不符')
            if row['类型']=='原件':
                current=state['索引头'].get(policy_key(doc))
                check((current['记录号'] if current else '')==row['上一记录'],'原件已有后续登记')
                check(not current or json.loads(current['数据'])['文件']['摘要值']!=doc.get('摘要值'),
                      '同版原件已在总表登记')
                check(row['状态']=='已回读' and not any(k in doc['远端路径'] for k in ('\\','/协作收件/')),
                      '请核实原件路径和回执')
            else:
                check(row['状态']=='待核' and
                      set(doc)<=set('标题 发文地区 制发机关 本件文号 原文链接 附件标识'.split()) and
                      not any(r['结果']==row['结果'] for r in state['线索']),'线索应精简、去重，不得视为已核原件')
    _board_state(rows+[row],table)


def _auto_incoming(a,binding,rows):
    check=_board_check
    check(a.packet is not None and a.delta is None,'须指定一份投递请求')
    p=_guard_path(a.packet)
    check(p.stat().st_size<=256*1024,'投递文件过大')
    obj=read(p)
    row=_board_row(obj['行'],set())
    check(_auto_packet(binding,row)==obj and p.name==_auto_name(row),'不是本表的原始投递文件')
    if a.action!='prepare':return row
    if row['操作端']==binding['负责人']:
        from contextlib import closing
        root,_=_collab_home()
        check(not a.origin and p==root/_auto_name(row),'负责人仅能就地核对本机生成的采集请求')
        with closing(_auto_journal(root,binding)) as con, con:
            scope=_auto_scope(binding)
            if row['类型']=='异常':
                queued=con.execute('SELECT rowdata FROM issue_outbox WHERE scope=? AND rid=?',(scope,row['记录号'])).fetchone()
                check(row in rows or queued and row==json.loads(queued[0]),'未找到原异常凭据')
            else:check(row in _auto_pending(con,scope),'无对应本机采集请求')
        if row not in rows:
            _auto_move(binding,rows,row,local=True)
            if row['类型']=='原件':_intake_before_append(binding,rows,row)
        return row
    check(present(binding.get('收件目录标识')) and a.origin is not None,'未开启多人协作或缺团队回读的文件来源')
    origin=read(_guard_path(a.origin))
    check(origin.get('父目录标识')==binding['收件目录标识'] and origin.get('空间标识')==binding['空间标识']
          and origin.get('文件名')==p.name and present(origin.get('文件标识')) and origin.get('原上传人已核') is True
          and present(origin.get('上传人UID')) and origin.get('摘要值')==hashlib.sha256(p.read_bytes()).hexdigest()
          and origin.get('唯一') is True and origin.get('未被他人修改') is True,
          '无法确认投递目录、原上传人、唯一性或远端摘要')
    check(-30<=(_board_time()-_board_deadline(origin['读取时间'].replace('Z','+00:00'))).total_seconds()<=180,'请重读投递来源')
    who=_fp(origin['上传人UID'])
    if row in rows:return row
    _auto_move(binding,rows,row,uid_hash=who)
    if row['类型']=='原件':
        doc=json.loads(row['数据'])['文件']
        reference=origin.get('远端原件',{})
        check(all(reference.get(k)==doc.get(k) for k in ('封装格式','封装摘要','封装大小','网页派生'))
              and all(reference.get(k)==doc[k] for k in ('文件标识','远端路径','大小','摘要值','已核')),
              '原件必须由负责人端独立读回核符')
    return row


def _auto_coordinator(a,binding,rows):
    _board_check(binding['角色']=='负责人','仅负责人固定设备可写总表')
    if a.packet:
        row=_auto_incoming(a,binding,rows)
        if a.action=='prepare' and row in rows:
            return {'状态':'总表已含相同记录，若有在途记录先确认','记录号':row['记录号'],'允许写入':False}
    else:
        _board_check(a.delta and a.human,'管理操作需要明确的负责人指令及一行差量')
        parts=board_read(a.delta)
        _board_check(len(parts)==1 and parts[0]['操作端']==binding['负责人'] and
                     ((parts[0]['类型']=='任务' and parts[0]['动作'] in ('发布','通过','退回','改派')) or
                      (parts[0]['类型']=='指令' and parts[0]['动作']=='下达') or
                      (parts[0]['类型']=='迁移' and parts[0]['动作']=='迁移') or
                      (parts[0]['类型']=='导航' and parts[0]['动作']=='维护') or
                      (parts[0]['类型']=='草稿' and parts[0]['动作']=='提议')),'仅接受一条负责人管理操作')
        row=parts[0]
        if a.action=='prepare':
            _dispatch_fresh(rows,row)
            if row['类型']=='指令' and row['结果'] in ('批量归档','连续采集'):_intake_approve(binding,rows,row)
            if row['类型']=='迁移':
                _board_check(a.table_id in (None,binding['表标识']),'表标识与绑定不符')
                a.table_id=binding['表标识']
                _board_check(a.old_snapshot and a.snapshot and
                             row==_relocate(a,_board_state(rows,a.table_id),stamp=row['时间']),
                             '须重验迁移前后实物凭据')
    return auto_write(a,binding,rows,[row])


def _auto_journal(root,binding):
    """Private cross-process outbox. The remote task state always comes from the CSV."""
    import sqlite3
    db=root/'automation.sqlite3'
    for suffix in ('','-wal','-shm','-journal'):_guard_path(Path(str(db)+suffix))
    con=sqlite3.connect(db,timeout=10)
    try:
        con.execute('PRAGMA trusted_schema=OFF')
        con.execute('BEGIN IMMEDIATE')
        con.execute('CREATE TABLE IF NOT EXISTS issue_keys(scope TEXT,item TEXT,digest TEXT,PRIMARY KEY(scope,item))')
        con.execute('CREATE TABLE IF NOT EXISTS issue_outbox(scope TEXT,rid TEXT,rowdata TEXT,PRIMARY KEY(scope,rid))')
        con.execute('CREATE TABLE IF NOT EXISTS issue_context(scope TEXT PRIMARY KEY,job TEXT)')
        con.execute('CREATE TABLE IF NOT EXISTS outbox(scope TEXT, rid TEXT, rowdata TEXT, PRIMARY KEY(scope,rid)) WITHOUT ROWID')
        con.execute('CREATE TABLE IF NOT EXISTS checkpoints(slot TEXT PRIMARY KEY, path TEXT UNIQUE, scope TEXT, marks TEXT)')
        con.execute('CREATE TABLE IF NOT EXISTS grants(scope TEXT PRIMARY KEY, lease TEXT, head TEXT)')
        con.execute('CREATE TABLE IF NOT EXISTS member_segments(scope TEXT PRIMARY KEY, lease TEXT, head TEXT, until_at INTEGER)')
        con.execute('CREATE TABLE IF NOT EXISTS runs(scope TEXT PRIMARY KEY, lease TEXT, until_at INTEGER)')
        con.execute('CREATE TABLE IF NOT EXISTS finished_runs(scope TEXT,lease TEXT,closed_at INTEGER NOT NULL,reason TEXT NOT NULL,PRIMARY KEY(scope,lease)) WITHOUT ROWID')
        con.execute('CREATE TABLE IF NOT EXISTS retired(scope TEXT, rid TEXT, rowdata TEXT, PRIMARY KEY(scope,rid)) WITHOUT ROWID')
        return con
    except Exception:
        con.close()
        raise


def _auto_scope(binding):
    return _fp([binding[k] for k in ('表标识','子表标识','初始化记录','节点','用户摘要')])


def _auto_pending(con,scope):
    return [json.loads(x[0]) for x in con.execute('SELECT rowdata FROM outbox WHERE scope=? ORDER BY rid',(scope,))]


def _batch_path(work,folder):
    _board_check(folder and folder.is_absolute() and folder!=work and folder.is_relative_to(work)
                 and '..' not in folder.parts,'断点须位于已绑定工作空间内')
    path=work
    for part in folder.relative_to(work).parts+('续查',):
        path=path/part
        _board_check(not path.is_symlink() and (not path.exists() or
                     path.is_dir() and not getattr(path.lstat(),'st_file_attributes',0)&0x400),
                     '断点目录不可为链接、重解析点或普通文件')
    return os.path.normcase(str(folder))


def _batch_named(folder,job):
    # A filename is only a hint to stop a fresh start, never an assignment.
    tag=job['任务号']
    return any(label and re.search(r'(?<![a-zA-Z0-9])'+re.escape(label)+r'(?![a-zA-Z0-9])',folder.name,re.I)
               for label in (tag,tag.replace('-','')))


def _batch_log(folder,binding,heads):
    """Some older batches retained auto resume output instead of a team plan."""
    logs=folder/'logs'
    if not logs.is_dir() or logs.is_symlink() or getattr(logs.lstat(),'st_file_attributes',0)&0x400:return None
    matched=None
    for path in logs.glob('*.json'):
        try:
            if _guard_path(path).stat().st_size>4194304:continue
            obj=read(path)
        except (OSError,ValueError,RecursionError):continue
        if not isinstance(obj,dict) or obj.get('允许开工') is not True or not isinstance(obj.get('任务'),dict):continue
        row=obj['任务']
        if (not isinstance(row.get('记录号'),str) or heads.get(row['记录号'])!=row
            or any(obj.get(k,binding[k])!=binding[k] for k in ('节点','用户摘要','表标识','子表标识','初始化记录'))
            or obj.get('成员名')!=binding['成员名']
            or obj.get('角色')!=binding['角色'] or not re.fullmatch('[0-9a-f]{32}',str(obj.get('运行号')))):
            return False
        matched=True
    return matched


def _batch_discover(work,binding,job,heads):
    """Separate linked batches from unbound journals needing independent digests."""
    linked=set()
    hints=set()
    def fail(error):
        raise error
    for directory,dirs,files in os.walk(work,onerror=fail):
        parent=Path(directory)
        dirs[:]=[n for n in dirs if n not in ('.git','.venv','__pycache__')
                 and not (parent/n).is_symlink() and not getattr((parent/n).lstat(),'st_file_attributes',0)&0x400]
        if parent.name!='续查' or parent.parent==work:continue
        folder=parent.parent
        if '团队查重.json' in files:
            prior=read(_guard_path(parent/'团队查重.json'))
            if (prior.get('任务号')==job['任务号'] and prior.get('领取记录') in heads
                and all(prior.get(k)==binding[k] for k in ('节点','目标'))):
                linked.add(folder)
        elif '任务进度.json' in files:
            grant=_batch_log(folder,binding,heads)
            if grant:linked.add(folder)
            elif job['轮次']=='1' and _batch_named(folder,job):hints.add(folder)
    return linked,hints


def _batch_blank(folder):
    """Only a pristine plan, optionally with empty derived queues, may yield its slot."""
    if any(p.name not in ('plan.json','results.json','栏目任务.json','续查') for p in folder.iterdir()):return False
    state=folder/'续查'
    if state.exists() and any(p.name not in ('任务进度.json','待办队列.json','异常记录.json')
                              or not _guard_path(p).is_file() for p in state.iterdir()):return False
    data=read(_guard_path(folder/'results.json'))
    plan=read(_guard_path(folder/'plan.json'))
    if set(data)!=set(FIELDS)|{'范围号'} or data['范围号']!=plan['范围号']:return False
    if any(data[k] for k in FIELDS if k!='检索日志') or read(_guard_path(folder/'栏目任务.json'))['子任务']:return False
    blank=dict.fromkeys(FIELDS['检索日志'].split())
    if data['检索日志']!=[dict(blank,任务号=t['任务号'],状态='未查',末页确认=False) for t in plan['地区与检索组']]:
        return False
    record=state/'任务进度.json'
    if not record.exists():return True
    previous=read(record)
    return not previous['尝试记录'] and not previous['栏目基线']


def _batch_history(folder,job,plan,last,report,frozen,*,strict_source=False):
    """Validate the original plan as recorded. Never re-expand or renumber it."""
    visits=last['尝试记录']
    _board_check(last['快照号']==digest([report,frozen,visits]),'旧进度快照与原批次内容不符，禁止覆盖')
    own={'检索日志:'+t['任务号'] for t in plan['地区与检索组'] if t['地区']==job['地区']}
    _board_check(any(visits.get(key) for key in own),'无本任务地区的实际检索尝试，禁止凭地名关联')
    for key,items in visits.items():
        for item in items:
            payload={k:v for k,v in item.items() if k not in ('记录号','登记时间')}
            _board_check(item['编号']==key and digest(payload)==item['记录号']
                         and (file_facts(folder,item['证据'])['摘要值']==item['摘要值'] if strict_source else _evidencecare_match(folder,item)),
                         '旧尝试或证据摘要不符，保留原件复核')


def _checkpoint(con,binding,rows,job,requested=None,expect_scope=None,expect_snapshot=None):
    """Pin one local batch to one assignment. Renewals change only the ledger head."""
    check=_board_check
    work=Path(binding['工作空间'])
    slot=_fp([_auto_scope(binding),job['任务号'],job['轮次']])
    heads={r['记录号']:r for r in rows if r['类型']=='任务' and r['任务号']==job['任务号']
           and r['轮次']==job['轮次'] and r['状态']=='执行中' and r['执行端']==binding['成员名']}
    check(heads.get(job['记录号'])==job,'执行端、本轮任务或任务头不符')
    pinned=expect_scope is not None or expect_snapshot is not None
    check(not pinned or (requested and present(expect_scope) and present(expect_snapshot)),
          '旧批迁移须同时指定原目录、范围号和快照号')
    default=work/'任务批次'/slot[:24]
    prior=con.execute('SELECT path,scope,marks FROM checkpoints WHERE slot=?',(slot,)).fetchone()
    if pinned and prior and Path(prior[0])==default and requested!=default:
        _batch_path(work,default)
        check(set(json.loads(prior[2]))<={'journal'} and _batch_blank(default),
              '已登记的默认批次存在进展，禁止切换')
        prior=None
    if prior:
        folder=Path(prior[0])
    else:
        _batch_path(work,default)
        linked,hints=_batch_discover(work,binding,job,heads)
        check(len(linked)<=1,'同轮有多个可能的工作副本，暂停合并或重建')
        if hints and not linked:
            if not requested:
                return {'断点状态':'待核旧批次','候选批次目录':sorted(map(str,hints))}
            check(requested in hints and pinned,'存在原进度，须指定历史目录和独立保存的范围号、快照号')
        folder=next(iter(linked),None) or requested or default
        if folder!=default and default.exists():
            check(_batch_blank(default),'默认目录已有记录，多个批次禁止自动合并')
        if folder==default and not requested and not default.exists():
            return {'断点状态':'未登记','建议批次目录':str(default)}
    path=_batch_path(work,folder)
    check(not requested or requested==folder,'同一任务轮次禁止切换批次')
    plan=read(_guard_path(folder/'plan.json'))
    data=read(_guard_path(folder/'results.json'))
    scope=plan['范围号']
    check((not prior or prior[1]==scope) and scope==data['范围号']
          and scope==digest({k:v for k,v in plan.items() if k!='范围号'})
          and any(t['地区']==job['地区'] for t in plan['地区与检索组']),'断点范围或原任务地区不符')
    card=_supply_history([r for r in rows if r['任务号']==job['任务号']]).get(job['任务号'])
    if card:
        check((plan['开始'],plan['基准日'])==(card['开始'],card['基准日']) and
              sorted((t['地区'],t['检索组']) for t in plan['地区与检索组'])==[(card['地区'],g) for g in card['检索组']],
              '断点超出或遗漏本轮获准检索组，请复核原分发范围')
    check(all(isinstance(data.get(k),list) for k in FIELDS)
          and _guard_path(folder/'栏目任务.json').is_file(),'缺少批次数据或栏目任务')
    state=folder/'续查'
    proof=_guard_path(state/'团队查重.json')
    if proof.exists():
        old=read(proof)
        check(old['领取记录'] in heads and old['范围号']==scope and old['任务号']==job['任务号']
              and all(old[k]==binding[k] for k in ('节点','目标')),'旧工作副本来自其他任务、节点或轮次')
    _guard_path(state/'任务进度.json')
    frozen,last=check_baseline(folder,plan)
    if pinned:
        check(scope==expect_scope and last.get('快照号')==expect_snapshot,'旧批范围号或快照号不符')
    migrating=not prior and not proof.exists() and folder!=default
    if migrating:
        grant=_batch_log(folder,binding,heads)
        check(grant or (grant is None and pinned and _batch_named(folder,job) and job['轮次']=='1'),
              '缺本轮原始开工记录，禁止混用任务或轮次')
        check(last,'缺失原任务进度，禁止空批次覆盖')
        _batch_history(folder,job,plan,last,audit(plan,data,folder),frozen,strict_source=True)
    visits=last.get('尝试记录',{})
    marks={_fp([key,item]) for key,items in visits.items() for item in items}
    marks.update(_fp([key,val]) for key,val in last.get('栏目基线',{}).items())
    if last:marks.add('journal')
    if prior:
        check(set(json.loads(prior[2]))<=marks,'原有断点历史丢失或被改写，禁止重置')
    check(not con.execute('SELECT 1 FROM checkpoints WHERE path=? AND slot<>?',(path,slot)).fetchone(),
          '该批次已用于另一任务或轮次')
    if requested:
        # Recompute the two derived queues after a torn write. Keep the durable visit journal.
        for name in ('待办队列.json','异常记录.json'):_guard_path(state/name)
        report=audit(plan,data,folder)
        last=next_batch(folder,plan,data,report)
        frozen,_=check_baseline(folder,plan)
        marks.add('journal')
        marks.update(_fp([key,val]) for key,val in frozen.items())
        queue=read(state/'待办队列.json')['可执行']
        own=[item for item in queue if item.get('地区',job['地区'])==job['地区']]
        own.sort(key=lambda item:'断点' not in item)
        last['本批']=own[:8]
    # A speculative empty default must not claim the slot before explicit registration.
    if not (requested or prior or proof.exists() or migrating) and _batch_blank(folder):
        return {'断点状态':'未登记','批次目录':str(folder),'范围号':scope}
    con.execute('INSERT OR REPLACE INTO checkpoints VALUES(?,?,?,?)',(slot,path,scope,json.dumps(sorted(marks))))
    return {'断点状态':'已登记' if requested else '复用原批次','批次目录':str(folder),'范围号':scope,
            '已留尝试数':sum(len(items) for items in visits.values()),
            **{k:last[k] for k in ('快照号','可执行数','受限待核数','下一动作','本批') if k in last}}


def _segment_end(con,scope,run,head):
    row=con.execute('SELECT until_at FROM member_segments WHERE scope=? AND lease=? AND head=?',
                    (scope,run,head)).fetchone()
    return row[0] if row else None


def _collab_run_guard(a,folder,node,job,rows):
    """Fence a process waking up with its old polling window, even before lease expiry."""
    from contextlib import closing
    import sqlite3
    root,_=_collab_home()
    run=getattr(a,'auto_run',None)
    bound=_guard_path(root/('table-'+_fp(a.table_id)+'.json'))
    if not run and not bound.exists():return
    try:
        with closing(_auto_journal(root,None)) as con,con:
            saved=con.execute('SELECT slot FROM checkpoints WHERE path=?',(os.path.normcase(str(folder)),)).fetchone()
            ident=read(bound)
            _board_check(Path(ident['工作空间'])==a.workspace.resolve(),'工作空间不匹配')
            scope=_auto_scope(ident)
            slot=_fp([scope,job['任务号'],job['轮次']])
            current=con.execute('SELECT lease,until_at FROM runs WHERE scope=?',(scope,)).fetchone()
            grant=con.execute('SELECT lease,head FROM grants WHERE scope=?',(scope,)).fetchone()
            client_end=_ops_limit(con,scope,run)
            _board_check(client_end is None or client_end>_board_time().timestamp(),'客户端实际窗口已结束')
            _board_check(grant==(run,job['记录号']) and ident['节点']==node and ident['表标识']==a.table_id and saved==(slot,)
                         and current and run==current[0] and current[1]>_board_time().timestamp(),
                         '旧巡检窗口、错误批次或缺少 --auto-run，须重读总表后续做')
            end=_segment_end(con,scope,run,job['记录号'])
            _board_check(end is None or end>_board_time().timestamp(),'本段已结束，请重新回读总表并申请续期')
            checkpoint=_checkpoint(con,ident,rows,job)
            inbox=_guard_path(root/('inbox-'+_fp(a.table_id)+'.json'))
            _solo_guard(con,{**ident,'多人协作':bool(ident.get('收件目录标识') or inbox.exists())},job,rows,checkpoint,a)
    except sqlite3.Error as exc:
        raise ValueError('无法核实本机巡检窗口') from exc


def _auto_export(root,binding,row):
    p=_guard_path(root/_auto_name(row))
    obj=_auto_packet(binding,row)
    if not p.exists():write(p,obj)
    if read(p)!=obj:raise ValueError('本机待投递内容已被更改')
    return {'动作':row['动作'],'类型':row['类型'],'记录号':row['记录号'],'文件':str(p),
            '摘要值':hashlib.sha256(p.read_bytes()).hexdigest()}


def _auto_cycle_lease(progress,job,now,local_end,client_end):
    """Conserve renewals on the owner node only. This decision cannot mint a grant."""
    seconds=now.timestamp()
    command=(_board_deadline(progress['指令截止'])-now).total_seconds()
    lease=(_board_deadline(job['期限'])-now).total_seconds()
    recovery=progress['待核原票']
    # Reserve one 25-minute segment plus two minutes for confirmation. A new task
    # head cannot extend the approved collection interval or the real client limit.
    threshold=1500+120
    window=local_end-seconds
    if client_end is not None:
        window=min(window,client_end-seconds)
        threshold=min(threshold,int(client_end-seconds)-1)
    if not recovery:threshold=min(threshold,int(command)-1)
    stop=''
    if not progress['有本轮动作']:stop=progress['状态']
    elif window<=120:stop='有效窗口不足，先收尾'
    elif not recovery and command<=120:stop='指令余时不足，保留断点并收尾'
    advice=('本轮不续期' if stop else '等待恢复确认' if lease<=0 else
            '等待续期确认' if lease<=threshold else '沿用当前任务头')
    return dict(建议=advice,停止原因=stop,任务余秒=max(0,int(lease)),指令余秒=max(0,int(command)),
                续期阈值秒=max(0,int(threshold)),待核原票=recovery,允许直接写表=False)


def _auto_work(a,binding,rows,state,root,con):
    import secrets
    scope=_auto_scope(binding)
    table=binding['表标识']
    now=_board_time()
    epoch=int(now.timestamp())
    active=con.execute('SELECT lease,until_at FROM runs WHERE scope=?',(scope,)).fetchone()
    safe=bool(a.run and active and active[0]==a.run and active[1]>epoch)
    if getattr(a,'budget',None):
        _board_check(a.action in ('heartbeat','resume','finish'),'客户端截止仅用于心跳、续做和结束核对')
        if safe:_ops_budget(con,scope,a.run,a.budget)
    if a.action=='sweep':
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='last_finished'").fetchone():
            marker=con.execute('SELECT lease FROM last_finished WHERE scope=?',(scope,)).fetchone()
        else:marker=None
        latest=con.execute('SELECT lease FROM finished_runs WHERE scope=? AND closed_at=(SELECT MAX(closed_at) FROM finished_runs WHERE scope=?)',(scope,scope)).fetchall()
        last=marker if marker in latest else latest[0] if len(latest)==1 else None
        _board_check(not active and last==(a.run,) and (binding['角色']!='负责人' or not writer_pending(binding))
                     and not _auto_pending(con,scope),'仅在最近一轮已结束且无在途或其他巡检时核对异常')
        return {'状态':'仅核对原异常包','允许开工':False,'异常待回读包数':0,'总表已更改':False}
    if a.action=='finish':
        receipt=con.execute('SELECT closed_at,reason FROM finished_runs WHERE scope=? AND lease=?',
                            (scope,a.run)).fetchone()
        if receipt:
            return {'状态':'已结束本机本轮','运行号':a.run,'已结束':True,'重复结束':True,
                    '结束时间戳':receipt[0],'原暂停原因':receipt[1],'总表已更改':False}
        _board_check(safe,'本轮已失效，不能结束其他轮次')
        clock=_ops_clock(con,scope,a.run,state,binding,active[1],now)
        grant=con.execute('SELECT head FROM grants WHERE scope=? AND lease=?',(scope,a.run)).fetchone()
        if grant and not _auto_pending(con,scope):
            for job in state['现状'].values():
                if job['记录号']!=grant[0] or job['地区']=='统筹':continue
                slot=_fp([scope,job['任务号'],job['轮次']])
                saved=con.execute('SELECT path FROM checkpoints WHERE slot=?',(slot,)).fetchone()
                if not saved:break
                folder=Path(saved[0])
                try:
                    _batch_path(Path(binding['工作空间']),folder)
                    queue=read(_guard_path(folder/'续查'/'待办队列.json'))
                    remaining=sum(t.get('地区',job['地区'])==job['地区'] for t in queue['可执行'])
                except (ValueError,TypeError,OSError,KeyError,AttributeError):break
                active_order=_order_current(state,job)
                if active_order and active_order['结果'] in ('批量归档','连续采集'):
                    flags=_solo_limit(binding,state,job,folder,active_order)
                    remaining=len(flags['待逐件核对'])
                    if active_order['结果']=='连续采集':
                        tick=_cycle_window(con,binding,job,folder,active_order,a.run,flags,state)
                        remaining=int(tick['有本轮动作'])
                if remaining and a.pause_reason in (None,'','窗口不足') and not clock['窗口不足']:
                    return {'状态':'仍有可执行项，先续查或说明暂停原因','运行号':a.run,
                            '已结束':False,'允许开工':False,'本区可执行数':remaining,'总表已更改':False,'窗口核对':clock}
                break
        if a.pause_reason=='窗口不足' and not clock['窗口不足']:
            return {'状态':'窗口仍充足，核实实际暂停原因','运行号':a.run,'已结束':False,
                    '允许开工':False,'总表已更改':False,'窗口核对':clock}
        con.execute('INSERT INTO finished_runs VALUES(?,?,?,?)',(scope,a.run,epoch,a.pause_reason or ''))
        con.execute('CREATE TABLE IF NOT EXISTS last_finished(scope TEXT PRIMARY KEY,lease TEXT)')
        con.execute('INSERT OR REPLACE INTO last_finished VALUES(?,?)',(scope,a.run))
        con.execute('DELETE FROM grants WHERE scope=? AND lease=?',(scope,a.run))
        con.execute('DELETE FROM runs WHERE scope=? AND lease=?',(scope,a.run))
        return {'状态':'已结束本机本轮','运行号':a.run,'已结束':True,'重复结束':False,
                '结束时间戳':epoch,'窗口核对':clock,'原暂停原因':a.pause_reason or '','总表已更改':False}
    client_end=_ops_limit(con,scope,a.run) if safe else None
    if safe and a.action=='queue' and a.event in ('submit','block','hint'):
        _board_check(not _ops_clock(con,scope,a.run,state,binding,active[1],now)['窗口不足'],'仅余收尾窗口，暂缓新提交')
    if client_end is not None and a.action in ('heartbeat','resume','queue') and client_end<=epoch:
        return {'状态':'客户端实际窗口已结束，请收尾','运行号':a.run,'允许开工':False}
    if a.action=='heartbeat':
        _board_check(safe,'本机执行窗口已过期')
        con.execute('UPDATE runs SET until_at=? WHERE scope=?',(epoch+1500,scope))
        return {'状态':'本机已续期','截止秒':epoch+1500}
    if a.action=='tick' and active and active[1]>epoch:
        return {'状态':'本机已有巡查在执行','允许开工':False}
    if a.action in ('queue','resume','checkpoint','issue'):_board_check(safe,'仅本机有效执行轮可提交')
    if a.action=='tick':
        run=secrets.token_hex(16)
        _board_check(not con.execute('SELECT 1 FROM finished_runs WHERE scope=? AND lease=?',(scope,run)).fetchone()
                     and (not active or active[0]!=run),'本机运行号冲突，请重新巡检')
        try:
            admission=_pilot_admit(a,con,binding,state,run,now)
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError,IndexError,OSError,RecursionError):
            admission=dict(跳过试点=True,状态='试点计划、身份、运行记录或用量未核，保留原状')
        if admission.get('跳过试点'):
            return {**admission,'允许开工':False,'总表已更改':False,'允许上传':False,'允许自动验收':False}
        con.execute('INSERT OR REPLACE INTO runs VALUES (?,?,?)',(scope,run,epoch+1500))
    else:run=a.run
    if a.action in ('tick','resume'):
        con.execute('DELETE FROM grants WHERE scope=?',(scope,))
    summary={'运行号':run,'角色':binding['角色'],'成员名':binding['成员名'],'允许开工':False}
    if a.action=='tick':summary.update(admission)
    if a.action=='issue':
        _board_current(state,binding['节点'],a.task,a.head)
        return {**summary,'状态':'异常已留存，等待总表回读','任务':state['现状'][a.task]}
    view=_board_scope(state,binding['节点'])
    local=binding['角色']=='负责人'
    if local:
        writing=writer_pending(binding)
        summary.update(在途记录号=writing,待评判数=len(view['待本人评判']),到期任务=view['到期待确认'],
                       禁止自动评判=True,核对收件=bool(binding['收件目录标识']),本机直接回写=True)
        if writing:
            summary['在途回读']='已在尾行，核实表区后确认' if rows[-1]['记录号']==writing else '复查原请求与远端，禁止重发'
            source=_guard_path(root/('policy-'+writing+'.txt'))
            if source.is_file():summary['本机在途文件']=str(source)
            return {**summary,'状态':'先核实在途写入，禁止再次发起'}
    owned=[t for t in view['最新任务'] if t['执行端']==view['本机'] and t['状态']=='执行中']
    if len(owned)>1:
        return {**summary,'状态':'本人多项执行中，暂停并核对分配','冲突任务':[t['任务号'] for t in owned]}
    primary=owned[0] if owned else next(iter(view['可领取']),None)
    order=_order_current(state,primary)
    if order:summary['当前指令']=order
    if order and order['结果']=='连续采集' and a.action=='queue':
        _board_check(a.event=='index','连续采集仅可回填已核原件，续期由巡检按需处理')
    if order and order['结果']=='暂停采集' and (a.action in ('tick','resume','checkpoint') or
             a.action=='queue' and a.event!='index'):
        return {**summary,'状态':'负责人已暂停本任务，保留旧票及待办，先核实回执','任务':primary}
    summary['失效待核']=[]
    confirmed=set()
    pending=[];seen={r['记录号']:r for r in rows}
    for event in _auto_pending(con,scope):
        key=event['记录号']
        if key in seen:
            _board_check(seen[key]==event,'回读内容冲突')
            if event['类型']=='任务' and event['动作'] in ('领取','续期','恢复'):
                confirmed.add(key)
            con.execute('DELETE FROM outbox WHERE scope=? AND rid=?',(scope,key))
            continue
        job=state['现状'].get(event['任务号'])
        expired=(event['期限'] and _board_deadline(event['期限'])<=now)
        stale=(job and ((event['类型']=='任务' and event['上一记录']!=job['记录号']) or
                        (event['类型'] in ('原件','线索') and json.loads(event['数据'])['领取记录']!=job['记录号']) or
                        (job['状态']=='执行中' and _board_deadline(job['期限'])<=now
                         and event['动作']!='恢复')))
        if event['类型']=='线索':
            stale=stale or any(x['结果']==event['结果'] for x in state['线索'])
        if event['类型']=='原件':
            latest=state['索引头'].get(event['结果'])
            stale=stale or bool(latest and latest['记录号']!=event['上一记录'])
        if expired or stale:
            con.execute('INSERT OR IGNORE INTO retired SELECT * FROM outbox WHERE scope=? AND rid=?',(scope,key))
            con.execute('DELETE FROM outbox WHERE scope=? AND rid=?',(scope,key))
            summary['失效待核'].append(key)
            continue
        _auto_move(binding,rows,event,uid_hash=binding['用户摘要'],local=local)
        pending.append(event)
    def emit(row=None,reason='等待总表确认'):
        if row:
            _auto_move(binding,rows,row,uid_hash=binding['用户摘要'],local=local)
            con.execute('INSERT INTO outbox VALUES(?,?,?)',(scope,row['记录号'],json.dumps(row,ensure_ascii=False)))
            pending.append(row)
        if not local and pending:
            con.execute('DELETE FROM grants WHERE scope=?',(scope,))
        return {**summary,'状态':reason,'待投递或核对':[_auto_export(root,binding,r) for r in pending],
                '新生成':row['记录号'] if row else None,'收件目录标识':binding['收件目录标识']}
    if a.action=='checkpoint':
        job=_board_current(state,binding['节点'],a.task,a.head)
        _board_check(not pending and a.folder and job['地区']!='统筹','先核对待投递记录，指定采集批次目录')
        return {**summary,**_checkpoint(con,binding,rows,job,a.folder,a.expect_scope,a.expect_snapshot),'状态':'断点已核对，重新检查执行权'}
    if a.action in ('tick','resume'):
        if pending:
            return emit()
        if not view['本机']:return emit(_auto_join(binding),'等待登记')
        if not owned:
            if not view['可领取']:return {**summary,'状态':'无分配，结束本轮'}
            return emit(_auto_make(a,binding,view['可领取'][0],'claim'),'等待领取确认')
        job=owned[0]
        renew_at=3900
        if job['地区']!='统筹':
            try:
                summary.update(_checkpoint(con,binding,rows,job))
                if summary.get('批次目录') and summary.get('快照号'):
                    limits=_solo_limit(binding,state,job,Path(summary['批次目录']),order)
                    summary.update(limits)
                    if limits.get('连续采集'):
                        progress=_cycle_window(con,binding,job,Path(summary['批次目录']),order,run,limits,state,begin=True)
                        summary['本轮调度']=progress
                        # Recheck after scanning the local batch. Seconds spent reading it
                        # must not count towards a new authorization or a board renewal.
                        local_end=epoch+1500 if a.action=='tick' else active[1]
                        now=_board_time()
                        epoch=int(now.timestamp())
                        lease=_auto_cycle_lease(progress,job,now,local_end,client_end)
                        summary['续期判断']=lease
                        if lease['停止原因']:
                            return {**summary,'状态':lease['停止原因'],'任务':job}
                        renew_at=lease['续期阈值秒']
                    elif limits.get('批量归档') and not limits['待逐件核对']:
                        return {**summary,'状态':'本清单无待办，核对批量报告，禁止扩采','任务':job}
                    if a.action=='tick' and limits.get('限定政策键'):
                        prior=state['索引头'].get(limits['限定政策键'])
                        if prior and json.loads(prior['数据'])['文件']['摘要值']==limits['限定原件摘要']:
                            return {**summary,'状态':'指定主件已登记，历史缺证仍在，等待补查指令','任务':job}
                    if limits.get('阻塞'):
                        return {**summary,'状态':limits['阻塞'],'任务':job}
            except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
                return {**summary,'状态':'断点异常，保留原件并暂停本任务','原因':str(exc)}
        if order and order['结果'] in ('批量归档','连续采集') and not summary.get('批量归档'):
            return {**summary,'状态':'原批次或清单待核，禁止开始','任务':job}
        if _board_deadline(job['期限'])<=now:
            return emit(_board_recovery(job,binding['节点'],now),'等待恢复确认')
        left=(_board_deadline(job['期限'])-now).total_seconds()
        if left<=renew_at:
            # A collector may first see every owner acknowledgement an hour late.
            # Permit one bounded segment on that exact head, never on a pending request.
            head=job['记录号']
            end=_segment_end(con,scope,run,head)
            if not local and head in confirmed and left>1500 and end is None:
                end=epoch+min(600,int(left)-1500)
                con.execute('INSERT OR REPLACE INTO member_segments VALUES(?,?,?,?)',(scope,run,head,end))
            if local or left<=1500 or end is None or end<=epoch:
                return emit(_auto_make(a,binding,job,'renew'),'等待续期确认')
            summary.update(本段截止=datetime.fromtimestamp(end,now.tzinfo).isoformat(),本段结束前申请续期=True)
        if summary.get('断点状态')=='待核旧批次':
            return {**summary,'状态':'待核旧批次，禁止另建','任务':job}
        if order:
            con.execute('CREATE TABLE IF NOT EXISTS order_seen(scope TEXT PRIMARY KEY,lease TEXT,head TEXT,command TEXT)')
            con.execute('INSERT OR REPLACE INTO order_seen VALUES(?,?,?,?)',(scope,run,job['记录号'],order['记录号']))
        con.execute('INSERT OR REPLACE INTO grants VALUES(?,?,?)',(scope,run,job['记录号']))
        return {**summary,'状态':'续做本人任务','允许开工':True,'任务':job,
                '待核线索':[x for x in view['待查线索'] if x['地区']==job['地区']]}
    _board_check(a.action=='queue' and a.event in ('index','hint','submit','block','renew'),'未知成员操作')
    job=_board_current(state,binding['节点'],a.task,a.head)
    if pending and (a.event not in ('index','hint') or any(r['类型']=='任务' for r in pending)):
        return emit()
    if not local and a.event!='renew':
        end=_segment_end(con,scope,run,job['记录号'])
        _board_check(end is None or end>epoch,'本段已结束，请重新回读总表并申请续期')
    if job['地区']!='统筹' and a.event!='renew':
        checkpoint=_checkpoint(con,binding,rows,job)
        _board_check(checkpoint['断点状态']!='待核旧批次','须先核验并绑定历史进度')
        if order and order['结果'] in ('批量归档','连续采集'):
            _board_check(checkpoint.get('批次目录') and checkpoint.get('快照号'),'没有有效断点')
            _intake_live(con,binding,job,order,a.run)
        if '批次目录' in checkpoint and checkpoint.get('快照号'):
            folder=Path(checkpoint['批次目录'])
            limits=_solo_limit(binding,state,job,folder,order)
            if limits.get('批量归档'):
                _intake_index(folder,binding,job,order,a,limits)
            elif limits.get('历史缺证数') and a.event!='block':
                _board_check(not limits.get('阻塞'),'历史缺证，须先复核，禁止提交')
                _solo_index_proof(folder,job,a,limits)
        if a.event in ('submit','block') and '批次目录' in checkpoint:
            plan=_auto_observation(Path(checkpoint['批次目录'])/'续查'/'团队查重.json')
            _board_check(plan.get('领取记录')==job['记录号'] and plan.get('迁移头','')==state['迁移头'] and plan.get('上传恢复')==[]
                         and plan.get('未入索引')==[],'须先重读团队目录、核销上传和回读索引')
    proposal=_auto_make(a,binding,job,a.event)
    if proposal is None:return emit(reason='总表已有该项')
    if any(r['类型']==proposal['类型'] and r['结果']==proposal['结果'] for r in pending):
        return emit()
    return emit(proposal,'等待差量确认')


def auto_run(a):
    import sqlite3
    from contextlib import closing
    if a.action in ('bind','plan','reconcile','scheduled'):return auto_binding(a)
    binding=auto_verified(a)
    root,node=_collab_home()
    _board_check(binding['节点']==node,'当前设备与已绑定设备不符')
    rows=board_read(a.sheet)
    _board_check(hashlib.sha256(a.sheet.read_bytes()).hexdigest()==read(a.facts)['总表摘要'],'总表快照已被替换')
    state=_board_state(rows,binding['表标识'])
    _board_remember(binding['表标识'],rows)
    try:
        if a.action in ('prepare','confirm','resolve'):
            result=_auto_coordinator(a,binding,rows)
            if (a.action=='confirm' and result.get('允许写入') is False and rows
                    and rows[-1]['类型']=='异常' and rows[-1]['记录号']==result.get('记录号')
                    and rows[-1]['操作端']==binding['成员名'] and state['人员'].get(binding['成员名'])==node):
                # The writer has committed. A local failure must never invite a second remote append.
                try:
                    with closing(_auto_journal(root,binding)) as con,con:
                        removed=_issue_ack(con,binding,rows[-1])
                        remaining=con.execute('SELECT count(*) FROM issue_outbox WHERE scope=?',
                                              (_auto_scope(binding),)).fetchone()[0]
                    result.update(异常已核销包数=removed,异常待回读包数=remaining)
                except (ValueError,TypeError,KeyError,OSError,sqlite3.Error,RecursionError):
                    result['异常同步提醒']='写入已确认，本机异常包待核，下轮按原记录核对，禁止重写总表'
            return result
        with closing(_auto_journal(root,binding)) as con, con:
            result=_auto_work(a,binding,rows,state,root,con)
            if result.get('重复结束') or result.get('跳过试点'):return result
            _ops_enrich(a,binding,state,con,result)
            if a.action=='tick' and result.get('运行号'):
                # Anchor the exact tick input in the lease transaction, before any later client edits.
                try:
                    data=_stable_baseline(a,binding,rows,result['运行号'])
                    con.execute('CREATE TABLE IF NOT EXISTS run_reports(scope TEXT,lease TEXT,digest TEXT,PRIMARY KEY(scope,lease))')
                    con.execute('INSERT INTO run_reports VALUES(?,?,?)',(_auto_scope(binding),result['运行号'],_fp(data)))
                    a.report_baseline=data
                except (ValueError,TypeError,KeyError,AttributeError,OSError,RecursionError,sqlite3.Error):
                    result['报告提醒']='未取得本轮报告基线，禁止推算本轮新增行'
            if (result.get('允许开工') or a.action=='checkpoint') and not result.get('仅限指定操作'):
                job=result.get('任务') or state['现状'].get(a.task,{})
                if job.get('地区') and job['地区']!='统筹':
                    try:
                        card=_supply_history([r for r in rows if r['任务号']==job['任务号']]).get(job['任务号'])
                        if card:
                            result['排程范围']=card
                            if result.get('建议批次目录'):result['建批指引']='仅在无旧断点且允许开工时运行 supply open，使用建议批次目录'
                        groups=card['检索组'] if card else ['通用','X1','X2']
                        if result.get('批次目录'):
                            lines=read(_guard_path(Path(result['批次目录'])/'plan.json'))['地区与检索组']
                            groups=[x['检索组'] for x in lines if x['地区']==job['地区']] or groups
                        result['检索导航']=_guide_plan(state,job['地区'],groups)
                        automatic=None
                        inputs=list(getattr(a,'feedback',None) or [])
                        if a.action in ('tick','resume','checkpoint') and result.get('批次目录') and result.get('快照号'):
                            automatic=_collect_patrol(a.action,root,binding,job,result)
                            if automatic:inputs.append(automatic)
                        if inputs:
                            result['检索导航']=_depot_routes(result['检索导航'],state,inputs)
                            if result.get('采集复盘'):result['采集复盘']['反馈已加载']=bool(automatic)
                    except (ValueError,TypeError,AttributeError,KeyError,OSError,RecursionError):
                        result['导航提醒']='未生成检索路线，按原计划逐项核查并记录异常'
            if result.get('批次目录') and a.action in ('tick','resume','checkpoint'):
                try:
                    journal=_guard_path(Path(result['批次目录'])/'续查'/'团队查重.json')
                    hints=read(journal).get('网页转换核对',[]) if journal.exists() else []
                    if hints:
                        result['上轮网页待核']=[x['建议代码'] for x in hints]
                        result['归档提醒']='先刷新 collab plan 后逐件核对原上传回执和派生网页，核清前保留旧票，禁止移动或重传'
                except (OSError,KeyError,ValueError,TypeError,AttributeError):
                    result['归档提醒']='查重历史异常，重读实物前禁止上传'
            if (result.get('批次目录') and result.get('快照号') and a.action in ('tick','resume','checkpoint')
                    and not _pilot_is(result.get('当前指令'))):
                try:
                    where=Path(result['批次目录'])
                    task=result.get('任务') or state['现状'].get(a.task,{})
                    if task.get('执行端')==binding['成员名'] and task['状态']=='执行中':
                        result['资料入库']=_depot_local(where,read(_guard_path(where/'plan.json')),
                            read(_guard_path(where/'results.json')),task['地区'],state)
                except (OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError):
                    result['入库诊断提示']='只读候选核对失败，保留原状并核实'
            if a.action in ('tick','resume','checkpoint','issue','finish','sweep') and result.get('状态')!='本机已有巡查在执行':
                try:
                    result=_issue_sync(a,binding,rows,state,root,con,result)
                    if a.action in ('tick','resume'):
                        result['协作步骤']=_solo_next(state,result)
                    return result
                except (ValueError,TypeError,AttributeError,KeyError,OSError,sqlite3.Error,RecursionError):
                    if a.action=='issue':raise
                    result['异常同步提醒']='部分异常未完成归集，保留本机记录，核实后补报'
            return result
    except sqlite3.Error as exc:
        raise ValueError('巡查状态被占用或不完整，请保留待办') from exc


def auto_parser(sub):
    p=sub.add_parser('auto')
    p.add_argument('--feedback',type=Path,action='append',default=[])
    p.add_argument('action',choices='bind plan reconcile scheduled tick resume finish sweep heartbeat checkpoint issue queue prepare confirm resolve'.split())
    for key in ('sheet','facts','workspace'):p.add_argument('--'+key,type=Path,required=True)
    for key in ('schedule','window','packet','origin','delta','data','folder','old-snapshot','snapshot','preflight','history'):p.add_argument('--'+key,type=Path)
    for key in ('table-id','space-id','folder-id','tab-id','initial-id','task','head','run','result','evidence','expect-scope','expect-snapshot'):
        p.add_argument('--'+key)
    p.add_argument('--budget',type=Path)
    p.add_argument('--usage',type=Path)
    p.add_argument('--pilot',action='store_true')
    p.add_argument('--pause-reason',choices='窗口不足 客户端限制 等待回执 网络异常 权限异常 证据冲突 网页转换待核 用户暂停'.split())
    p.add_argument('--cadence',choices=('native','hourly','staggered'))
    p.add_argument('--event',choices=('index','hint','submit','block','renew'))
    for key in ('stopped','human'):p.add_argument('--'+key,action='store_true')



# Read-only operator checks never open a write journal, take a lease or record an incident.
def _checkup_parser(sub):
    p=sub.add_parser('checkup',help='离线自检、未登记接入检查或已绑定端只读联调')
    group=p.add_mutually_exclusive_group()
    group.add_argument('--offline',action='store_true')
    group.add_argument('--guest',action='store_true')
    for name in ('workspace','facts','sheet','schedule','history','preflight','previous','report-out'):
        p.add_argument('--'+name,type=Path)
    for name in ('space-id','folder-id','table-id','tab-id','initial-id','task'):
        p.add_argument('--'+name)
    p.add_argument('--cadence',choices=['native','hourly','staggered'],default='hourly')


def _checkup_offline():
    import subprocess
    with tempfile.TemporaryDirectory() as d:
        commands=[('区划','catalog','verify'),('页面和附件','pagecheck','--selftest'),
                  ('商机','opportunity','--selftest'),('项目关联','opportunity','linkage-demo','--out',str(Path(d)/'demo'))]
        checks={}
        for name,*args in commands:
            try:
                res=subprocess.run([sys.executable,'-IB','-X','utf8',str(Path(__file__).resolve()),*args],
                                   cwd=d,capture_output=True,timeout=90)
                _board_check(res.returncode==0 and isinstance(json.loads(res.stdout),dict),'自检未通过')
                if name=='项目关联':
                    for f in ('项目链.csv','存量跟踪.csv','关联缺口.csv'):
                        _board_check((Path(d)/'demo'/f).stat().st_size>3,'缺少输出')
                checks[name]='通过'
            except (subprocess.TimeoutExpired,OSError,ValueError):
                checks[name]='失败，单独运行该项诊断'
        return dict(检查=checks,离线通过=all(x=='通过' for x in checks.values()),已连接客户端=False,
                    说明='虚构数据与本地底册。未核实在线绑定、实际定时执行、现场附件或政策覆盖。')


def _checkup_db(root,name,callback):
    # Refuse journals and changing source files. Never create SQLite helper files in the live state.
    import sqlite3
    from contextlib import closing
    db=root/name
    def stamp():
        _board_check(not any(_guard_path(Path(str(db)+x)).exists() for x in ('-journal','-wal','-shm')),
                     '本机有事务，稍后重读')
        s=_guard_path(db).stat()
        return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns
    before=stamp()
    try:
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro&immutable=1',uri=True,timeout=0)) as con:
            con.execute('PRAGMA trusted_schema=OFF')
            con.execute('PRAGMA query_only=ON')
            result=callback(con)
    except sqlite3.Error as e:
        raise ValueError('本机记录暂不可核对') from e
    _board_check(stamp()==before,'本机有并行进展，稍后重读')
    return result



def _depot_routes(info,state,feedback):
    day=_board_time().date()
    rows,counts=_learn_merge(_learn_files(feedback),day)
    nav={**_learn_adjust(info,state,_learn_index(rows,day),day),'反馈统计':counts}
    return _transfer_ready(nav,state,rows,day)

def _checkup_schedule_diff(data,ident,cadence):
    """Generate expectations only from the original binding. Never export prompt text or identifiers."""
    expected=_schedule_result(argparse.Namespace(action='plan',cadence=cadence),ident)
    plans=expected.get('计划',[expected])
    jobs=data.get('任务')
    complete=data.get('清单完整') is True and isinstance(jobs,list)
    diffs=[]
    comparable=True
    for i,want in enumerate(plans,1):
        found=[j for j in jobs if isinstance(j,dict) and j.get('名称')==want['名称']] if isinstance(jobs,list) else []
        if len(found)!=1:
            diffs.append(dict(计划序号=i,字段='计划缺失或重名'))
            comparable=False
            continue
        for field in ('工作空间','类型','周期分钟','分钟锚点','启用','提示词'):
            if field not in want:continue
            actual=found[0].get(field)
            target=want[field]
            if type(actual) is type(target) and actual==target:continue
            diff=dict(计划序号=i,字段=field)
            if field=='提示词':
                if isinstance(actual,str):
                    pos=next((j for j,(x,y) in enumerate(zip(target,actual),1) if x!=y),min(len(target),len(actual))+1)
                    diff.update(首个差异位置=pos,实读字数=len(actual),预期字数=len(target),
                                实读摘要=hashlib.sha256(actual.encode()).hexdigest(),
                                预期摘要=hashlib.sha256(target.encode()).hexdigest())
                else:comparable=False
            diffs.append(diff)
    return dict(清单完整=complete,已核实=False,差异列表=diffs,
                提示词逐字一致=not any(d['字段']=='提示词' for d in diffs) if comparable else None)


def _checkup_run_kind(row):
    aliases={'scheduled':'定时','定时':'定时','missed':'补跑','补跑':'补跑','manual':'手动','手动':'手动'}
    kinds={aliases.get(row[k],'未知') for k in ('触发来源','runKind') if k in row}
    _board_check(len(kinds)<=1,'运行来源映射不符')
    return next(iter(kinds),'未知')


def _checkup_error_code(row,state):
    # Only exact structured client codes qualify. Never search a free-form error message.
    codes={row[k] for k in ('错误码','错误代码','errorCode','error_code') if row.get(k)}
    error=row.get('error')
    if isinstance(error,dict) and error.get('code'):codes.add(error['code'])
    allowed=('automation-rate-limited','restart_interrupted')
    if error in allowed:codes.add(error)
    _board_check(len(codes)<=1 and all(isinstance(c,str) for c in codes),'错误码冲突')
    code=next(iter(codes),'')
    _board_check(not code or state!='成功','成功记录与错误码冲突')
    return code if code in allowed else '其他' if code else '未提供'


def _checkup_streak(records,minutes):
    # Streaks apply only to observed scheduled launches, ordered by start time, not by completion.
    ordered=sorted(records,key=lambda x:x[0],reverse=True)
    _board_check(len({r[0] for r in ordered})==len(ordered),'定时开始时间重叠，无法确定顺序')
    failed=[r for r in ordered if r[1]=='失败']
    ok=[r for r in ordered if r[1]=='成功']
    limited=[r for r in failed if r[4]=='automation-rate-limited']
    nfail=len(list(itertools.takewhile(lambda r:r[1]=='失败',ordered)))
    nlimit=len(list(itertools.takewhile(lambda r:r[4]=='automation-rate-limited',ordered[:nfail])))
    long_gap=sum((x[0]-y[0]).total_seconds()>90*minutes for x,y in zip(ordered,ordered[1:])) if minutes else None
    out=dict(定时次数=len(ordered),定时成功次数=len(ok),定时失败次数=len(failed),定时限流次数=len(limited),
             连续定时失败次数=nfail,连续定时限流次数=nlimit,定时长间隔数=long_gap,
             定时同秒失败次数=sum(r[0].replace(microsecond=0)==r[3].replace(microsecond=0) for r in failed),
             定时零时长失败次数=sum(r[0]==r[3] for r in failed),
             最近定时成功开始=ok[0][0].isoformat() if ok else None,
             最近定时失败开始=failed[0][0].isoformat() if failed else None,
             最近定时限流开始=limited[0][0].isoformat() if limited else None)
    if not ordered:
        return dict(out,恢复提示='样本内无定时记录，请核对历史范围和客户端触发记录')
    start,state,_,finish,code=ordered[0]
    out.update(最近定时开始=start.isoformat(),最近定时状态=state,
               最近定时结束=finish.isoformat() if finish else None,最近定时错误码=code if state=='失败' else None)
    if nlimit:
        out['恢复提示']=('连续多次限流。' if nlimit>1 else '最近一次定时限流。')+(
            '保留原计划，核实客户端限额与恢复通知。勿频繁重试或增设计划。待下次正常定时启动后核实任务头、租期和断点。')
    elif state=='失败':
        out['恢复提示']=('客户端报告重启中断。' if code=='restart_interrupted' else '')+(
            '核实最近失败记录及未决写入。保留断点，下一次有效巡检先按原任务头核权。')
    elif state=='成功':
        out['恢复提示']='最近定时记录成功，另核技能执行、任务进展及总表回执'
    else:
        out['恢复提示']='请核实客户端终态及执行窗口，禁止抢占或重复触发'
    return out


def _checkup_history(path,plan):
    result={'已见定时触发':None,'已见定时成功':None,'说明':'本轮未提供运行记录'}
    if not path:return result
    data=_auto_observation(path)
    end=_board_deadline(data['读取时间'].replace('Z','+00:00'))
    now=_board_time()
    ids=plan['任务标识列表']
    records=data.get('运行记录')
    _board_check(isinstance(records,list) and len(records)<=10000 and
                 all(isinstance(r,dict) and r.get('任务标识') in ids for r in records),'运行记录来源不匹配')
    period=[_board_deadline(data[k].replace('Z','+00:00')) if k in data else None for k in ('统计开始','统计结束')]
    lo,hi=period
    _board_check((not lo or lo<=(hi or end)) and (not hi or hi<=end),'统计时间窗不符')
    seen=set()
    starts=[]
    triggered=[]
    kinds=Counter()
    for r in records:
        token=r.get('运行标识')
        _board_check(present(token) and token not in seen,'无运行标识或记录重复')
        seen.add(token)
        start=_board_deadline(r['开始时间'].replace('Z','+00:00'))
        _board_check((not lo or start>=lo) and start<=(hi or end) and start<=now,'运行时间超出统计范围')
        starts.append(start)
        kind=_checkup_run_kind(r)
        kinds[kind]+=1
        if kind!='定时':continue
        state=r.get('状态')
        _board_check(state in ('执行中','成功','失败','取消','未知'),'运行状态不明')
        if state in ('成功','失败') and r.get('success') is not None:
            _board_check(r['success'] is (state=='成功'),'原始运行状态与映射矛盾')
        finish=None
        if state in ('成功','失败','取消') or r.get('结束时间'):
            finish=_board_deadline(r['结束时间'].replace('Z','+00:00'))
            _board_check(start<=finish<=end and finish<=now and state!='执行中','运行结束时间不符')
        code=_checkup_error_code(r,state)
        triggered.append((start,state,r['任务标识'],finish,code))
    complete=bool(lo and hi and data.get('清单完整') is True and data.get('hasMore',False) is False
                  and data.get('分页完整',True) is True
                  and count(data.get('总条数')) and data['总条数']==len(records))
    result.update(已见定时触发=bool(triggered),已见定时成功=any(t[1]=='成功' for t in triggered),
                  手动次数=kinds['手动'],补跑次数=kinds['补跑'],来源不明次数=kinds['未知'],
                  有定时记录的计划数=len({t[2] for t in triggered}),预期计划数=len(ids),
                  历史范围完整=complete,统计开始=lo.isoformat() if lo else None,统计结束=hi.isoformat() if hi else None,
                  样本总数=len(records),读取时间=end.isoformat(),
                  最早记录开始=min(starts).isoformat() if starts else None,最晚记录开始=max(starts).isoformat() if starts else None,
                  范围说明='仅在所报时间窗内，清单声明完整且总条数一致' if complete else '范围或分页完整性未确认，只能按已提供记录统计',
                  说明='连续次数仅按样本内定时开始顺序。补跑、手动及来源不明均不计定时，运行成功不证明任务提交。')
    result.update(_checkup_streak(triggered,plan.get('周期分钟')))
    result['按计划']=[dict(计划序号=i,**_checkup_streak([r for r in triggered if r[2]==key],plan.get('单项周期分钟')))
                      for i,key in enumerate(ids,1)]
    _board_check(_auto_observation(path)==data,'历史快照变化')
    return result


def _checkup_pin(a,rows,obs):
    ids={k:getattr(a,attr) for k,attr in [('表标识','table_id'),('空间标识','space_id'),
                                         ('根目录标识','folder_id'),('子表标识','tab_id')]}
    _board_check(all(present(v) and v==obs.get(k) for k,v in ids.items())
                 and obs.get('类型')=='在线CSV' and obs.get('完整') is True and obs.get('可读') is True,
                 '请比对负责人提供的固定标识、权限与完整导出')
    state=_board_state(rows,a.table_id)
    base=state['配置']
    _board_check(base['目标']==obs.get('目标') and all(base.get(k)==v for k,v in ids.items() if k!='子表标识')
                 and base.get('子表标识',a.tab_id)==a.tab_id
                 and a.initial_id==next(r['记录号'] for r in rows if r['类型']=='配置'),'初始化记录或团队位置不符')
    drop=obs.get('收件目录标识')
    ok=present(drop) and drop!=a.folder_id and obs.get('收件目录唯一') is True and obs.get('收件目录')==base['目标']+'/协作收件'
    return dict(检查方式='仅检查接入条件',位置和初始化记录一致=True,唯一收件目录=ok,
                客户端报告可归档=obs.get('可归档') is True,客户端报告可投递=obs.get('可投递') is True,
                身份与登记='未核实，未绑定或登记任何身份',允许开工=False,允许直接写总表=False)


def _checkup_progress(con,binding,job,rows):
    scope=_auto_scope(binding)
    now=int(_board_time().timestamp())
    busy=bool(con.execute('SELECT 1 FROM runs WHERE scope=? AND until_at>?',(scope,now)).fetchone())
    detail={'执行窗口占用':busy,'待回读事件':con.execute('SELECT count(*) FROM outbox WHERE scope=?',(scope,)).fetchone()[0]}
    detail.update(异常待回读包数=None,窗口口径='本机租约占用与客户端运行状态分别核实')
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='issue_outbox'").fetchone():
        queued=dict(con.execute('SELECT rid,rowdata FROM issue_outbox WHERE scope=?',(scope,)))
        known={r['记录号']:r for r in rows}
        common=known.keys() & queued.keys()
        same=sum(known[k]==json.loads(queued[k]) for k in common)
        detail.update(异常待回读包数=len(queued),异常包总表已见数=len(common),异常包总表未见数=len(queued)-len(common),
                      异常包内容一致数=same,异常包同号冲突数=len(common)-same)
    if busy:
        detail['断点']='正在巡检，仅旁路读取，不核算变化中的批次'
        return detail
    if not job or job['执行端']!=binding['成员名'] or job['状态']!='执行中':
        detail['断点']='无本人在办任务或任务已换手，不读取其他批次'
        return detail
    slot=_fp([scope,job['任务号'],job['轮次']])
    saved=con.execute('SELECT path,scope,marks FROM checkpoints WHERE slot=?',(slot,)).fetchone()
    if not saved:
        detail['断点']='本机尚无此轮登记，保留原副本待核'
        return detail
    folder=Path(saved[0])
    _batch_path(Path(binding['工作空间']),folder)
    plan=read(_guard_path(folder/'plan.json'))
    results=read(_guard_path(folder/'results.json'))
    _board_check(saved[1]==plan['范围号']==results['范围号']==digest({k:v for k,v in plan.items() if k!='范围号'})
                 and any(x['地区']==job['地区'] for x in plan['地区与检索组']),'登记批次与任务地区不符')
    state=folder/'续查'
    for file in (folder/'栏目任务.json',state/'任务进度.json',state/'待办队列.json',state/'异常记录.json'):
        _board_check(_guard_path(file).is_file(),'断点文件不全')
    proof=_guard_path(state/'团队查重.json')
    if proof.exists():
        known=read(proof)
        heads={r['记录号'] for r in rows if r['类型']=='任务' and r['任务号']==job['任务号'] and r['轮次']==job['轮次']
               and r['状态']=='执行中' and r['执行端']==binding['成员名']}
        _board_check(known['领取记录'] in heads and known['范围号']==saved[1] and known['任务号']==job['任务号']
                     and all(known[k]==binding[k] for k in ('节点','目标')),'团队查重记录属于其他任务或设备')
    try:
        frozen,last=check_baseline(folder,plan)
    except (ValueError,OSError):
        detail.update(断点='未通过或正在变化，请核实原登记、断点三表及证据，禁止自动重建',
                     定位建议='先对静止副本运行 evidencecare inspect，核对缺失和摘要变化')
        return detail
    visits=last['尝试记录']
    marks={_fp([key,x]) for key,items in visits.items() for x in items}|{'journal'}
    marks.update(_fp([key,val]) for key,val in last.get('栏目基线',{}).items())
    _board_check(set(json.loads(saved[2]))<=marks,'断点历史不完整')
    report=audit(plan,results,folder)
    _board_check(last['快照号']==digest([report,frozen,visits]),'断点与本地结果未同步')
    gaps=_solo_attempts(folder) if visits else []
    if visits and not gaps:_batch_history(folder,job,plan,last,report,frozen)
    q=read(state/'待办队列.json');alerts=read(state/'异常记录.json')
    _board_check(all(o['快照号']==last['快照号'] and o['范围号']==saved[1] for o in (q,alerts))
                 and len(q['可执行'])==last['可执行数'] and len(q['受限待核'])==last['受限待核数']
                 and alerts.get('提示')==report['提示']
                 and Counter(x['编号'] for x in q['可执行']+q['受限待核'])==Counter(x['编号'] for x in report['待办']),
                 '待办、异常或快照不一致')
    detail.update(断点='已核登记范围与本地快照',快照摘要=last['快照号'][:10],已留尝试数=sum(map(len,visits.values())),
                  可执行数=last['可执行数'],受限待核数=last['受限待核数'])
    if gaps:
        detail.update(断点='未通过，历史尝试缺证，保留原件并核对',历史缺证数=len(gaps),
                      涉及检索组=sorted({g['编号'] for g in gaps}),
                      定位建议='evidencecare archive --preview，再核原字节。仅负责人单机可下达受限单件指令')
    try:
        board=_board_state(rows,binding['表标识'])
        detail['归档候选']=_depot_local(folder,plan,results,job['地区'],board,known if proof.exists() else None)
    except (OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError):
        detail['归档提示']='候选核查失败，保留原件并重新核验'
    return detail


def _checkup(a):
    if a.offline or a.guest:
        _board_check(not any(getattr(a,k,None) for k in ('report_out','previous','preflight')),'报告参数仅供已绑定端核对')
    if a.offline:
        _board_check(not any((a.sheet,a.facts,a.workspace,a.task,a.schedule,a.history)),'离线自检不读取团队或本机绑定信息')
        return _checkup_offline()
    _board_check(a.sheet and a.facts,'请提供本轮总表快照和回读事实')
    facts=_auto_observation(a.facts)
    sheet=_guard_path(a.sheet)
    rows=board_read(sheet)
    _board_check(facts.get('总表摘要')==hashlib.sha256(sheet.read_bytes()).hexdigest(),'本轮摘要与总表不符')
    if a.guest:
        _board_check(not any((a.task,a.schedule,a.history,a.workspace)),'未登记模式仅查位置与权限')
        return _checkup_pin(a,rows,facts)
    _board_check(a.workspace and (not a.history or a.schedule),'请指定已绑定工作空间，运行记录需配套计划清单')
    _board_check(not any((a.table_id,a.folder_id,a.space_id,a.tab_id,a.initial_id)),'已绑定端仅复用原绑定')
    ident=_auto_identity(a,inspect_only=True)
    root,node=_collab_home(readonly=True)
    _board_check(node==ident['节点'] and rows==board_read(sheet) and _auto_observation(a.facts)==facts,
                 '本机或总表快照已变化')
    state=_board_state(rows,ident['表标识'])
    tab=_fp(ident['表标识'])
    seen=_checkup_db(root,'boards.sqlite3',lambda con:{x[0] for x in con.execute('SELECT rid FROM known WHERE tab=?',(tab,))})
    _board_check(seen and seen<={r['记录号'] for r in rows},'缺历史基线或读取范围变小')
    own=[x for x in state['现状'].values() if x['执行端']==ident['成员名'] and x['状态']=='执行中']
    job=state['现状'].get(a.task) if a.task else own[0] if len(own)==1 else None
    _board_check(not job or ident['角色']=='负责人' or job['执行端']==ident['成员名'],'成员只核对分配给自己的任务')
    result=dict(检查方式='已绑定端只读比对',角色=ident['角色'],多人协作=ident['多人协作'],本人已登记=ident['已登记'],
                总表数据行=len(rows),总表含表头行数=len(rows)+1,总表摘要=facts['总表摘要'],待发布数=len(state['待发']),索引记录数=len(state['索引头']),
                本人在办数=len(own),任务状态=job['状态'] if job else '未匹配或需指定具体任务',
                总表已更改=False,允许开工=False,允许直接写总表=False,定时计划='未提供清单',运行记录='未核实')
    if job:
        order=_order_current(state,job)
        if order:result['当前指令']=dict(动作=order['结果'],对象=json.loads(order['数据'])['对象'],指令号前缀=order['记录号'][:10])
        result.update(任务头摘要=job['记录号'][:10],轮次=job['轮次'],本人任务=job['执行端']==ident['成员名'])
        if job['状态']=='执行中':
            result['租期']='已到期，须按原流程重新核权' if _board_deadline(job['期限'])<=_board_time() else '期限内'
    if (root/'automation.sqlite3').exists():
        try:
            result['本机巡检']=_checkup_db(root,'automation.sqlite3',lambda con:_checkup_progress(con,ident,job,rows))
        except (ValueError,TypeError,KeyError,AttributeError,IndexError,OSError,RecursionError):
            result['本机巡检']={'断点':'未通过或正在变化，请核实原登记、断点三表及证据，禁止自动重建'}
    else:result['本机巡检']={'断点':'本机无巡检日志'}
    if ident['角色']=='负责人' and (root/'board-writer.sqlite3').exists():
        def writer(con):
            prev=con.execute('SELECT size,content FROM baseline WHERE tab=?',(tab,)).fetchone()
            _board_check(not prev or (len(rows)>=prev[0] and _fp(rows[:prev[0]])==prev[1]),'历史顺序或内容不符')
            return con.execute("SELECT count(*) FROM attempts WHERE tab=? AND state='pending'",(tab,)).fetchone()[0]
        result['待确认写入数']=_checkup_db(root,'board-writer.sqlite3',writer)
    if a.schedule:
        original=None
        result['计划核对']={'已核实':False,'提示词逐字一致':None,'差异列表':[]}
        try:
            original=_auto_observation(a.schedule)
            result['计划核对']=_checkup_schedule_diff(original,ident,a.cadence)
            plan=_schedule_result(argparse.Namespace(action='scheduled',cadence=a.cadence,schedule=a.schedule),ident)
            _board_check(not result['计划核对']['差异列表'] and original==_auto_observation(a.schedule),'计划回读变化')
            result['计划核对']['已核实']=True
            result['定时计划']={k:plan[k] for k in ('状态','模式','周期分钟','下次运行时间')}
        except (ValueError,OSError,TypeError,AttributeError,KeyError,OverflowError,RecursionError):
            result['定时计划']='清单、启用、提示词、时间或周期不符。保留原计划，不自动补建'
            paused=_depot_paused(original,ident,a.cadence,result['计划核对']) if isinstance(original,dict) else None
            if paused and original==_auto_observation(a.schedule):
                result.update(计划暂停=True,定时计划='原计划已暂停，保留暂停，历史运行仅供回顾')
                if a.history:
                    try:result['运行记录']=_checkup_history(a.history,paused)
                    except (ValueError,OSError,TypeError,AttributeError,KeyError,OverflowError,RecursionError):
                        result['运行记录']='暂停期间历史核对未通过'
            if result['计划核对']['提示词逐字一致'] is False:
                result['定时计划']='客户端原始提示词与本机绑定预期不符，请核对差异位置，禁止改写提示词重放'
        else:
            try:result['运行记录']=_checkup_history(a.history,plan)
            except (ValueError,OSError,TypeError,AttributeError,KeyError,OverflowError,RecursionError):
                result['运行记录']='记录不完整、冲突或时点不符，未确认真实定时触发'
    _board_check(_auto_observation(a.facts)==facts and board_read(sheet)==rows and
                 hashlib.sha256(sheet.read_bytes()).hexdigest()==facts['总表摘要'],'核对期间快照已变化，请重新回读')
    if ident['角色']=='负责人':result['总表调度']=_depot_dispatch(state,result)
    result['资料入库']=_depot_status(result,rows)
    return _stable_check(a,result,rows,state)


# A local check must never go through the desktop URL handler or attach to an
# existing browser. The Node entrypoint has no URL, shell or auto-discovery mode.
_OFFLINE_UI_JS=r"""
const fs=require('node:fs'), path=require('node:path');
const [core,exe,mode]=process.argv.slice(1);
let browser, loaded=false, errors=0, blocked=0, output={}, step='启动';
function check(ok){if(!ok) throw Error('check')}
async function collect(page){
 step='卡片数据';
 const search=page.locator('#search'),filter=page.locator('#filter'),reset=page.locator('#reset');
 const cards=page.locator('#cards article');
 const rows=await cards.evaluateAll(items=>items.map(c=>({
   state:c.dataset.status,text:c.textContent.toLowerCase(),name:c.querySelector('h3').textContent.trim()
 })));
 const all=rows.length;
 async function count(matches){
   const n=matches.filter(Boolean).length;
   const visible=await cards.evaluateAll(items=>items.map(c=>c.getClientRects().length>0));
   check(visible.length===all && matches.every((v,i)=>v===visible[i]));
   check((await page.locator('#count').textContent()).replace(/\s/g,'')===n+'/'+all);
   check(await page.locator('#empty').isVisible()===(n===0));
   return n+'/'+all;
 }
 async function baseline(){
   check(await search.inputValue()==='' && await filter.inputValue()==='');
   return await count(rows.map(()=>true));
 }
 async function clear(){
   step='重置';
   await reset.click();return await baseline();
 }
 const statuses=['本轮已配对','待补结果','需复核','沿用上期'];
 check(rows.every(r=>statuses.includes(r.state)));
 step='初始计数';output.初始=await baseline();
 const term=rows.some(r=>r.text.includes('5s'))?'5S':Array.from(rows[0]?.name||'').slice(0,12).join('');
 if(term){
   step='搜索';await search.fill(term);
   output.搜索=await count(rows.map(r=>r.text.includes(term.toLowerCase())));
   await clear();
 }else output.搜索='无样本，未测命中';
 let miss='__no_match__';
 while(rows.some(r=>r.text.includes(miss)))miss+='_';
 step='无匹配';await search.fill(miss);
 output.无匹配=await count(rows.map(()=>false));
 await clear();
 output.筛选={};
 for(const label of statuses){
   step='筛选';await filter.selectOption({label});
   check(await filter.inputValue()===label);
   output.筛选[label]=await count(rows.map(r=>r.state===label));
   output.重置=await clear();
 }
}
async function run(){
 const html=fs.readFileSync(0,'utf8');
 const {chromium}=require(path.join(core,'index.js'));
 browser=await chromium.launch({executablePath:exe,headless:true,timeout:12000,
  args:['--disable-background-networking','--disable-component-update','--no-first-run']});
 const context=await browser.newContext({offline:true,serviceWorkers:'block',acceptDownloads:false});
 await context.route('**/*',route=>{blocked++;return route.abort()});
 const page=await context.newPage();
 page.setDefaultTimeout(3500);
 page.on('pageerror',()=>errors++);
 page.on('popup',()=>errors++);
 page.on('dialog',async d=>{errors++;await d.dismiss()});
 step='加载';
 await page.setContent(html,{waitUntil:'load',timeout:10000});
 loaded=true;step='标题';
 await page.locator('h1').first().waitFor({state:'visible'});
 check((await page.title()).trim() && (await page.locator('h1').first().innerText()).trim());
 if(mode==='collect')await collect(page);
 step='离线核对';
 check(page.url()==='about:blank' && errors===0 && blocked===0);
}
(async()=>{
 let status='通过',timer;
 try{
   const deadline=new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('deadline')),34000)});
   await Promise.race([run(),deadline]);
 }catch{status=loaded?'未通过':'未实测'}
 finally{
   clearTimeout(timer);
   if(browser)try{await browser.close()}catch{status='未通过';step='关闭'}
 }
 process.stdout.write(JSON.stringify({状态:status,界面已实测:loaded,页面错误:errors,拦截请求:blocked,
  实测项:output,失败步骤:status==='通过'?'':step}));
})();
"""

def _offline_local(p):
    # Reject network paths and Windows aliases before touching the file system.
    if p is None or not p.is_absolute() or '..' in p.parts:return False
    text=str(p).replace('\\','/').lower()
    return (not text.startswith('//') and '/windowsapps/' not in text
            and ':' not in text[len(p.drive):] and '\0' not in text)

def _offline_exe(p,engine):
    if not _offline_local(p):return False
    def allowed(x):
        name=x.name.lower()
        if os.name=='nt':
            if not name.endswith('.exe'):return False
            name=name[:-4]
        if not engine:return name=='node'
        if name not in ('chrome','chromium','headless_shell','chrome-headless-shell','chrome_headless_shell'):return False
        route=x.as_posix().lower()
        if any(s in route for s in ('/google/chrome','/microsoft/edge','/applications/google chrome',
                  '/chromium/application/','/usr/bin/','/usr/lib/chromium/','/snap/bin/')):return False
        return os.name!='nt' or any(s in route for s in ('/ms-playwright/','/chromium-','/chromium/',
                  '/chrome-win','/chrome-headless-shell-win','/chrome-win64/','/chromium_headless_shell-'))
    if not allowed(p):return False
    target=p.resolve(strict=True)
    return _offline_local(target) and allowed(target) and target.is_file() and os.access(target,os.X_OK)

def _offline_template(name,document):
    # Only accept the packaged reports and their exact executable script.
    # Do not send the file path to Chromium. Add a second, restrictive CSP
    # to the in-memory copy, leaving the original bytes and original CSP intact.
    import base64
    reports={
        '采集复盘.html':('低空采集复盘',_collectview_js),
        '全国商机全景工作台.html':('全国低空商机全景工作台',_deskview_js),
        '政策资金穿透.html':('低空经济政策与资金穿透分析',_flowview_js),
        '商机增量工作台.html':('低空经济 · 商机增量工作台',_pulse_html({}).split('<script>')[-1].split('</script>')[0]),
        '负责人运行健康看板.html':('低空经济政策 · 负责人运行健康看板',_health_html({}).split('<script>')[-1].split('</script>')[0]),
        '采购与合同预警.html':('采购与合同预警',None)}
    if name not in reports:return
    title,js=reports[name]
    if '<svg' in document.lower():
        icons=re.findall(r'<svg\b.*?</svg>',document,re.S)
        if (name!='全国商机全景工作台.html' or document.lower().count('<svg')!=2 or
                hashlib.sha256(''.join(icons).encode()).hexdigest()!=
                'e9039aa51c12abf3c6e9448379b8adf3c87f92cbc7919bebf98d67d12032f895'):return
    heading=re.findall(r'<title>([^<>]*)</title>',document)
    titles=[title,'虚构演练 · '+title] if js else [title+' · '+v for v in ('虚构演练','本地证据复核')]
    start=re.match(r'<!doctype html>\s*<html lang="zh-CN">(?:<head>)?<meta charset="utf-8">',document)
    if (not start or len(heading)!=1 or heading[0] not in titles or '<h1' not in document
        or 'Content-Security-Policy' not in document or not document.rstrip().endswith('</html>')
        or re.search(r'<(?:iframe|object|embed|base|form|link|img|image|use)\b|http-equiv\s*=\s*["\x27]?refresh',document,re.I)
        or re.findall(r'<script>(.*?)</script>',document,re.S)!=([] if js is None else [js])):return
    scripts="'none'" if not js else "'sha256-"+base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()+"'"
    csp=('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; base-uri \'none\'; '
         'form-action \'none\'; style-src \'unsafe-inline\'; script-src '+scripts+'">')
    return document[:start.end()]+csp+document[start.end():]

def _offline_ui(a):
    import subprocess
    summary=dict(状态='未实测',界面已实测=False,静态检查='未通过',范围='仅渲染，交互未测')
    def skip(reason):
        return {**summary,'原因':'界面未实测，'+reason}
    try:
        if (not _offline_local(a.html) or a.html.is_symlink()
                or not _offline_local(a.html.resolve(strict=True)) or not a.html.is_file()
                or a.html.stat().st_size>32*1024*1024):return skip('需受支持的本机报告')
        doc=_offline_template(a.html.name,a.html.read_bytes().decode('utf-8-sig').replace('\r\n','\n'))
        if doc is None:return skip('报告格式或脚本与本版不符')
        summary['静态检查']='模板符合'
        mode='collect' if a.html.name=='采集复盘.html' else 'render'
        if mode=='collect':summary['范围']='渲染、搜索、状态筛选、重置'
        for name,path in (('Node',a.node),('playwright-core',a.core),('Chromium',a.chromium)):
            if not _offline_local(path):return skip('缺少已核实的本机'+name+'绝对路径')
            if not path.exists():return skip('本机'+name+'路径不存在或不可读')
        if (not _offline_exe(a.node,False) or not _offline_exe(a.chromium,True)
                or not _offline_local(a.core) or not _offline_local(a.core.resolve(strict=True))
                or any(not (a.core/f).is_file() or (a.core/f).resolve(strict=True).parent!=a.core.resolve(strict=True)
                       for f in ('index.js','package.json'))
                or (a.core/'package.json').stat().st_size>1024*1024):
            return skip('缺少可信的本机 Node、playwright-core 或内置 Chromium 路径')
        pkg=read(a.core/'package.json')
        if pkg.get('name')!='playwright-core' or not re.fullmatch(r'\d+\.\d+\.\d+[-.\w]*',pkg.get('version','')):
            return skip('playwright-core 包信息不符')
        # Never inherit Node preloads, Playwright debugging or browser overrides.
        env={k:v for k,v in os.environ.items() if k.upper() in {
            'SYSTEMROOT','WINDIR','TEMP','TMP','TMPDIR','LOCALAPPDATA','APPDATA','PROGRAMDATA',
            'USERPROFILE','HOME','LANG','LC_ALL','PATH','SYSTEMDRIVE','PROCESSOR_ARCHITECTURE'}}
        proc=subprocess.run([str(a.node),'-e',_OFFLINE_UI_JS,str(a.core),str(a.chromium),mode],
            shell=False,cwd=a.node.parent,input=doc.encode(),timeout=45,env=env,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        if proc.returncode:return skip('内置运行环境启动或执行异常')
        result=json.loads(proc.stdout)
        step=result.get('失败步骤')
        if step not in ('','启动','加载','标题','卡片数据','初始计数','搜索','无匹配','筛选','重置','离线核对','关闭'):
            return skip('无法核实执行阶段')
        if result['状态']=='未实测':return skip('内置运行环境或报告加载失败，阶段为'+step)
        if (result['状态'] not in ('通过','未通过') or result['界面已实测'] is not True
            or set(result)!={'状态','实测项','界面已实测','页面错误','拦截请求','失败步骤'}
            or not isinstance(result['实测项'],dict)):return skip('未获得有效核验结果')
        checks=result['实测项']
        if result['状态']=='通过':
            if (step or result['页面错误']!=0 or result['拦截请求']!=0 or (mode=='collect' and
                (not {'初始','搜索','无匹配','筛选','重置'}<=checks.keys()
                 or checks['初始']!=checks['重置']
                 or set(checks['筛选'])!={'本轮已配对','待补结果','需复核','沿用上期'}))):
                return skip('核验数据不完整或不一致')
        return {**summary,**result}
    except subprocess.TimeoutExpired:return skip('核验超时，未获得完整结果')
    except (OSError,ValueError,KeyError,AttributeError,TypeError,RuntimeError,subprocess.SubprocessError):
        return skip('本机报告、依赖或回读不可用')


def main():
    par=argparse.ArgumentParser(description=__doc__)
    sub=par.add_subparsers(dest='cmd',required=True)
    p=sub.add_parser('plan')
    p.add_argument('--region',action='append',required=True);p.add_argument('--group',action='append',required=True)
    p.add_argument('--topic',required=True)
    p.add_argument('--exact-region',action='store_true')
    p.add_argument('--first-id',type=int,default=1)
    p.add_argument('--mode',choices=['topic','delta','backfill','recheck'],default='topic')
    r=sub.add_parser('replay');r.add_argument('csv',type=Path)
    for c in (p,r):
        c.add_argument('--start',required=True);c.add_argument('--as-of',required=True);c.add_argument('--out',type=Path,required=True)
    for name in ('audit','next','hash','fork','team','legacy','pool','collab'):
        q=sub.add_parser(name);q.add_argument('folder',type=Path)
        if name=='audit':
            q.add_argument('--export',type=Path);q.add_argument('--strict',action='store_true')
        elif name=='hash':q.add_argument('relative',nargs='+')
        elif name=='fork':q.add_argument('--out',type=Path,required=True)
        elif name in ('legacy','pool'):pass
        elif name=='collab':
            q.add_argument('--workspace',type=Path,required=True)
            for k in ('sheet','table-id','task','head'):q.add_argument('--'+k)
            q.add_argument('--auto-run')
            q.add_argument('--snapshot');q.add_argument('--candidates')
            q.add_argument('--action',default='plan',choices=['init','plan','take','confirm','done','release','upload','settle','reopen','isolate','verify-web','verify-retired'])
            q.add_argument('--retirement');q.add_argument('--human',action='store_true')
            q.add_argument('--kind',choices=['栏目','抓取'],default='抓取')
            q.add_argument('--key');q.add_argument('--run');q.add_argument('--file')
            q.add_argument('--no-inflight', action='store_true');q.add_argument('--conversion')
        elif name=='team':
            q.add_argument('--workspace',type=Path,required=True);q.add_argument('--bind')
            q.add_argument('--space-id');q.add_argument('--folder-id');q.add_argument('--receipts');q.add_argument('--html-zip',action='store_true')
        else:
            q.add_argument('--limit',type=int,default=8);q.add_argument('--record')
    board_parser(sub)
    auto_parser(sub)
    _guide_parser(sub)
    _catalog_parser(sub)
    _territory_parser(sub)
    _gap_parser(sub)
    _learn_parser(sub)
    _supply_parser(sub)
    _trace_parser(sub)
    _market_parser(sub)
    _browser_parser(sub)
    _columns_parser(sub)
    _scenes_parser(sub)
    _pulse_parser(sub)
    _rowcheck_parser(sub)
    _stable_parser(sub)
    _clientmap_parser(sub)
    _evidencecare_parser(sub)
    _efficiency_parser(sub)
    _health_parser(sub)
    _collect_parser(sub)
    _radar_parser(sub)
    _order_parser(sub)
    _solo_parser(sub)
    _intake_parser(sub)
    _cycle_parser(sub)
    _briefing_parser(sub)
    _acq_parser(sub)
    _reconcile_parser(sub)
    ui=sub.add_parser('offline-ui',help='使用已验证的内置 Chromium 离线核验本机报告')
    for arg in ('html','node','core','chromium'):
        ui.add_argument('--'+arg,type=Path,required=arg=='html')
    _shelf_parser(sub)
    _checkup_parser(sub)
    incident=sub.add_parser('incident')
    for k in ('workspace','data'):incident.add_argument('--'+k,type=Path,required=True)
    for k in ('task','head'):incident.add_argument('--'+k)
    sub.add_parser('fields')
    a=par.parse_args()
    code=0
    try:
        if a.cmd=='fields':info={t:s.split() for t,s in FIELDS.items()}
        elif a.cmd=='plan':info=plan(a)
        elif a.cmd=='replay':info=replay(a)
        elif a.cmd=='fork':info=fork_batch(a.folder,a.out)
        elif a.cmd=='checkup':
            info=_checkup(a)
            if a.offline and not info['离线通过']:code=3
        elif a.cmd=='catalog':info=_catalog_run(a)
        elif a.cmd=='territory':info=_territory_run(a)
        elif a.cmd=='gapscan':info=_gap_run(a)
        elif a.cmd=='learn':info=_learn_run(a)
        elif a.cmd=='trace':info=_trace_run(a)
        elif a.cmd=='market':info=_market_run(a)
        elif a.cmd=='browser':
            info=_browser_run(a)
            if a.action=='capture' and not info['成功']:code=3
        elif a.cmd=='acquire':
            info=_acq_run(a)
            if a.action=='run' and not info['有可读结果']:code=3
            if a.action=='compare' and info.get('对照字节相符') is False:code=3
        elif a.cmd=='columns':info=_columns_run(a)
        elif a.cmd=='scenes':info=_scenes_run(a)
        elif a.cmd=='pulse':info=_pulse_run(a)
        elif a.cmd=='rowcheck':info=_rowcheck_run(a)
        elif a.cmd=='stability':info=_stable_run(a)
        elif a.cmd=='clientmap':info=_clientmap_run(a)
        elif a.cmd=='evidencecare':info=_evidencecare_run(a)
        elif a.cmd=='efficiency':info=_efficiency_run(a)
        elif a.cmd=='health':info=_health_run(a)
        elif a.cmd=='transfer':info=_transfer_run(a)
        elif a.cmd=='order':info=_order_run(a)
        elif a.cmd=='solo':info=_solo_run(a)
        elif a.cmd=='intake':info=_intake_run(a)
        elif a.cmd=='cycle':info=_cycle_run(a)
        elif a.cmd=='briefing':info=_briefing_run(a)
        elif a.cmd=='reconcile':info=_reconcile_run(a)
        elif a.cmd=='offline-ui':
            info=_offline_ui(a)
            if info['状态']!='通过':code=3
        elif a.cmd=='radar':info=_collect_radar(a) if a.action=='scan' else _radar_demo(a)
        elif a.cmd=='collect':info=_fetchpublic_run(a) if a.action=='fetch' else _collect_run(a)
        elif a.cmd=='supply':info=_supply_run(a)
        elif a.cmd=='shelf':info=_shelf_run(a)
        elif a.cmd=='guide':info=_guide_run(a)
        elif a.cmd=='board':info=board_run(a)
        elif a.cmd=='auto':info=_stable_auto(a,auto_run(a))
        elif a.cmd=='incident':info=_offline_issue(a.workspace,_issue_inputs(a.data),a.task,a.head)
        elif a.cmd=='legacy':info={**legacy_review(a.folder),'关联疑点':legacy_links(a.folder)}
        elif a.cmd=='hash':info=[file_facts(a.folder,p) for p in a.relative]
        else:
            scope=read(a.folder/'plan.json');rows=read(a.folder/'results.json')
            check_baseline(a.folder,scope)
            if a.cmd=='collab':info=collab_run(a,scope,rows)
            elif a.cmd=='pool':info=pool_channels(a.folder,scope,rows)
            else:
                info=audit(scope,rows,a.folder)
                if a.cmd=='team':info=team_run(a,scope,rows)
                elif a.cmd=='next':info=next_batch(a.folder,scope,rows,info,a.record,a.limit)
                else:
                    if a.export:export(a.export,scope,rows,info)
                    if a.strict and info['提示数']:code=3
        if a.cmd=='briefing':print(json.dumps(info,ensure_ascii=False,separators=(',',':')))
        else:print(json.dumps(info,ensure_ascii=False,indent=2))
        return code
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,csv.Error) as e:
        if a.cmd=='checkup':
            par.error('只读核对失败。请核实绑定、权限、快照、时间和总表历史，保留原状态。类别 '+type(e).__name__)
        if a.cmd in ('cycle','intake') and a.action in ('next','take','record','release','lookup'):_capture_error(a,e)
        elif a.cmd not in ('acquire','briefing','cycle','reconcile','intake','order','offline-ui','shelf','trace','market','browser','columns','scenes','pulse','rowcheck','stability','clientmap','evidencecare','efficiency','health','collect','radar','transfer'):_capture_error(a,e)
        par.error(str(e))
# bundle:coordination:start
# Source checkout only. The installer embeds these reviewed modules in this file.
def _local_coordination():
    import runpy
    for name,prefix in [('territory','_territory_'),('evidencecare','_evidencecare_'),('gapscan','_gap_'),('learning','_learn_'),('shelf','_shelf_'),('supply','_supply_'),('money','_money_'),('tenderflow','_tender_'),('flowview','_flowview_'),('trace','_trace_'),('priority','_priority_'),('marketarea','_marketarea_'),('deskview','_deskview_'),('market','_market_'),('browserproof','_browser_'),('columns','_columns_'),('scenes','_scenes_'),('pulse','_pulse_'),('rowcheck','_rowcheck_'),('depot','_depot_'),('stability','_stable_'),('clientmap','_clientmap_'),('efficiency','_efficiency_'),('operations','_ops_'),('health','_health_'),('notice','_notice_'),('tracking','_tracking_'),('feedback','_feedback_'),('transfer', '_transfer_'),('renewal', '_renewal_'),('govproc', '_govproc_'),('radar', '_radar_'),('collectview','_collectview_'),('collect','_collect_'),('fetchpublic',('_fetchpublic_','_real_')),('selection','_selection_'),('order','_order_'),('solo','_solo_'),('intake',('_intake_','_unresolved_')),('retryqueue','_retryqueue_'),('cyclesearch','_cyclesearch_'),('cycle','_cycle_'),('reconcile','_reconcile_'),('discoverycheck','_discovery_'),('newdoc','_newdoc_'),('daymetrics','_daymetrics_'),('dayruns','_dayruns_'),('pilot','_pilot_'),('briefing','_briefing_'),('acquire','_acq_'),('municipal','_municipal_'),('pdfproof','_pdfproof_'),('closure','_closure_'),('cityflow','_city_'),('columnproof','_column_'),('opaqueproof','_opaque_'),('issuedfile','_issued_'),('columnhandoff','_handoff_'),('issuedidentity','_issuer_'),('cityfiling','_filing_')]:
        mod=runpy.run_path(str(Path(__file__).with_name(name+'.py')),init_globals={**globals(),'_board_time':lambda:_board_time()})
        globals().update({k:v for k,v in mod.items() if k.startswith(prefix)})
    # The two modules share the same globals in the release artifact.
    for entry in (_solo_run,_intake_run,_cyclesearch_run,_cycle_run,_newdoc_prepare,_discovery_check,_acq_run,_city_run,_real_get,_issuer_proof,_filing_screen):
        entry.__globals__.update({k:v for k,v in globals().items() if k.startswith(('_intake_','_cycle_','_cyclesearch_','_unresolved_','_newdoc_','_pilot_','_daymetrics_','_dayruns_','_acq_','_municipal_','_pdfproof_','_closure_','_city_','_column_','_opaque_','_issued_','_handoff_','_issuer_','_filing_'))})
_local_coordination()
# bundle:coordination:end

if __name__=='__main__':
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf-8',errors='replace')
    if sys.argv[1:2]==['pagecheck']:
        del sys.argv[1]
        # bundle:pagecheck:start
        import runpy
        runpy.run_path(str(Path(__file__).with_name('pagecheck.py')),run_name='__main__')
        # bundle:pagecheck:end
        sys.exit(0)
    if sys.argv[1:2]==['opportunity']:
        del sys.argv[1]
        # bundle:opportunity:start
        import runpy
        runpy.run_path(str(Path(__file__).with_name('opportunity.py')),run_name='__main__')
        # bundle:opportunity:end
        sys.exit(0)
    sys.exit(main())
