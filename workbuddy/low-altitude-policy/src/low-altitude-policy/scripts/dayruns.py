"""Read-only, bounded accounting for one verified client plan. Output contains no identifiers."""


def _dayruns_rows(data, names, asof):
    get = _clientmap_get
    stamp = get(data, '读取时间 read_at observed_at', _clientmap_date, True)
    rows = get(data, names, required=True)
    _board_check(stamp <= asof and isinstance(rows, list) and len(rows) <= 10000,
                 '快照来自将来或记录清单无效')
    return stamp, rows


def _dayruns_plan(row):
    return _clientmap_get(row, '任务标识 automation_id task_id', _clientmap_token, True)


def _dayruns_run(row):
    return _clientmap_get(row, '运行标识 run_id id', _clientmap_token, True)


def _dayruns_history(data, plan, start, end, asof, stats):
    """Check identity and duplicate conflicts before selecting launches in the interval."""
    get = _clientmap_get
    _clientmap_token(plan)
    stamp, rows = _dayruns_rows(data, '运行记录 runs automation_runs', asof)
    declared = get(data, '任务标识 automation_id task_id', _clientmap_token)
    _board_check(declared in (None, plan), '历史与原计划不符')
    lo = get(data, '统计开始 since', _clientmap_date)
    hi = get(data, '统计结束 until', _clientmap_date)
    _board_check((not lo or lo <= (hi or stamp)) and (not hi or hi <= stamp), '历史范围不符')
    seen, conflicts = {}, set()
    for row in rows:
        try:
            if _dayruns_plan(row) != plan:
                stats['其他计划记录数'] += 1
                continue
            key = _dayruns_run(row)
            digest = _fp(row)
            if key not in seen:
                seen[key] = (digest, row)
            elif seen[key][0] == digest:
                stats['重复记录数'] += 1
            else:
                conflicts.add(key)
        except (ValueError, TypeError, RecursionError, OverflowError):
            stats['历史异常记录数'] += 1
            # A bad alias cannot make a conflicting copy disappear.
            if isinstance(row, dict):
                conflicts.update(row[k] for k in ('运行标识', 'run_id', 'id') if isinstance(row.get(k), str))
    stats['同号冲突数'] = len(conflicts.intersection(seen))
    selected = {}
    for key, (_, row) in seen.items():
        if key in conflicts:
            continue
        try:
            item = _clientmap_run_record(row, {plan}, stamp)
            began = _clientmap_date(item['开始时间'])
            _board_check((not lo or lo <= began) and (not hi or began <= hi), '开始时间超出历史范围')
            if not start <= began < end:
                stats['窗口外记录数'] += 1
                continue
            finish = _clientmap_date(item['结束时间']) if '结束时间' in item else None
            if finish and finish >= end:
                stats['跨界未结数'] += 1
                finish = None
                item['状态'] = '未知'
                item.pop('errorCode', None)
            selected[key] = (began, finish, item, row)
        except (ValueError, TypeError, RecursionError, OverflowError):
            stats['历史异常记录数'] += 1
    total = get(data, '总条数 total')
    more = get(data, 'hasMore has_more', _clientmap_flag)
    pages = get(data, '分页完整 pages_complete', _clientmap_flag)
    whole = bool(lo and hi and get(data, '清单完整 complete', _clientmap_flag) is True
                 and (more is False or pages is True) and more is not True and pages is not False
                 and count(total) and total == len(seen)
                 and not stats['其他计划记录数'] and not stats['历史异常记录数'] and not conflicts)
    stats['历史范围完整'] = bool(whole and lo <= start and hi >= end)
    stats['历史状态'] = '窗口完整' if stats['历史范围完整'] else '部分覆盖'
    if rows and not selected and not (whole or stats['窗口外记录数']):
        stats['历史状态'] = '未核实'
    return selected, stamp, (lo, hi) if whole else None


def _dayruns_counts(items, known):
    def number(n):
        return n if known else None

    return dict(记录数=number(len(items)),
                成功数=number(sum(r['状态'] == '成功' for r in items)),
                失败数=number(sum(r['状态'] == '失败' for r in items)),
                取消数=number(sum(r['状态'] == '取消' for r in items)),
                执行中数=number(sum(r['状态'] == '执行中' for r in items)),
                终态未核数=number(sum(r['状态'] in ('未知', '执行中') for r in items)),
                限流失败数=number(sum(r['状态'] == '失败' and r.get('errorCode') == 'automation-rate-limited'
                                  for r in items)),
                重启中断标记数=number(sum(r.get('errorCode') == 'restart_interrupted' for r in items)))


def _dayruns_hours(selected, span, start, end, asof):
    from datetime import timedelta
    hour = timedelta(hours=1)
    elapsed = max(0, (min(end, asof) - start) // hour)
    known = set()
    if span:
        lo, hi = span
        known = {i for i in range(elapsed) if lo <= start + hour*i and start + hour*(i+1) <= hi}
    unknown, triggered, succeeded = set(), set(), set()
    for began, _, item, _ in selected.values():
        slot = (began - start) // hour
        if slot >= elapsed:
            continue
        if item['触发来源'] == '未知':
            unknown.add(slot)
        if item['触发来源'] == '定时':
            triggered.add(slot)
            if item['状态'] == '成功':
                succeeded.add(slot)
    # Positive evidence is usable with partial pages. Absence requires an entire, unambiguous hour.
    determined = (known - unknown) | triggered
    return dict(已结束小时数=elapsed, 可判定小时数=len(determined), 未核小时数=elapsed-len(determined),
                定时触发覆盖小时数=len(triggered), 定时成功覆盖小时数=len(succeeded),
                可判定未见定时小时数=len(determined-triggered))


def _dayruns_origin(value):
    names = {'客户端运行用量': '客户端运行用量', 'client_usage': '客户端运行用量',
             '服务商用量明细': '服务商用量明细', 'provider_usage': '服务商用量明细'}
    _board_check(isinstance(value, str) and value in names, '计量来源未核实')
    return names[value]


def _dayruns_values(row, source):
    get = _clientmap_get
    declared = get(row, '来源 source', _dayruns_origin)
    _board_check((source or declared) and (not source or not declared or declared == source)
                 and get(row, '估算 estimated is_estimate', _clientmap_flag) is not True,
                 '缺少实际计量依据')

    def integer(value):
        _board_check(count(value) and value < 2**63, '计量值须为非负整数')
        return value

    inp = get(row, '输入 input_tokens prompt_tokens', integer)
    out = get(row, '输出 output_tokens completion_tokens', integer)
    cached = get(row, '缓存 cached_tokens cached_input_tokens', integer)
    total = get(row, '总量 total_tokens', integer)
    if inp is not None and out is not None:
        _board_check(total is None or total == inp+out, '总量与输入输出矛盾')
        total = inp+out
    _board_check(any(x is not None for x in (inp, out, cached, total))
                 and (inp is None or cached is None or cached <= inp)
                 and (total is None or max(inp or 0, cached or 0)+(out or 0) <= total),
                 '缓存、输入输出或总量不符')
    return inp, out, cached, total


def _dayruns_usage(usage, selected, stamp, plan, asof, observed):
    get = _clientmap_get
    seen, conflicts, rejected = {}, set(), set()
    bad = repeated = skipped = 0
    supplied = usage is not None

    def add(key, row, source, when, embedded):
        nonlocal bad, repeated
        try:
            began, finish, _, _ = selected[key]
            job = get(row, '任务标识 automation_id task_id', _clientmap_token, not embedded)
            token = get(row, '运行标识 run_id id', _clientmap_token, not embedded)
            time = get(row, '开始时间 started_at start_at', _clientmap_date, not embedded)
            read_at = get(row, '读取时间 read_at observed_at', _clientmap_date) or when
            closed = get(row, '结束时间 finished_at ended_at end_at', _clientmap_date)
            _board_check(job in (None, plan) and token in (None, key) and time in (None, began)
                         and finish and closed in (None, finish) and finish <= read_at <= when,
                         '用量与运行范围不符')
            values = _dayruns_values(row, source)
            if key not in seen:
                seen[key] = values
            elif values == seen[key]:
                repeated += 1
            else:
                conflicts.add(key)
        except (ValueError, TypeError, RecursionError, OverflowError):
            rejected.add(key)
            bad += 1

    for key, (_, _, _, row) in selected.items():
        if row.get('用量') is None and row.get('usage') is None:
            continue
        supplied = True
        try:
            detail = get(row, '用量 usage', required=True)
            _board_check(get(row, '估算 estimated is_estimate', _clientmap_flag) is not True,
                         '运行附带用量为估算值')
            source = get(row, '用量来源 usage_source', _dayruns_origin)
            add(key, detail, source, stamp, True)
        except (ValueError, TypeError, RecursionError, OverflowError):
            rejected.add(key)
            bad += 1
    if usage is not None:
        try:
            when, rows = _dayruns_rows(usage, '用量记录 records usage', asof)
            source = get(usage, '来源 source', _dayruns_origin)
            _board_check(get(usage, '估算 estimated is_estimate', _clientmap_flag) is not True
                         and get(usage, '任务标识 automation_id task_id', _clientmap_token) in (None, plan),
                         '用量清单未核实')
            for row in rows:
                try:
                    key = _dayruns_run(row)
                    if _dayruns_plan(row) != plan or key not in selected:
                        skipped += 1
                        continue
                    add(key, row, source, when, False)
                except (ValueError, TypeError, RecursionError, OverflowError):
                    if isinstance(row, dict):
                        rejected.update(row[k] for k in ('运行标识', 'run_id', 'id') if isinstance(row.get(k), str))
                    bad += 1
        except (ValueError, TypeError, RecursionError, OverflowError):
            bad += 1
    # A second, contradictory reading must never make the cheaper amount look reliable.
    conflicts.update(rejected.intersection(seen))
    fields = ('输入', '输出', '缓存', '总量')
    sums, coverage = {}, {}
    for i, name in enumerate(fields):
        values = [v[i] for k, v in seen.items() if k not in conflicts and v[i] is not None]
        sums[name] = sum(values) if values else None
        coverage[name] = len(values)
    n = coverage['总量']
    state = '来源不可得' if not supplied else '未核实'
    if any(coverage.values()):
        state = '已观测运行全覆盖' if n and n == observed else '部分覆盖'
    return dict(状态=state, 覆盖运行数=n, 已观测运行数=observed, 字段覆盖运行数=coverage,
                平均每次=round(sums['总量']/n, 2) if n else None, 重复记录数=repeated,
                同号冲突数=len(conflicts), 未匹配数=skipped, 未核数=bad,
                口径='只汇总各字段有实测值的运行。缓存已包含在输入中。平均每次只按已核总量的运行计算。', **sums)


def _dayruns_measure(history, usage, plan_id, start, end, asof):
    """All times are aware. The launch window is half-open, in elapsed (UTC) hours."""
    from datetime import datetime, timedelta, timezone
    _board_check(all(isinstance(t, datetime) and t.utcoffset() is not None for t in (start, end, asof)),
                 '时间须带时区')
    start, end, asof = (t.astimezone(timezone.utc) for t in (start, end, asof))
    _board_check(timedelta(0) < end-start <= timedelta(hours=24), '统计窗口须为正且至多二十四小时')
    stats = dict(历史状态='来源不可得' if history is None else '未核实', 历史范围完整=False,
                 其他计划记录数=0, 历史异常记录数=0, 重复记录数=0, 同号冲突数=0, 窗口外记录数=0, 跨界未结数=0)
    selected, stamp, span = {}, None, None
    if history is not None:
        try:
            selected, stamp, span = _dayruns_history(history, plan_id, start, end, asof, stats)
        except (ValueError, TypeError, RecursionError, OverflowError):
            stats['历史异常记录数'] += 1
    known = bool(selected or stats['历史范围完整'])
    items = [item for _, _, item, _ in selected.values()]
    all_runs = _dayruns_counts(items, known)
    by = {kind: _dayruns_counts([r for r in items if r['触发来源'] == kind], known)
          for kind in ('定时', '补跑', '手动', '未知')}
    timer = by['定时']
    stats.update(已观测触发数=all_runs['记录数'], 已观测成功数=all_runs['成功数'],
                 定时次数=timer['记录数'], 定时成功次数=timer['成功数'], 定时失败次数=timer['失败数'],
                 定时限流次数=timer['限流失败数'], 限流失败数=all_runs['限流失败数'],
                 重启中断标记数=all_runs['重启中断标记数'], 终态未核数=all_runs['终态未核数'],
                 补跑次数=by['补跑']['记录数'], 手动次数=by['手动']['记录数'], 来源不明次数=by['未知']['记录数'],
                 按来源=by, Token=_dayruns_usage(usage, selected, stamp, plan_id, asof, all_runs['记录数']),
                 **_dayruns_hours(selected, span, start, end, asof))
    return stats
