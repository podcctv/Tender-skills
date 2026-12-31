"""Read-only nationwide discovery from local source ledgers and their original evidence."""
def _market_parser(sub):
    parser = sub.add_parser('market', help='离线生成全国商机全景与逐级跟进清单')
    modes = parser.add_subparsers(dest='market_cmd', required=True)
    for name in ('scan', 'demo', 'selftest'):
        p = modes.add_parser(name)
        if name == 'scan':
            p.add_argument('batches', nargs='+', type=Path)
            p.add_argument('--index', type=Path)
        if name != 'selftest':
            p.add_argument('--as-of', default='2026-12-31', required=name == 'scan')
            p.add_argument('--since', help='同一批次按较早日期重算对照')
            p.add_argument('--year', type=int, choices=range(2023, 2027))
            p.add_argument('--out', required=True, type=Path)


_market_schema = 'policy-market-1'
_market_order = ('P0', 'P1', 'P2', '待核', '观察', '存量', '关闭')
_market_stages = ('线索', '计划', '政策', '资金', '预算', *_tender_types)
_market_evidence_keys = ('节点号 类型 动作 日期 标题 业务编号 标包 轮次 采购人 供应商 实施地区 年度 '
                         '定位 原文短摘 原件摘要 来源批次 来源表 本地号 版本号 条款号 附件号 发文地区 '
                         '发文层级 链接 已核 核验日 问题').split()


def _market_identity(n):
    """Collapse only checked, byte-identical observations of the same item and locator."""
    if not n['已核'] or not re.fullmatch('[0-9a-fA-F]{64}', n['原件摘要']):
        return (n['节点号'],)
    fields = ('原件摘要 定位 原文短摘 标题 类型 动作 日期 业务编号 发文地区 发文层级 施行 届满 政策状态 '
              '项目号 项目名称 采购人 实施地区 年度 标包 轮次 供应商 截止日 采购方式 金额 单位 金额性质 币种').split()
    return tuple(n.get(k, '') for k in fields) + (_tender_domain(n),)


def _market_locations(nodes, ctx, areas, lookup):
    """Never infer a project site from a funding scope. Check conflicting copies before choosing one."""
    from collections import defaultdict
    grouped = defaultdict(list)
    for n in nodes:
        grouped[_market_identity(n)].append(n)
    for group in grouped.values():
        codes, missing, issues = set(), False, set()
        for n in group:
            original = ctx[n['节点号']][-1]
            if n['类型'] == '政策':
                n['实施地区'] = n['发文地区']
            elif (not present(_trace_val(original, '实施地区')) and
                  n['实施地区'] == _trace_val(original, '适用地区') and n['实施地区']):
                missing = True
            code = _trace_val(original, '行政代码')
            if code:
                codes.add(code)
        if len(codes) > 1:
            issues.add('同件行政代码冲突')
        if missing:
            issues.add('适用地区不能代替项目实施地区')
        for n in group:
            if missing:
                n['实施地区'] = ''
            n['行政代码'] = ('冲突' if len(codes) > 1 else '' if missing else next(iter(codes), ''))
            code, note = _marketarea_resolve(n, areas, lookup)
            if code == 'UNPLACED' or code in _CAT_OUT:
                issues.add(note)
            if issues:
                n.update(已核=False, 问题=sorted(set(n['问题']) | issues))


def _market_graph(trace, day):
    """Keep provenance for identical observations. A rejected link never becomes a verified one."""
    from collections import defaultdict
    groups, aliases, copies, nodes = defaultdict(list), {}, {}, {}
    for n in trace['节点']:
        groups[_market_identity(n)].append(n)
    for variants in groups.values():
        newest = max(variants, key=lambda n: (n['核验日'], n['节点号']))
        k = newest['节点号']
        nodes[k] = newest
        copies[k] = sorted(v['节点号'] for v in variants)
        for v in variants:
            aliases[v['节点号']] = k
    pairs = {}
    for e in trace['关联']:
        a, b = aliases[e['上游']], aliases[e['下游']]
        key = (a, b, e['关系'])
        if key in pairs and (pairs[key]['已核'] or not e['已核']):
            continue
        remapped = dict(e, 上游=a, 下游=b, 问题=list(e['问题']))
        if e['已核']:
            remapped = _trace_edge(remapped, nodes[a], nodes[b], day)
        pairs[key] = remapped
    edges = list(pairs.values())
    order = _trace_graph(nodes, edges)
    by_id = list(nodes.values())
    money = _money_reconcile(by_id, edges)
    lots = _tender_status(by_id, edges, day)
    # Use the same validated directed paths as trace, never infer an upstream link from a name.
    _, trails = _trace_projects(nodes, edges, order, money, lots, lambda *_: None)
    paths = {t['末节点']: t for t in trails}
    return nodes, copies, edges, order, money, {x['节点号']: x for x in lots}, paths


def _market_stage(n):
    if n['类型'] in _market_stages:
        return n['类型']
    if re.search('规划|计划|建设|立项|可研|储备|重点项目', n['原阶段']):
        return '计划'
    return '线索'


def _market_scope(n):
    if n['类型'] == '政策':
        # New editions have their own evidence. An unfunded policy is not a project.
        return ('政策', n['发文地区'], n['业务编号'], n['原件摘要'] or n['节点号'], n['定位'])
    if all(map(present, _trace_group(n))) and re.fullmatch('[0-9]{4}', n['年度']):
        return _trace_group(n)
    return ('待定位', n['节点号'])


def _market_key(n):
    return 'J' + digest(_market_scope(n))


def _market_targets(nodes, edges, lots):
    """One current candidate per project, round and package. Keep unresolved signals on hold."""
    from collections import defaultdict
    grouped, buckets, remarks = defaultdict(list), defaultdict(list), defaultdict(set)
    upstream = {e['上游'] for e in edges if e['已核'] and e['关系'] != '重招'}
    unresolved = defaultdict(set)
    for k, n in nodes.items():
        key = _market_key(n)
        if n['类型'] not in _market_stages and re.search(
                '终止|中止|流标|废标|更正|变更|暂停|结果|成交|中标|合同|撤销|延期|取消|调整|澄清|补充|答疑',
                ' '.join(n[f] for f in ('原阶段', '动作', '标题', '原文短摘'))):
            for field in ('项目号', '业务编号', '项目名称'):
                if present(n[field]):
                    unresolved[field, n[field]].add(k)
        if k in upstream and k not in lots:
            continue
        grouped[key].append(k)
    for key, keys in grouped.items():
        later = {nodes[k]['轮次'] for k in keys if k in lots and nodes[k]['类型'] != '意向'}
        for k in keys:
            n = nodes[k]
            rnd, lot = n['轮次'], n['标包']
            if n['类型'] in ('资金', '预算', '意向') and lot == '项目整体' and (rnd in later or not rnd and later):
                # Unrelated fiscal evidence cannot raise the tender score. Remains in the node register.
                continue
            buckets[key, rnd, lot].append(k)
            if k not in lots:
                continue
            for field in ('项目号', '业务编号', '项目名称'):
                for j in unresolved.get((field, n[field]), ()):
                    other = nodes[j]
                    if field == '项目名称' and all(present(other[f]) and present(n[f]) and n[f] != other[f]
                                                for f in ('项目号', '业务编号')):
                        continue
                    if not any(x and y and x != y for x, y in zip(_tender_scope(n), _tender_scope(other))):
                        remarks[k].add('另有未归类的变动或结果，核对 ' + j)
    for slot, keys in sorted(buckets.items()):
        # Selection controls display only. Inconsistent facts cannot win by being newer.
        def rank(k):
            n = nodes[k]
            return (_market_stages.index(_market_stage(n)), n['日期'], k)
        focus = max(keys, key=rank)
        stage = nodes[focus]['类型']
        if sum(nodes[k]['类型'] == stage for k in keys) > 1:
            remarks[focus].add('同范围同阶段多件未消歧，逐件核实')
        if sum(k in lots for k in keys) > 1:
            remarks[focus].add('同标包存在未串联的采购阶段')
        if focus in lots and any(nodes[j]['类型'] not in _market_stages and (
                not _trace_date(nodes[j]['日期']) or nodes[j]['日期'] >= nodes[focus]['日期']) for j in keys):
            remarks[focus].add('同标包有未分类的后续记录')
        yield slot, focus, sorted(remarks[focus]), sorted(set(keys) - {focus})


def _market_discovery(n, row, stage):
    """Generate reproducible search actions only. No networking and no writes to shared ledgers."""
    area = row['实施地区'].replace('/', ' ')
    anchor = ' '.join(dict.fromkeys(x for x in (area, row['采购人'], n['项目名称'], row['业务编号']) if present(x)))
    missing = []
    if not row['政策有据'] and stage != '政策':
        missing.append('政策与实施清单')
    if not row['预算有据'] and stage in _tender_types:
        missing.append('预算或调整批复')
    if row['金额待核']:
        missing.append('金额口径')
    if row['问题']:
        missing.append('原件或前后变动')
    channel, tokens = {
        '政策': ('主管部门、财政部门', '重点项目 年度计划 项目支出绩效目标'),
        '计划': ('发改及主管部门', '立项 批复 预算'),
        '资金': ('财政部门、预算单位', '项目预算 支出绩效目标'),
        '预算': ('预算单位、政府采购网', '采购意向 采购需求'),
        '意向': ('政府采购网、公共资源交易平台', '采购公告 招标公告'),
        '招标': ('采购人、政府采购网', '更正公告 结果公告 终止公告'),
        '结果': ('采购人、政府采购网', '结果更正 合同公告'),
        '合同': ('采购人、政府采购网', '履约验收 运维 续采'),
        '线索': ('原发机关、采购人', '原文 公告 附件')
    }[stage]
    if row['状态'] in {'已' + x for x in _tender_stop}:
        tokens = '重招 重新采购 恢复公告'
    return dict(补查项=missing, 建议渠道=channel, 检索锚点=anchor, 检索词=tokens.split())


def _market_build(trace, ctx, day, year):
    from collections import defaultdict
    import unicodedata
    areas, lookup = _marketarea_locations(year)
    _market_locations(trace['节点'], ctx, areas, lookup)
    nodes, copies, edges, order, money, lots, paths = _market_graph(trace, day)
    restarts = {e['下游'] for e in edges if e['已核'] and e['关系'] == '重招'}
    values = {m['节点号']: m for m in money['明细']}
    alerts = {k for w in money['提示'] if w['代码'] != '口径排除' for k in w['节点号'].split('|')}
    # A fiscal or policy leaf without procurement can have an evidenced predecessor too.
    parents, trail, depth = defaultdict(list), {}, {}
    for e in edges:
        if e['已核']:
            parents[e['下游']].append(e['上游'])
    for k in order:
        p = max(parents[k], key=lambda a: (depth[a], a), default=None)
        trail[k] = p
        depth[k] = 1 + depth.get(p, 0)
    evidence = {n['节点号']: {f: n.get(f, '') for f in _market_evidence_keys} for n in trace['节点']}
    rows, excluded = [], []
    for slot, k, flags, extra in _market_targets(nodes, edges, lots):
        n = nodes[k]
        stage = _market_stage(n)
        t = paths.get(k, {})
        history = t.get('节点路径')
        if not history:
            history = []
            cur = k
            while cur:
                history.append(cur)
                cur = trail[cur]
            history.reverse()
        restart = max((i for i, v in enumerate(history) if v in restarts), default=0)
        current_path = history[restart:]
        issues = n['问题'] + flags
        if restart:
            t = dict(t, 穿透状态='重招沿革已留存，另核本轮预算和限价')
            issues.append('重招须另核本轮预算、标包及采购条件')
        if stage == '政策' and n['已核'] and not re.search(
                _priority_domain, unicodedata.normalize('NFKC', n['标题'] + ' ' + n['原文短摘']), re.I):
            excluded.append(dict(节点号=k, 原因='仅有政策背景，未识别低空语境，回查条款范围'))
            continue
        if lots.get(k, {}).get('复核原因'):
            issues.append(lots[k]['复核原因'])
        # Contract and award figures are distinct. Do not substitute an upstream amount.
        amount = values[k]
        money_bad = not alerts.isdisjoint(current_path)
        if amount['处理'] in ('计入', '仅明细') and not money_bad and not issues:
            yuan = amount['金额元']
        else:
            yuan = ''
        row = {f: n[f] for f in ('项目号 项目名称 采购人 实施地区 年度 标包 轮次 业务编号 标题 原文短摘 '
                                '类型 动作 日期 核验日 截止日 采购方式 供应商 金额性质 已核').split()}
        if stage == '政策':
            row.update(实施地区=n['发文地区'], 项目名称=n['标题'], 采购人='', 项目号='')
        row['行政代码'] = n['行政代码']
        code, note = _marketarea_resolve(row, areas, lookup)
        if code == 'UNPLACED' or code in _CAT_OUT:
            issues.append(note)
        approved = any(nodes[h]['类型'] == '预算' and nodes[h]['已核'] and
                       values[h]['处理'] in ('计入', '仅明细') for h in current_path)
        policy = any(nodes[h]['类型'] == '政策' and nodes[h]['已核'] for h in current_path)
        current = {'政策': '政策观察', '资金': '下达跟踪', '预算': '预算跟踪'}.get(stage, '待核')
        complete = len(_market_scope(n)) == 4 and present(n['项目名称']) and code != 'UNPLACED'
        row.update(线索号='C' + digest(slot), 项目键=slot[0], 项目成立=complete, 末节点=k,
                   阶段=stage, 状态=lots.get(k, {}).get('状态', current) if n['已核'] else '待核',
                   信号原文=n['原文短摘'], 虚构示例=trace['虚构示例'],
                   预算有据=approved and not money_bad, 政策有据=policy, 金额待核=money_bad,
                   金额元=yuan, 问题=sorted(set(issues)), 并列待查节点=extra,
                   穿透状态=t.get('穿透状态') or ('仅政策背景' if stage == '政策' else '采购依据待补'),
                   证据=[evidence[h] for h in history], 来源节点=[v for h in history for v in copies[h]])
        row.update(_priority_rate(row, day))
        row.update(_market_discovery(n, row, stage))
        rows.append(row)
    rows.sort(key=lambda r: (_market_order.index(r['优先级']), -r['评分'], r['跟进日'] or '9999',
                             r['截止日'] or '9999', r['实施地区'], r['线索号']))
    regions = _marketarea_rollup(rows, year)
    root = next(r for r in regions if r['代码'] == _CAT_ROOT)
    _board_check(root['辖区线索'] == len(rows), '线索重复或区划汇总不符')
    counts = {k: root[k] for k in _market_order}
    totals = dict(批次数=len(trace['源快照']), 证据节点=len(evidence), 合并同件=len(evidence) - len(nodes),
                  时间排除数=trace['时间排除数'], 线索数=len(rows), 项目数=root['辖区项目'],
                  有线索地区=root['有线索地区'], 待定位=sum(r['区划代码'] == 'UNPLACED' for r in rows),
                  未命中政策=len(excluded), 优先级分布=counts)
    return dict(格式=_market_schema, 虚构示例=trace['虚构示例'], 基准日=day.isoformat(), 底册年份=year,
                源快照=trace['源快照'], 汇总=totals, 区域=regions, 商机=rows, 证据索引=list(evidence.values()),
                未命中政策=excluded, 归并=[dict(代表节点=k, 来源节点=v) for k, v in copies.items() if len(v) > 1],
                说明='仅覆盖本次输入。项目数按项目号、采购人、实施地区、年度去重，含待核项目范围。政策背景单列。'
                     '优先级表示售前核查顺序，参与条件须另核。各阶段金额不得累加。无记录地区仍待查。')


def _market_scan(base, ctx, idx, day, year):
    _board_check(isinstance(idx, dict), '须使用穿透索引对象')
    report = _trace_scan(base, ctx, idx, day)
    return _market_build(report, ctx, day, year)


def _market_demo(folder):
    """Cross-region, fictitious fixtures. No document, amount or buyer is a real sourcing claim."""
    paths = [folder / x for x in ('政策预算', '采购公告', '补充观察')]
    sources = []
    for root in paths:
        (root / 'evidence').mkdir(parents=True)
        sources.append(dict(虚构示例=True, 范围号='MARKET-DEMO-' + root.name, **{k: [] for k in FIELDS}))
    pending = []
    codes = _marketarea_locations(2026)[1]
    def add(j, i, area, subject, stage, when, price='', due='', lot='项目整体', parent=None,
            action='原始', checked=True, buyer='', domain='', numbering='', vendor=''):
        root, d = paths[j], sources[j]
        num = str(len(d['文件版本']) + 1)
        vid, cid = 'V' + num, 'C' + num
        code = numbering or 'SIM-' + str(i) + '-' + str(_market_stages.index(stage))
        buyer = buyer or '演练单位' + str(i)
        project = subject + '（演练）'
        title = '【虚构】' + subject + ' · ' + (action if action != '原始' else '') + stage
        scope = domain or area
        level = _catalog(2026)[0].get(codes.get(scope), ('', '', 0))[2]
        role = dict(资金='资金下达', 预算='财政预算', 意向='意向金额', 招标='最高限价', 结果='中标金额', 合同='合同金额').get(stage, '')
        loc = '示例第' + num + '行 ' + lot
        text = '虚构 ' + buyer + '，' + title + ' ' + code + '，' + when + ' ' + lot
        if parent:
            text += ' 承接 ' + parent[2]
        if price:
            text += '，' + role + price + '万元'
        if due:
            text += '，公开招标，截止日 ' + due
        if vendor:
            text += '，供应商 ' + vendor
        rel = 'evidence/' + vid + '.txt'
        (root / rel).write_bytes(('虚构演练，严禁归档或作为项目事实。\n' + loc + '\n' + text).encode('utf-8'))
        facts = file_facts(root, rel)
        v = dict(版本号=vid, 文件号='F' + num, 标题=title, 发文地区=scope, 地区=scope,
                 发文层级=_CAT_LVL[level], 制发机关='示例主体', 本件文号=code, 公布=when, 施行=when,
                 状态='现行有效', 效力依据='演练条款依据', 原件定位=loc, 正文='完整', 应取附件数=0,
                 原文链接='https://demo.example.invalid/' + str(j) + '/' + vid, 主体官网已核=True,
                 原件路径=rel, 摘要值=facts['摘要值'], 大小=facts['大小'])
        d['文件版本'].append(v)
        review = dict(原文已核=checked, 主体已核=True, 范围已核=True, 条款仍适用=True,
                      复核人='演练复核员' if checked else '', 核验日=when if checked else '')
        clause = dict(条款号=cid, 版本号=vid, 位置=loc, 原文短摘=text)
        if stage == '政策':
            clause.update(review)
        else:
            event = dict(条款号=cid, 项目号='SIM-' + str(i), 项目名称=project, 采购人=buyer, 年度='2026',
                         实施地区=area, 业务编号=code, 阶段=stage if stage != '计划' else '年度计划',
                         动作=action, 日期=when, 标包=lot, 轮次='1', 金额=price, 单位='万元', 金额性质=role,
                         币种='人民币', 截止日=due, 采购方式='公开招标' if due else '', 供应商=vendor, **review)
            if stage in ('预算', '资金'):
                d['资金批次'].append(dict(event, 记录号='F' + num))
            else:
                d['项目事件'].append(dict(event, 事件号='E' + num))
        d['条款'].append(clause)
        if parent:
            pending.append((parent[:2], (j, vid)))
        return j, vid, code

    sx = '浙江省/绍兴市'
    sy = sx + '/上虞区'
    top = None
    for i, area in enumerate(('国家', '浙江省', sx, sy)):
        top = add(0, 100 + i, area, '无人机应急巡检方案', '政策', '2026-02-0' + str(i + 1), parent=top)
    def launch(i, area, title, due, amount, parent=None):
        budget = add(0, i, area, title, '预算', '2026-03-12', str(amount + 20), parent=parent)
        intent = add(1, i, area, title, '意向', '2026-11-03', str(amount + 10), parent=budget)
        return add(1, i, area, title, '招标', '2026-12-28', str(amount), due, '未分包', intent)
    title = '无人机机巢与 AI 巡检'
    fund = add(0, 1, sy, title, '资金', '2026-02-25', '110', parent=top, domain='浙江省')
    budget = add(0, 1, sy, title, '预算', '2026-03-01', '260', parent=fund)
    intent = add(1, 1, sy, title, '意向', '2026-11-03', '250', parent=budget)
    add(1, 1, sy, title, '招标', '2026-12-28', '130', '2027-01-08', '包一', intent)
    add(1, 1, sy, '无人机机巢运维', '招标', '2026-12-28', '110', '2027-02-05', '包二', intent)
    launch(2, '江苏省/南京市/江宁区', '低空通信与 5G-A 通感融合', '2027-01-05', 320)
    launch(3, '四川省/成都市/双流区', '无人机多品牌接入与统一调度', '2027-01-11', 330)
    launch(4, '浙江省/杭州市/余杭区', '无人机河道巡查服务', '2027-02-16', 205)
    add(1, 5, sx, '一网统飞与综合飞一次', '意向', '2026-12-29', '380')
    add(0, 6, sx + '/越城区', '无人机起降场建设', '预算', '2026-12-21', '140')
    add(1, 7, sx + '/柯桥区', '低空感知与 Remote ID', '招标', '2026-12-26', '160', '2027-01-06', '未分包')
    add(0, 8, sx + '/新昌县', '无人机物流航线试点', '政策', '2026-10-05')
    add(1, 9, sx + '/诸暨市', '低空飞行服务平台', '招标', '2026-12-02', '95', '2026-12-29', '未分包')
    add(1, 10, sx + '/嵊州市', '无人机巡检与运维', '结果', '2026-12-22', '180', lot='未分包', vendor='演练服务商甲')
    add(1, 11, '浙江省/宁波市/海曙区', '无人机 AI 识别', '招标', '2026-12-27', '80', '2027-01-04', '未分包', checked=False)
    add(0, 12, '浙江省/金华市/义乌市', '无人机统一调度', '资金', '2026-11-01', '60')
    add(0, 13, '浙江省', '低空智联网布设方向', '政策', '2026-10-16')
    add(0, 14, '国家', '低空飞行服务协同试点', '政策', '2026-04-18')
    add(1, 15, '安徽省/合肥市', '无人机机巢运维', '意向', '2026-12-30', '79')
    add(1, 16, '广东省/广州市/南沙区', '无人机海岸巡护', '合同', '2026-10-16', '90', lot='未分包', vendor='演练服务商乙')
    add(1, 17, '云南省/昆明市/官渡区', '无人机应急巡检', '招标', '2026-12-12', '208', '2026-12-31', '未分包')
    add(0, 18, '上海市/浦东新区', '无人机飞行保障', '预算', '2026-12-23', '85')
    add(2, 19, '山东省/济南市', '无人机算法识别', '意向', '2026-12-20', '50')
    add(2, 20, '北京城市副中心', '无人机机库', '计划', '2026-12-20', domain='北京市')
    prior = add(2, 21, '湖北省/武汉市', '无人机飞行服务', '招标', '2026-11-20', '45', '2026-12-18', '未分包')
    add(2, 21, '湖北省/武汉市', '无人机飞行服务', '招标', '2026-12-10', lot='未分包', parent=prior,
        action='终止', numbering=prior[2])
    add(2, 22, '福建省/福州市', '无人机巡检', '招标', '2027-01-06', '50', '2027-02-05', '未分包')
    # Exact re-publication of one checked item in a second batch.
    import copy
    for key in ('文件版本', '条款', '项目事件'):
        item = copy.deepcopy(sources[1][key][-1])
        if key == '文件版本':
            original = paths[1] / item['原件路径']
            item.update(原件路径='evidence/reprint.txt', 版本号='V99')
            shutil.copyfile(original, paths[2] / item['原件路径'])
        elif key == '条款':
            item.update(版本号='V99', 条款号='C99')
        else:
            item.update(条款号='C99', 事件号='E99')
        sources[2][key].append(item)
    for root, data in zip(paths, sources):
        write(root / 'results.json', data)
    base, ctx = _trace_prepare(paths)
    idx = copy.deepcopy(base)
    by_id = {(paths.index(ctx[n['节点号']][1]), n['版本号']): n for n in idx['节点']}
    idx['关联'] = []
    for left, right in pending:
        a, b = by_id[left], by_id[right]
        rel = '终止' if b['动作'] in _tender_stop else _trace_next[a['类型'], b['类型']]
        edge = _trace_new_edge(a['节点号'], b['节点号'], rel, '虚构演练')
        edge.update(复核人='演练复核员', 核验日=b['日期'], 关联已核=True, 定位=b['定位'],
                    原文短摘=b['原文短摘'], 跨号依据=b['原文短摘'])
        idx['关联'].append(edge)
    return base, ctx, idx


def _market_changes(old, new):
    """Compare two as-of computations. Missing rows never imply a contract, withdrawal or cancellation."""
    earlier = {r['线索号']: r for r in old['商机']}
    current = {r['线索号']: r for r in new['商机']}
    prior_projects = {r['项目键'] for r in earlier.values() if r['项目成立']}
    now_projects = {r['项目键'] for r in current.values() if r['项目成立']}
    fields = '末节点 阶段 状态 截止日 优先级 评分 预算有据 政策有据 金额性质 金额元 金额待核 供应商 拦截原因'.split()
    changes = []
    for key in sorted(earlier.keys() | current.keys()):
        a, b = earlier.get(key, {}), current.get(key, {})
        row = b or a
        if not a:
            kind = '同项目新增标包或轮次' if row['项目键'] in prior_projects else '本期新见'
        elif not b:
            kind = '同项目范围变化' if row['项目键'] in now_projects else '本期未单列，需回查'
        else:
            kind = '阶段或状态变化' if any(a[k] != b[k] for k in ('阶段', '状态')) else '复核信息变化'
            if all(a[k] == b[k] for k in fields):
                continue
        changes.append(dict(对照日=old['基准日'], 变化=kind, 线索号=key, 项目键=row['项目键'],
                            实施地区=row['实施地区'], 项目名称=row['项目名称'], 标包=row['标包'], 轮次=row['轮次'],
                            变化字段=[k for k in fields if a.get(k) != b.get(k)],
                            **{p+k: item.get(k, '') for p, item in [('原', a), ('现', b)] for k in fields}))
    return changes


def _market_navigation(regions):
    local = {v['地区']: v['入口网址'] for v in _catalog_nav().values()
             if v['来源类别'] == '门户' and v['检索组'] == '通用'}
    for region in regions:
        if region['代码'] in (*_CAT_OUT, 'UNPLACED'):
            continue
        area = region['路径']
        anchor = area.replace('/', ' ') if area != '国家' else '国家'
        yield dict(代码=region['代码'], 路径=area, 本级线索=region['本级线索'], 辖区线索=region['辖区线索'],
                   本级提示='继续查漏和变更' if region['本级线索'] else '本次输入未见本级记录，优先核范围',
                   门户候选待核=local.get(area, ''), 政策检索=anchor + ' 低空经济 实施方案 重大项目',
                   预算检索=anchor + ' 无人机 项目支出绩效目标 预算',
                   采购检索=anchor + ' 无人机 采购意向 招标公告', 结果检索=anchor + ' 无人机 中标 采购合同')


def _market_supplement(batches, report):
    """Analyst notes can trigger a review but never supply evidence for a procurement decision."""
    from collections import defaultdict
    refs, tasks, seen = defaultdict(list), [], set()
    for e in report['证据索引']:
        refs[e['来源批次'], e['条款号']].append(e['节点号'])
    for p in batches:
        path = p / 'results.json' if p.is_dir() else p
        if path.resolve() in seen:
            continue
        seen.add(path.resolve())
        data = read(path)
        bid = 'B' + digest(_trace_val(data, '范围号') or digest(data))
        if report['源快照'].get(bid) != _fp(data):
            raise ValueError('来源台账已变化，请重算')
        for table, field in [('任务指标', '指标号'), ('售前研判', '研判号')]:
            for key, record in _trace_rows(data, table, field).items():
                clause = _trace_val(record, '条款号')
                ids = refs.get((bid, clause), []) if present(clause) else []
                tasks.append(dict(来源批次=bid, 来源表=table, 本地号=key, 条款号=clause, 对应节点=ids,
                                  提示='回原表核对指标或假设，不计分' if ids else '本时点没有对应条款节点，核来源及时间范围'))
    report['辅助记录'] = sorted(tasks, key=lambda v: (v['来源批次'], v['来源表'], v['本地号']))
    report['汇总']['辅助记录未匹配'] = sum(not t['对应节点'] for t in tasks)


def _market_save(out, report, idx):
    write(out / '商机全景.json', report)
    write(out / '穿透索引.json', idx)
    with (out / '全国商机全景工作台.html').open('x', encoding='utf-8', newline='\n') as f:
        f.write(_deskview_html(report))
    def cell(v):
        if isinstance(v, list):
            return ' | '.join(map(str, v))
        if isinstance(v, dict):
            return '、'.join(k + ' ' + str(amount) for k, amount in v.items())
        if type(v) == bool:
            return '是' if v else '否'
        return v
    def table(name, cols, rows):
        fields = cols.split()
        _catalog_csv(out / (name + '.csv'), ['虚构示例', '基准日', '底册年份', *fields],
                     ([cell(report['虚构示例']), report['基准日'], report['底册年份'],
                       *[cell(r.get(f)) for f in fields]] for r in rows))
    rows = report['商机']
    summary = ('线索号 优先级 评分 跟进日 区划代码 区划路径 项目名称 采购人 领域 阶段 状态 采购方式 '
               '截止日 金额性质 金额元 金额待核 项目号 标包 轮次 业务编号 下一步 评级依据')
    table('商机清单', summary + ' 项目键 项目成立 实施地区 年度 区划提示 已核 政策有据 预算有据 穿透状态 供应商 '
          '日期 核验日 评分明细 拦截原因 末节点 来源节点 并列待查节点 原文短摘', rows)
    table('优先跟进', summary, (r for r in rows if r['优先级'] in ('P0', 'P1', 'P2')))
    table('待核清单', '线索号 实施地区 项目名称 标包 轮次 业务编号 拦截原因 下一步 末节点 并列待查节点',
          (r for r in rows if r['优先级'] == '待核'))
    table('区域全景', '代码 上级 名称 路径 层级 本级线索 辖区线索 辖区项目 辖区已核 有线索地区 P0 P1 P2 观察 待核 存量 关闭 区划提示 数据提示',
          report['区域'])
    table('区域补查导航', '代码 路径 本级线索 辖区线索 本级提示 门户候选待核 政策检索 预算检索 采购检索 结果检索',
          _market_navigation(report['区域']))
    table('逐项补查', '线索号 区划路径 项目名称 采购人 阶段 优先级 标包 轮次 补查项 建议渠道 检索锚点 检索词 跟进日 下一步',
          rows)
    table('存量跟踪', '供应商 采购人 实施地区 项目名称 标包 轮次 业务编号 阶段 日期 金额性质 金额元 跟进日 下一步 线索号 末节点',
          (r for r in rows if r['优先级'] == '存量'))
    table('证据索引', ' '.join(_market_evidence_keys), report['证据索引'])
    table('背景待查', '节点号 原因', report['未命中政策'])
    table('辅助记录复核', '来源批次 来源表 本地号 条款号 对应节点 提示', report.get('辅助记录', []))
    table('同件归并', '代表节点 来源节点', report['归并'])
    if '对照日' in report:
        table('商机变化', '对照日 变化 线索号 项目键 实施地区 项目名称 标包 轮次 原阶段 现阶段 原状态 现状态 原优先级 现优先级 '
              '原评分 现评分 原截止日 现截止日 原金额性质 现金额性质 原金额元 现金额元 原末节点 现末节点 变化字段', report['变化'])


def _market_run(a):
    mode = a.market_cmd
    if mode == 'selftest':
        with tempfile.TemporaryDirectory() as tmp:
            base, ctx, idx = _market_demo(Path(tmp))
            day = date(2026, 12, 31)
            sample = _market_scan(base, ctx, idx, day, 2026)
            totals = sample['汇总']
            local = next(r for r in sample['区域'] if r['路径'] == '浙江省/绍兴市/上虞区')
            _board_check(totals['合并同件'] == 1 and totals['时间排除数'] == 1 and totals['待定位'] == 1
                         and totals['线索数'] == 22 and totals['项目数'] == 17 and totals['优先级分布']['P0'] == 3
                         and local['辖区项目'] == 1 and local['P0'] == local['P1'] == 1, '地区或优先级演练异常')
            idx['关联'] = []
            weak = _market_scan(base, ctx, idx, day, 2026)
            _board_check(not weak['汇总']['优先级分布']['P0'], '缺预算链仍获优先级 P0')
        return dict(商机自检='通过', 虚构示例=True, 实证核验=False, **totals)
    out = a.out
    if out.exists() or out.is_symlink():
        raise ValueError('须使用不存在的新输出目录')
    day = _trace_date(a.as_of)
    earlier = _trace_date(a.since)
    if not day or a.since is not None and (not earlier or earlier >= day):
        raise ValueError('须指定有效基准日，对照日应早于基准日')
    year = a.year or min(2026, day.year)
    if year < 2023 or year > day.year:
        raise ValueError('请选择不晚于基准年份的可用底册（2023 至 2026）')
    if mode == 'demo':
        out.mkdir(parents=True)
        base, ctx, idx = _market_demo(out / '演练批次')
    else:
        for p in a.batches:
            if out.resolve().is_relative_to((p if p.is_dir() else p.parent).resolve()):
                raise ValueError('请在源批次以外输出')
        base, ctx = _trace_prepare(a.batches)
        idx = read(a.index) if a.index else base
    report = _market_scan(base, ctx, idx, day, year)
    _market_supplement(a.batches if mode == 'scan' else (out / '演练批次').iterdir(), report)
    extra = {}
    if earlier:
        old = _market_scan(base, ctx, idx, earlier, year)
        changes = _market_changes(old, report)
        report.update(对照日=earlier.isoformat(), 变化=changes)
        extra.update(对照日=earlier.isoformat(), 变化条数=len(changes))
    if mode == 'scan':
        again, _ = _trace_prepare(a.batches)
        if again != base or a.index and read(a.index) != idx:
            raise ValueError('运行期间来源批次或索引已变，请在静止副本上重试')
        out.mkdir(parents=True)
    _market_save(out, report, idx)
    return dict(目录=str(out), 工作台='全国商机全景工作台.html', 虚构示例=report['虚构示例'],
                基准日=day.isoformat(), 底册年份=year, 底册说明=_catalog_summary(year)['区划版本'],
                **report['汇总'], **extra, 说明=report['说明'])
