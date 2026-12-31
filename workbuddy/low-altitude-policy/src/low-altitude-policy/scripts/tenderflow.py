"""Offline procurement chronology, embedded in batch.py at release."""
_tender_types = ('意向', '招标', '结果', '合同')
_tender_stop = ('终止', '流标', '废标', '撤销')
_tender_edit = ('更正', '调整')
_tender_unclear_lot = ('全项目', '所有标包', '全部标包', '全部', '整项', '未明确', '待定', '不明')
_tender_steps = {'招标实施': ('意向', '招标'), '确定结果': ('招标', '结果'), '签订合同': ('结果', '合同')}
_tender_keys = '节点号 项目号 项目名称 采购人 实施地区 年度 标包 轮次 业务编号 类型 动作 日期 截止日 采购方式 供应商'.split()


def _tender_str(row, key):
    value = row.get(key)
    return value.strip() if present(value) else ''


def _tender_date(row, key='日期'):
    try:
        return iso(_tender_str(row, key))
    except ValueError:
        return None


def _tender_domain(row):
    url = _tender_str(row, '链接')
    return urlsplit(url).hostname if validurl(url) else ''


def _tender_issues(row):
    get = lambda key: _tender_str(row, key)
    missing = [k for k in ('项目号', '采购人', '实施地区', '年度', '业务编号', '标包', '轮次') if not get(k)]
    issues = ['缺少' + '、'.join(missing)] if missing else []
    if not _tender_date(row) or not re.fullmatch(r'[0-9]{4}', get('年度')):
        issues.append('核采购年度及公告日期')
    if not _tender_domain(row):
        issues.append('缺公告原文域名')
    if not re.fullmatch(r'[1-9][0-9]{0,8}', get('轮次')):
        issues.append('轮次须为正整数文本')
    if get('动作') not in ('原始', *_tender_stop, *_tender_edit):
        issues.append('核公告动作')
    if get('标包') in _tender_unclear_lot or (get('类型') != '意向' and get('标包') == '项目整体'):
        issues.append('核变动涉及的具体标包或未分包范围')
    if get('类型') in ('结果', '合同') and get('动作') not in _tender_stop and not get('供应商'):
        issues.append('核中标、成交或签约供应商')
    return issues


def _tender_check(left, right, edge):
    """Check a proposed directed link. Evidence verification belongs to the caller."""
    errors = _tender_issues(left) + _tender_issues(right)
    a, b = left.get('类型'), right.get('类型')
    act, rel = right.get('动作'), edge.get('关系')
    stopped = left.get('动作') in _tender_stop
    if rel == '重招':
        ok = (stopped and a in ('招标', '结果') and b == '招标' and act == '原始')
    elif stopped:
        ok = False
    elif rel == '更正':
        ok = a == b and act in _tender_edit
    elif rel == '终止':
        ok = (a == b or (a, b) == ('招标', '结果')) and act in _tender_stop
    else:
        ok = (_tender_steps.get(rel) == (a, b)
              and (act == '原始' or rel == '确定结果' and act in _tender_stop))
    if not ok:
        errors.append('采购阶段、动作与关系不符，重招须先有终止、流标、废标或撤销依据')
    if left.get('节点号') == right.get('节点号'):
        errors.append('采购节点不可自引')
    for key in ('项目号', '采购人', '实施地区', '年度', '标包'):
        if key == '标包' and rel == '招标实施' and left.get('标包') == '项目整体':
            continue
        if _tender_str(left, key) != _tender_str(right, key):
            errors.append(key + '不一致')
    old, new = (_tender_str(n, '轮次') for n in (left, right))
    if rel == '重招':
        if not re.fullmatch('[1-9][0-9]{0,8}', old) or new != str(int(old) + 1):
            errors.append('重招须承接上一轮并递增轮次')
    elif old != new:
        errors.append('同轮采购事件的轮次不一致')
    start, end = _tender_date(left), _tender_date(right)
    if start and end and start > end:
        errors.append('采购公告日期倒置')
    if rel == '确定结果' and act not in _tender_stop:
        due = _tender_date(left, '截止日')
        if due and end and end < due:
            errors.append('结果早于已知截止日，先核更正公告')
    if rel == '签订合同' and _tender_str(left, '供应商') != _tender_str(right, '供应商'):
        errors.append('中标与签约供应商不一致')
    x, y = (_tender_str(n, '业务编号') for n in (left, right))
    if x != y or _tender_domain(left) != _tender_domain(right):
        evidence = _tender_str(edge, '跨号依据')
        if not all(i and re.search(r'(?<![A-Za-z0-9_-])' + re.escape(i) + r'(?![A-Za-z0-9_-])', evidence)
                   for i in (x, y)):
            errors.append('跨号或跨站须在跨号依据中明确引用两端完整业务编号')
    return sorted(set(errors))


def _tender_decision(row, day, reasons):
    if reasons:
        return '待核', '核对原件、变动范围和前后公告，复核前暂停商机判断'
    stage = row['类型']
    if row['动作'] in _tender_stop:
        return '已' + row['动作'], '本轮关闭，跟踪后续恢复或重招公告'
    if stage == '合同':
        return '合同跟踪', '核合同原文、履约及续采安排，付款情况另查'
    if stage == '结果':
        return '结果已公告', '查结果更正、合同及签约主体'
    if stage == '意向':
        return '意向跟踪', '查正式采购公告、标包和采购编号'
    due = _tender_date(row, '截止日')
    if not due or due < _tender_date(row):
        return '截止日待核', '核最新公告的截止日期及更正记录'
    if day > due:
        return '结果待查', '查结果、更正、终止或重招公告'
    if day == due:
        return '截止时刻待核', '查公告中的具体截止时刻和递交渠道'
    if row.get('采购方式') not in ('公开招标', '竞争性磋商', '竞争性谈判', '询价', '公开询价', '公开比选', '公开遴选'):
        return '采购渠道待核', '核采购方式、邀请范围及参与限制'
    return '招标窗口待核', '核最新更正、获取文件期限、参与资格及递交条件'


def _tender_scope(row):
    actor, area, year, rnd, lot = (_tender_str(row, k) for k in ('采购人', '实施地区', '年度', '轮次', '标包'))
    if not re.fullmatch(r'[0-9]{4}', year):
        year = ''
    if not re.fullmatch(r'[1-9][0-9]{0,8}', rnd):
        rnd = ''
    if lot in ('项目整体', '未分包', *_tender_unclear_lot):
        lot = ''
    return actor, area, year, rnd, lot


def _tender_ambiguity(by_id, covered):
    """Weak matches can pause a stale phase but may never create an edge."""
    from collections import defaultdict
    groups, scopes, weak, alerts = defaultdict(list), {}, set(), set()
    for key, row in by_id.items():
        if key in covered or row.get('类型') == '意向' and row.get('动作') == '原始':
            continue
        scopes[key] = _tender_scope(row)
        for field in ('项目号', '业务编号', '项目名称'):
            value = _tender_str(row, field)
            if value:
                groups[field, value].append(key)
            elif field != '项目名称':
                weak.add(key)
    # Compare only fields known on both sides. Index by presence patterns to
    # avoid all-pairs comparisons when thousands of lots share one identifier.
    for (field, _), ids in groups.items():
        if len(ids) < 2 or field == '项目名称' and weak.isdisjoint(ids):
            continue
        patterns = defaultdict(list)
        for i in ids:
            patterns[tuple(j for j, v in enumerate(scopes[i]) if v)].append(i)
        for left, right in itertools.combinations_with_replacement(patterns, 2):
            shared = sorted(set(left) & set(right))
            buckets = defaultdict(list)
            for i in patterns[left]:
                buckets[tuple(scopes[i][k] for k in shared)].append(i)
            if left == right:
                matches = (v for v in buckets.values() if len(v) > 1)
            else:
                other = defaultdict(list)
                for i in patterns[right]:
                    other[tuple(scopes[i][k] for k in shared)].append(i)
                matches = (buckets[k] + other[k] for k in buckets.keys() & other.keys())
            for candidates in matches:
                if field != '项目名称' or not weak.isdisjoint(candidates):
                    alerts.update(candidates)
    return alerts


def _tender_status(nodes, edges, day):
    """Latest observed state per lot/round. Splits and retenders do not join siblings."""
    from collections import defaultdict
    by_id = {n['节点号']: n for n in nodes if n.get('类型') in _tender_types
             and (_tender_date(n) or date.min) <= day}
    holds = defaultdict(set)
    incoming, outgoing, links = defaultdict(set), defaultdict(set), {}
    for key, row in by_id.items():
        holds[key].update(_tender_issues(row))
        if row.get('已核') is not True:
            holds[key].add('本件待核')
    for edge in edges:
        src, dst = edge.get('上游'), edge.get('下游')
        if src not in by_id or dst not in by_id:
            continue
        errors = _tender_check(by_id[src], by_id[dst], edge)
        if (edge.get('已核') is not True or not _tender_str(edge, '定位')
                or any(by_id[i].get('已核') is not True for i in (src, dst))):
            errors.append('采购关联证据待核')
        if errors:
            holds[dst].update(errors)
            if by_id[src].get('类型') != '意向' or edge.get('关系') != '招标实施':
                holds[src].update(errors)
            continue
        incoming[dst].add(src)
        outgoing[src].add(dst)
        links[src, dst] = edge['关系']

    # A split from a whole-project intent is the sole permitted fan-out.
    conflicts = {k for k, parents in incoming.items() if len(parents) > 1}
    for src, children in outgoing.items():
        if len(children) <= 1:
            continue
        lots = [by_id[i].get('标包') for i in children]
        if not (by_id[src].get('标包') == '项目整体' and len(set(lots)) == len(lots)
                and '未分包' not in lots and all(links[src, i] == '招标实施' for i in children)):
            conflicts.add(src)
    previous, covered = {}, set()
    for (src, dst), rel in links.items():
        if src in conflicts or dst in conflicts:
            holds[src].add('采购关联存在多个冲突去向或来源')
            holds[dst].add('采购关联存在多个冲突去向或来源')
            continue
        previous[dst] = src
        if rel == '重招':
            # Keep the failed round in the history. Never sum it into the new round.
            continue
        covered.add(src)

    # Detect same-day correction cycles without recursing on long chains.
    seen = set()
    for key, row in by_id.items():
        if key not in previous and (row.get('动作') != '原始' or row.get('轮次') != '1'):
            holds[key].add('变动或后续轮次缺少已核前件')
        walk = set()
        while key in previous and key not in seen:
            walk.add(key)
            key = previous[key]
            if key in walk:
                for i in walk:
                    holds[i].add('采购变动循环引用')
                    covered.discard(i)
                break
        seen.update(walk)

    for key in _tender_ambiguity(by_id, covered):
        holds[key].add('同范围另有未串联的采购公告，核标包、轮次和变动')

    # Follow predecessors only. Sibling packages sharing an intent never
    # inherit each other's exceptions. Cache visited paths for large batches.
    records, inherited = [], {}
    for key in sorted(by_id.keys() - covered):
        trail, visited, parent = [], set(), key
        while parent is not None and parent not in inherited and parent not in visited:
            trail.append(parent)
            visited.add(parent)
            parent = previous.get(parent)
        reasons = set(inherited.get(parent, ()))
        for current in reversed(trail):
            reasons.update(holds[current])
            inherited[current] = set(reasons)
        row = by_id[key]
        status, todo = _tender_decision(row, day, reasons)
        records.append({**{k: _tender_str(row, k) for k in _tender_keys},
                        '状态': status, '下一步': todo, '复核原因': '；'.join(sorted(reasons))})
    return records
