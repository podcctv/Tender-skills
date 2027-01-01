# Read-only diagnostics. No grant, no upload, no client state mutation.
def _depot_paused(data,ident,cadence,diff):
    if not diff.get('清单完整') or not diff.get('提示词逐字一致'):return
    wanted=_schedule_result(argparse.Namespace(action='plan',cadence=cadence),ident)
    plans=wanted.get('计划',[wanted])
    if len(plans)!=1 or diff.get('差异列表')!=[dict(计划序号=1,字段='启用')]:return
    name=plans[0]['名称']
    rows=data['任务']
    if not all(isinstance(j,dict) and present(j.get('任务标识')) and isinstance(j.get('名称'),str)
               and isinstance(j.get('提示词'),str) for j in rows):return
    if len({j['任务标识'] for j in rows})!=len(rows):return
    matches=[j for j in rows if j['名称'].startswith(name) or name in j['提示词'] or
             (j.get('工作空间')==ident['工作空间'] and 'batch.py auto tick' in j['提示词'])]
    if len(matches)!=1 or matches[0]['启用'] is not False:return
    return dict(状态='原计划已暂停',任务标识列表=[matches[0]['任务标识']],周期分钟=plans[0]['周期分钟'],
                单项周期分钟=plans[0]['周期分钟'],允许自动恢复=False)


def _depot_local(folder,plan,results,region,state,known=None):
    # Local candidates are not new files. Size/hash equivalence is not proof of a current remote file.
    groups={x['检索组'] for x in plan['地区与检索组'] if x['地区']==region}
    own={x['版本号'] for x in results['文件版本'] if x.get('发文地区')==region}
    items,skipped=team_candidates(folder,results)
    docs=[json.loads(row['数据'])['文件'] for row in state['索引头'].values()]
    existing={d[key] for d in docs for key in ('摘要值','封装摘要','源摘要') if d.get(key)}
    same=[it for it in items if it['版本号'] in own and it['摘要值'] in existing]
    need=[it for it in items if it['版本号'] in own and it['摘要值'] not in existing]
    first=sorted(need,key=lambda x:(bool(x.get('附件号')),x['版本号'],x['附件号']))[:3]
    return dict(包含采购专项='Q-E06' in groups,本区版本数=len(own),本区合格候选数=len(need)+len(same),
                索引同摘要数=len(same),需查重新件数=len(need),待查重编号=[x['附件号'] or x['版本号'] for x in first],
                资格未过或复用数=sum(x['版本号'] in own for x in skipped),
                未批准公开数=sum(x.get('公开归档') is not True and x.get('版本号') in own
                              for tab in ('文件版本','附件') for x in results[tab]),
                上次未入索引数=len(known['未入索引']) if known and '未入索引' in known else None,
                上次上传恢复数=len(known['上传恢复']) if known and '上传恢复' in known else None,
                说明='候选数按本机摘要去重，先核实版本、远端实物与新鲜查重，不直接上传')


def _depot_status(result,rows,delta=None):
    local=result.get('本机巡检',{})
    tab=local.get('归档候选',{})
    paused=result.get('计划暂停') is True
    notes=[]
    if paused:notes.append('原计划暂停，须负责人核准恢复原计划，禁止按下次时间推断触发')
    elif not result.get('计划核对',{}).get('已核实'):notes.append('定时计划未核实')
    if local.get('执行窗口占用'):notes.append('执行窗口被占用，等待当前轮自然结束')
    if result.get('待确认写入数') or local.get('待回读事件'):notes.append('先核对原写入与回执')
    if result.get('本人在办数')==0:notes.append('暂无本人执行中任务，先核对分配与领取状态')
    if result.get('租期','').startswith('已到期'):notes.append('租期已到，须重新核权')
    if '未通过' in local.get('断点',''):notes.append('断点未核实，静止后用 evidencecare inspect 只读定位，不改摘要')
    if tab.get('上次未入索引数') or tab.get('上次上传恢复数'):notes.append('上次有未对账项，先完整回读团队目录和上传票')
    if tab.get('包含采购专项') is False:notes.append('不含 Q-E06，采购旁查不进入本任务')
    if tab.get('需查重新件数'):notes.append('有合格候选，优先用最新目录执行 collab plan，逐件申请许可')
    if tab.get('未批准公开数'):notes.append('未获公开许可的资料只保留本地')
    d=delta if delta and delta.get('已核前缀') is True else {}
    kinds=d.get('分类行数',{})
    tail=rows[-d['新增行数']:] if d.get('新增行数') else []
    actions=Counter(r.get('动作') for r in tail if r['类型']=='任务')
    if d.get('新增行数') and not kinds.get('原件') and (actions['续期'] or kinds.get('异常')):
        notes.append('总表有活动但无新增原件登记，先查断点、公开许可、实物和回执')
    if local.get('异常包总表未见数'):notes.append('未见异常包由原端按原号对账，禁止重发已见行')
    return dict(新增续期行=actions['续期'] if d else None,新增发布行=actions['发布'] if d else None,
                新增草稿行=kinds.get('草稿',0) if d else None,新增反馈明细数=d.get('异常类明细数'),
                已登记索引数=result['索引记录数'],总表原件历史行=sum(r['类型']=='原件' for r in rows),
                新增总表行=d.get('新增行数'),新增原件登记行=kinds.get('原件',0) if d else None,
                新增异常行=kinds.get('异常',0) if d else None,
                直接写入许可=False,实时实物数=None,待处理=notes,
                说明='总表行数、登记行、远端实物分开统计。无已核前缀不推算增量，实物另查 shelf inspect。')

def _depot_dispatch(state,result):
    """Owner-only aggregate. Reuse the formal dispatcher without exporting identities or free text."""
    local=result.get('本机巡检',{})
    blocks=[]
    if result.get('计划暂停'):blocks.append('原计划暂停')
    if not result.get('计划核对',{}).get('已核实'):blocks.append('自动巡检未核实')
    if local.get('执行窗口占用'):blocks.append('本机巡检在途')
    if result.get('待确认写入数') or local.get('待回读事件') or local.get('异常包同号冲突数'):
        blocks.append('写入待核')
    if '未通过' in local.get('断点',''):blocks.append('断点待核')
    # Only count the owner in single-device mode. A member list is not transmission permission.
    args=argparse.Namespace(to=None,capacity=1,timeout_minutes=120,report=None)
    cohort=state if result['多人协作'] else {**state,'人员':{state['负责人']:state['人员'][state['负责人']]}}
    view=_dispatch_plan(args,cohort,_board_time(),bool(blocks))
    jobs=list(state['现状'].values())
    return dict(状态='负责人预览，未发布',每人上限=1,已登记人数=len(state['人员']),
        本模式参排人数=len(cohort['人员']),待发布优先级=dict(Counter(j['优先级'] for j in state['待发'].values())),
        在办状态=dict(Counter(j['状态'] for j in jobs)),待评判数=sum(j['状态'] in ('待验收','受阻') for j in jobs),
        按原端续做数=sum(j['状态']=='执行中' for j in jobs),
        待核线索数=sum(r['结果'] not in state['索引头'] for r in state['线索']),
        容量已满人数=sum(v>=1 for v in view['当前未结'].values()),本轮可建议数=len(view['可分发']),
        暂缓数=len(view['暂缓']),暂缓条件=blocks,实际发布数=0,允许自动派单=False,
        说明='限于本机可见信息。先处理验收、受阻、到期与反馈，再按地区和容量预览。跨端须另核计划和收件。')
