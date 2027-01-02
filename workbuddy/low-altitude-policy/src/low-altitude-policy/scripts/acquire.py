"""Public read-only diagnostics. Browser and network access require explicit consent.
A separate owner-only path can fetch one prechecked primary PDF under an existing ticket."""
_acq_bids=('采购','公告列表','政府采购')
_acq_scope=('栏目','详情','附件对照','PDF对照','网关核对')+_acq_bids
_acq_caac='https://www.caac.gov.cn/xxgk/fdzdgknr/gfxwj/art/2025/art_912095498.html'
_acq_caac_sha='f555b820a653b19f7400724ee9d9883babd9295bc067ecfeaaaee54572858f10'


def _acq_parser(sub):
    modes=sub.add_parser('acquire',help='按公开清单串行取数、受限补查、独立复核').add_subparsers(dest='action',required=True)
    for name in ('selftest','inspect','shortlist','sample','plan','run','verify','compare'):
        p=modes.add_parser(name,allow_abbrev=False)
        if name=='selftest':continue
        if name=='compare':
            p.add_argument('--folder',type=Path,required=True)
            p.add_argument('--reference',type=Path,required=True)
            p.add_argument('--sha256',required=True)
            mode=p.add_mutually_exclusive_group()
            mode.add_argument('--live',action='store_true')
            mode.add_argument('--verify',action='store_true')
            p.add_argument('--expect')
            p.add_argument('--out',type=Path)
            continue
        if name=='shortlist':
            p.add_argument('--input',type=Path,required=True)
            p.add_argument('--sha256',required=True)
            p.add_argument('--page',required=True)
            p.add_argument('--kind',choices=('栏目','详情'),required=True)
            continue
        if name=='inspect':
            p.add_argument('--input',type=Path,required=True)
            p.add_argument('--sha256',required=True)
            p.add_argument('--page',required=True)
            p.add_argument('--kind',choices=('栏目','详情','政府采购'),required=True)
            p.add_argument('--keyword')
            p.add_argument('--code',default='330600')
            continue
        if name=='verify':
            p.add_argument('--folder',type=Path,required=True)
            continue
        if name=='sample':
            p.add_argument('--profile',choices=('city','central','bid','draft','transport'),required=True)
            p.add_argument('--out',type=Path,required=True)
            continue
        p.add_argument('--input',type=Path,required=True)
        p.add_argument('--source-host',action='append',required=True)
        p.add_argument('--prior',type=Path,action='append',default=[])
        if name=='plan':continue
        p.add_argument('--expect',required=True)
        p.add_argument('--live',action='store_true',required=True)
        p.add_argument('--out',type=Path,required=True)
        for k in ('node','core','chromium'):p.add_argument('--'+k,type=Path)


def _acq_sample(name):
    def row(id,group,kind,url,**kwargs):
        return dict(id=id,group=group,kind=kind,urls=[url],**kwargs)
    if name=='transport':
        sample=_acq_sample('city')
        return dict(sample,items=sample['items'][:1])
    items={
        'central':[row('national','Q-B02','附件对照',_acq_caac,
                       keyword='民用无人驾驶航空器事件信息管理办法',sha256=_acq_caac_sha)],
        'draft':[row('draft','Q-B02','PDF对照',
                     'https://minyi.zjzwfw.gov.cn/dczjnewls/upload/attachment/8a8e77ff7c0a485aac578ff72092b785.pdf',
                     sha256='be31d07b1743b98759dd06a68879032d2fb8fd1e99d3abe6b4cf87ceecd64a66')],
        'city':[row('transport','Q-B02','栏目','https://jtj.sx.gov.cn/col/col1229265925/dkjjzcwj/index.html',keyword='低空'),
                row('gazette','Q-F01','栏目','https://www.sx.gov.cn/sxszwgk/zfgb/index.html',keyword='公报')],
        'bid':[row('result','Q-E06','政府采购','https://www.ccgp.gov.cn/cggg/dfgg/zbgg/202507/t20250716_24976860.htm'),
               row('list','Q-E06','公告列表','https://www.sxcfjt.net/notice/index.html')]+[
               row('known'+n,'Q-E06','采购','https://www.sxcfjt.net/notice/detail.html?id='+n)
               for n in ('1227','1235','1226')]
    }[name]
    return dict(code='000000' if name=='central' else '330600',year=2026,items=items)


def _acq_plan(obj,hosts):
    check=_board_check
    check(type(obj) is dict and set(obj)=={'code','year','items'} and
          type(obj['items']) is list and 1<=len(obj['items'])<=10,'一次仅核一地 1 至 10 个目标')
    _collect_scope(obj['code'],obj['year'])
    check(hosts and len(hosts)==len(set(hosts))<=16,'逐个列出已批准的完整主机，不得重复')
    ids=set();seen=set();sites=set()
    for r in obj['items']:
        check(type(r) is dict and r.get('kind') in _acq_scope and
              all(type(k) is str for k in r.keys()),'目标类型不支持')
        kind=r['kind']
        required={'id','group','kind','urls'}
        if kind in ('栏目','详情','附件对照','网关核对'):required.add('keyword')
        if kind in ('PDF对照','附件对照'):required.add('sha256')
        if kind=='网关核对':
            required.add('gateway')
            if 'sha256' in r:required.add('sha256')
        if 'resources' in r:required.add('resources')
        check(set(r)==required and all(type(v) is str for k,v in r.items() if k not in ('urls','resources')) and
              re.fullmatch('[A-Za-z][A-Za-z0-9_-]{0,31}',r['id']) and r['id'] not in ids and
              r['group'] in _guide_terms() and type(r['urls']) is list and 1<=len(r['urls'])<=3,
              '目标字段、组或编号不符，每个目标最多两个备选')
        ids.add(r['id'])
        if 'keyword' in r:
            check(re.fullmatch(r'[\w（）()〔〕《》、·—-]{2,100}',r['keyword']) and not _discovery_sensitive(r['keyword']),
                  '请给出公开标题关键词')
        if 'sha256' in r:check(re.fullmatch('[0-9a-f]{64}',r['sha256']),'对照只接受已独立核实的完整摘要')
        if 'resources' in r:
            check(kind in ('栏目','详情','附件对照','网关核对') and len(r['urls'])==1 and
                  type(r['resources']) is list and r['resources'],'明确动态来源只核单一页面')
            page=r['urls'][0]
            _browser_inputs(page,[urlsplit(_real_url(page)).netloc],None,False,r['resources'])
            for u in r['resources']:
                check(_real_url(u) not in seen,'重复资源')
                seen.add(u)
        if kind=='网关核对':
            check(obj['code']=='330600' and len(r['urls'])==1 and r['gateway'] not in seen,'网关核对限绍兴单页单附件')
            _real_gateway(r['gateway'],r['urls'][0])
            seen.add(r['gateway'])
        for url in r['urls']:
            _real_url(url)
            host=urlsplit(url).netloc
            if kind in _acq_bids:
                key=_collect_url(dict(code=obj['code'],group=r['group'],kind=kind,url=url))
                check(len(r['urls'])==1,'不同采购公告需按不同编号独立核对')
            else:
                check(host.endswith('.gov.cn') and host not in _govproc_hosts,'仅限政务入口，采购走专用适配')
                key=url
            check(host in hosts and key not in seen,'未授权主机或重复目标')
            sites.add(host);seen.add(key)
    check(sites==set(hosts) and len(seen)<=16,'主机须与清单完全一致，合计不超过 16 个入口')
    return dict(目标数=len(ids),入口数=len(seen),授权主机=sorted(sites),清单号=_fp(obj),允许自动归档=False)


def _acq_pdf(path,receipt):
    if not (receipt.get('状态')=='OK' and receipt.get('HTTP')==200 and
            receipt.get('类型') in ('application/pdf','application/octet-stream','application/x-pdf')):
        return False
    raw=path.read_bytes()
    return (len(raw)==receipt.get('响应字节') and hashlib.sha256(raw).hexdigest()==receipt.get('摘要')
            and raw.startswith(b'%PDF-') and raw.rstrip().endswith(b'%%EOF')
            and not _content_warning({'路径':'check.pdf'},raw[:65536],raw[-65557:]))


def _acq_text(data,page=None):
    """Never run stored scripts or propagate page instructions into the command plan."""
    from html.parser import HTMLParser
    class Visible(HTMLParser):
        def __init__(self):
            super().__init__()
            self.parts=[];self.hide=[];self.links=set();self.ambiguous=False
        def handle_starttag(self,t,attrs):
            if page and t=='base':self.ambiguous=True
            if t in ('meta','input','link','base','img','hr','br','embed','wbr','source'):return
            a=dict(attrs)
            if (self.hide and t==self.hide[-1]) or t in ('script','style','template','noscript','head','textarea','svg') or (
                    'hidden' in a or a.get('aria-hidden')=='true' or
                    re.search(r'display\s*:\s*none|visibility\s*:\s*hidden',a.get('style') or '',re.I)):
                self.hide.append(t)
            if page and not self.hide and t=='a':
                from urllib.parse import urljoin
                href=a.get('href') or ''
                if re.search(r'(?i)document/download',href):
                    try:
                        if len([n for n,v in attrs if n=='href'])!=1 or re.search(r'[\x00-\x20\\]',href):
                            raise ValueError
                        self.links.add(_real_gateway(urljoin(page,href),page))
                    except ValueError:self.ambiguous=True
        def handle_endtag(self,t):
            if self.hide and self.hide[-1]==t:self.hide.pop()
        def handle_data(self,s):
            if not self.hide:self.parts.append(s)
    try:raw=data.decode('utf-8-sig')
    except UnicodeDecodeError:raw=data.decode('gb18030')
    doc=Visible();doc.feed(raw);doc.close()
    text=_discovery_clean(' '.join(doc.parts))
    title=re.search(r'<title\b[^>]{0,200}>([^<]{0,300})',raw,re.I)
    blocked=bool(re.search(r'请输入验证码|请完成验证|安全验证|访问受限|访问被拒|访问被禁止|人机验证|请先登录|请登录后|登陆后访问|captcha|access\s*denied|forbidden|^登录|^用户登录|^sign\s*in\b|^log\s*in\b',
                           ((title[1].strip()+' ') if title else '')+text[:480],re.I) or
                 re.search(r'<input\b[^>]{0,512}type\s*=\s*["\x27]?password',raw,re.I))
    if page:return sorted(doc.links) if not (doc.ambiguous or blocked) else []
    return text,blocked


def _acq_scan(data,url,r):
    text,blocked=_acq_text(data)
    if blocked:return dict(结果='CHALLENGE')
    scan=_feedback_scanner()(data,url)
    if scan['类型']=='受阻':return dict(结果='CHALLENGE')
    if scan['类型']=='跳转待核' or scan['存在基址标签']:return dict(结果='REDIRECT')
    hit=_discovery_clean(r['keyword']) in text
    files=scan['附件候选']
    gateways=_acq_text(data,url) if urlsplit(url).netloc=='jtj.sx.gov.cn' else []
    hints=dict(页面类型=scan['类型'],网关候选=gateways,关键词命中=hit,可见字数=len(text),记录数=scan['记录数'],
               附件候选=files,待核附件数=scan['需现场核附件'],下一页候选=scan['下一页候选'],末页确认=False)
    if (hit and gateways and r['kind'] in ('网关核对','详情') and not scan['正文初始隐藏']
            and len(text)>=15 and not re.search(r'征求意见稿|草案|仅供参考|不予公开|内部资料',text)):
        return dict(hints,结果='PAGE')
    if scan['正文初始隐藏'] or scan['类型']=='动态壳' or (
        (not hit or (not files and r['kind']=='附件对照') or (not scan['记录数'] and r['kind']=='栏目'))
        and (len(text)<100 or scan['需现场核附件'] or scan['需现场核记录'])
        and re.search(rb'(?i)<script|<iframe|hanweb|ajaxpage',data)):
        return dict(hints,结果='DYNAMIC')
    if not hit:return dict(hints,结果='SUBJECT')
    if r['kind']=='栏目':
        return dict(hints,结果='LIST' if scan['类型']=='列表' and scan['记录数'] else 'EMPTY')
    if re.search(r'征求意见稿|草案|仅供参考|不予公开|内部资料',text):
        return dict(hints,结果='DRAFT')
    if scan['类型']!='单篇' or len(text)<15:return dict(hints,结果='EMPTY')
    return dict(hints,结果='PAGE')


def _acq_column(view,url,data,visible=None):
    # A seal proves preservation. A generic link count does not prove a list.
    if url!=_city_transport or view['结果'] in ('CHALLENGE','REDIRECT','DRAFT'):return view
    info=_column_audit(url,data,visible)
    view['本栏核对']=info
    n=info['本栏文章数'] if visible is None else info['可见本栏数']
    view['通用记录数']=view.get('记录数',0)
    view['记录数']=n
    if not n:
        view['结果']='DYNAMIC' if re.search(rb'(?i)<script|<iframe|hanweb|ajaxpage',data) else 'EMPTY'
    elif view.get('关键词命中') and view['结果'] in ('DYNAMIC','LIST','EMPTY'):
        view['结果']='LIST'
    return view


def _acq_failure(code):
    return {
        'DENIED':'停止该来源，核公开权限或查其他已批准来源',
        'CHALLENGE':'登录或验证受限，不更换客户端重试',
        'LIMITED':'停止同站，遵守 Retry-After，届时先复核',
        'SERVER':'服务异常，退避后先复核来源',
        'NETWORK':'核网络、证书与可用公开入口，不推定源站拒绝',
        'TIMEOUT':'连接超时，后续窗口先复核',
        'STORAGE':'检查本机空间与留存完整性，不重复发起',
        'REDIRECT':'核对发布页、首跳、落点与授权，不自动跟随',
        'MISSING':'回发文机关或公报按全称、文号另查',
        'PARTIAL':'分段或截断，保留缺件，禁止据此复用',
        'EMPTY':'核可见内容、栏目类型和真实边界',
        'SUBJECT':'未命中目标，按标题及文号交叉查找',
        'DYNAMIC':'需核本机浏览器、动态列表和内嵌来源',
        'BROWSER':'浏览器未成功，检查本机依赖与载入证据',
        'DRAFT':'草案或受限文本，另查正式版',
        'ATTACHMENT':'未找到唯一明确的同源 PDF，核附件清单与发布机关',
        'CHANGED':'内容版本与对照不符，保留差异，不覆盖旧件',
        'FORMAT':'格式、内容或摘要异常，核原始响应',
        'PARSE':'已保存原文，先离线复核模板和字段，不再次请求',
        'HELD':'当前来源处于暂停或待核状态，先核原始原因',
        'PDF_PENDING':'已取到网关文件，待核逐页文本、文号、权限和正式发布关系，禁止直接归档',
        'REUSED':'已有请求记录，本次跳过，内容和时效仍待核'
    }.get(code,'保留实际响应，核实状态后再查')


def _acq_wait(row):
    from datetime import timedelta
    if row.get('等待值异常'):return '需人工确认'
    if row.get('状态') not in ('LIMITED','TIMEOUT','SERVER') and 'Retry-After' not in row:return ''
    stamp=_board_deadline(row['读取时间'])
    delay=timedelta(minutes=15 if row['状态']=='LIMITED' else 5)
    try:return max(stamp+delay,_retryqueue_delay(row,stamp)).isoformat()
    except (ValueError,OverflowError,TypeError):return '需人工确认'


def _acq_primary(a,folder,binding,job,order,rows,m,slot,lease):
    """Only after current take+lookup. One exclusive attempt per live ticket, even on failure."""
    import time
    info=read(_evidencecare_path(folder/a.candidate))
    _newdoc_precheck(m,info)
    url=info['原文链接']
    _real_url(info['详情链接'])
    gateway='/document/download?' in url
    if gateway:
        _board_check(a.action=='scout' and a.allow_gateway,'本票未批准此网关')
        _real_gateway(url,info['详情链接'])
    else:_real_url(url)
    check=_board_check
    check(a.detail and a.detail_sha256 and urlsplit(url).netloc in m['来源主机']
          and urlsplit(info['详情链接']).netloc in m['来源主机'],'缺详情路径、摘要或非核准地址')
    raw,_=_discovery_read(folder,a.detail,a.detail_sha256,False)
    text=_discovery_portal(raw,info)
    check(not _acq_text(raw)[1] and all(_discovery_clean(info[k]) in text for k in ('标题','制发机关','本件文号')),
          '可见详情、文号或机关不符，暂停下载')
    stamp=_board_time()
    check(lease[1]-time.time()>120 and (_board_deadline(slot['指令截止'])-stamp).total_seconds()>120,
          '栏目票或指令余时不足')
    _intake_context(a,binding,job,order,rows,folder,reserve=True)
    return _acq_transfer(folder,m,slot['采集号'],info,a.detail_sha256,
                         lambda path:_real_get(url,path,gateway_page=info['详情链接']) if gateway else _real_get(url,path))


def _acq_transfer(folder,m,nonce,info,digest,fetch):
    """One exclusive receipt format for the ordinary and article-bound transports."""
    check=_board_check
    stamp=_board_time()
    path=_collect_path(folder/'evidence'/('fetch-'+nonce))
    stampfile=_newdoc_fetchmark(m,nonce)
    check(not stampfile.exists() and not stampfile.with_suffix('.ok.json').exists() and not path.exists(),'本票已发起取数，保留原请求并对账，禁止重取')
    note=dict(身份摘要=_fp(info),详情摘要=digest,请求时间=stamp.isoformat())
    write(stampfile,note)
    path.mkdir(mode=0o700,exist_ok=False)
    write(path/'请求.json',note)
    evidence=path/'response.bin'
    note=fetch(evidence)
    valid=_acq_pdf(evidence,note) and note['响应字节']<=24*1024**2
    result=dict(已发起下载=True,已取得原件=valid,允许上传=False,已登记=False,下载核对=note,
                下一步='按实物逐页核验，再由 cycle record 留证' if valid else _acq_failure(note['状态']))
    if valid:
        pdf=path/'main.pdf'
        with pdf.open('xb') as f:f.write(evidence.read_bytes())
        facts=file_facts(folder,pdf.relative_to(folder).as_posix())
        check(facts['摘要值']==note['摘要'],'落盘文件变化，保留现场')
        result.update(原件路径=facts['路径'],摘要值=note['摘要'],大小=note['响应字节'])
    else:
        result['可核对主件']=False
        if note['状态']=='OK':result['下一步']='响应非完整主件或超过 24 MiB，保留本次原始响应'
    write(path/'结果.json',result)
    write(stampfile.with_suffix('.ok.json'),dict(凭据摘要=_fp([read(stampfile),result])))
    result.update(下载凭据=(path/'结果.json').relative_to(folder).as_posix(),可核对主件=False)
    return result


def _acq_files(root):
    """Only names and file hashes, no raw page or contact details in the summary."""
    result={}
    for p in sorted(root.rglob('*')):
        _collect_path(p)
        if p.is_dir() or p==root/'seal.json':continue
        _board_check(p.is_file() and p.stat().st_size<=40*1024**2,'核对目录有异常文件')
        result[p.relative_to(root).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
    return result


def _acq_verify(root):
    root=_collect_path(root)
    seal=_learn_read(root/'seal.json')
    check=_board_check
    check(type(seal) is dict and set(seal)=={'files','sha256'} and
          _fp(seal['files'])==seal['sha256'] and _acq_files(root)==seal['files'],
          '留存不完整或变化，停止复用')
    report=_learn_read(root/'summary.json')
    events=_learn_read(root/'attempts.json')
    obj=_learn_read(root/'plan.json')
    check(report['清单号']==_fp(obj) and report['动作数']==len(events) and not report['允许自动归档']
          and not report['总表已更改'] and not report['末页确认'],'核对口径异常')
    for i,e in enumerate(events,1):
        check(e['序号']==i and e['结果']!='START','未完成或次序异常')
        if e.get('摘要'):
            check(e['路径'] in seal['files'] and e['摘要']==seal['files'][e['路径']]
                  and _guard_path(root/e['路径']).stat().st_size==e['响应字节'],'原始证据不符')
    check(_acq_files(root)==seal['files'],'复核期间文件变化')
    return report,events,seal['sha256']


def _acq_host(url):
    site=urlsplit(url).netloc
    return 'www.sxcfjt.net' if site=='sxcfjt.net' else site


def _acq_history(prior):
    check=_board_check
    check(len(prior)<=8,'最多 8 份历史核对目录')
    held={};seen=set();ids=[]
    def merge(host,until):
        if until=='需人工确认' or (_board_deadline(until)>_board_time() and
             (host not in held or (held[host]!='需人工确认' and _board_deadline(held[host])<_board_deadline(until)))):
            held[host]=until
    for p in prior:
        summary,events,seal=_acq_verify(p)
        check(seal not in ids,'不可重复引入同一份历史')
        ids.append(seal)
        for e in events:
            if e['工具']=='跳过':continue
            url=e['网址']
            until=e.get('最早复查')
            if e.get('暂停同站'):merge(_acq_host(url),until or '需人工确认')
            if not until or until=='需人工确认':seen.add(url)
        for host,until in summary['暂停来源'].items():merge(host,until)
        seen.update(summary.get('历史已查',[]))
    return held,seen,ids


def _acq_bidding(data,url,r,code):
    kind=r['kind']
    if kind=='公告列表':
        n=len(_collect_listing(data))
        return dict(结果='LIST' if n else 'PARSE',记录数=n,末页确认=False)
    if kind=='政府采购':
        entry=_govproc_read(data,url,code)
        _pulse_private(entry)
        return dict(结果='CLUE' if entry.get('unverified') else 'NOTICE',公告阶段=entry['stage'])
    _notice_parse('D'+_fp(url)[:24],data)
    return dict(结果='NOTICE')


def _acq_execute(a,obj,plan,held,seen,prior):
    import time
    root=_collect_path(a.out)
    check=_board_check
    runtime=(a.node,a.core,a.chromium)
    check(not any(runtime) or all(runtime),'浏览器需要同时指定 Node、playwright-core 与内置 Chromium')
    root.mkdir(mode=0o700,exist_ok=False,parents=True)
    raw=root/'raw';raw.mkdir(mode=0o700)
    write(root/'plan.json',obj)
    history=sorted(seen)
    events=[];queue=[];targets=[];bids=[]
    good={'LIST','PAGE','MATCH','NOTICE','CLUE'}
    stopped={'DENIED','CHALLENGE','LIMITED','NETWORK','TIMEOUT','SERVER','STORAGE','INVALID','PARTIAL','LIMIT'}
    def snapshot():
        _fetchpublic_save(root/'attempts.json',events)
        _fetchpublic_save(root/'queue.json',queue)
    def start(r,url,tool):
        if events and tool!='跳过':time.sleep(2)
        e=dict(序号=len(events)+1,目标=r['id'],工具=tool,网址=url,结果='START',开始=_board_time().isoformat())
        events.append(e)
        snapshot()
        return e
    def end(e,code):
        e['结果']=code
        site=_acq_host(e['网址'])
        if code in stopped or e.get('等待值异常') or 'Retry-After' in e:
            e['暂停同站']=True
            e['最早复查']=_acq_wait(e) or '需人工确认'
            held[site]=e['最早复查']
        if code not in good:
            queue.append(dict(序号=e['序号'],目标=e['目标'],类别=code,网址=e['网址'],工具=e['工具'],
                              HTTP=e.get('HTTP'),摘要=e.get('摘要',''),时间=e.get('读取时间',e['开始']),下一步=_acq_failure(code),
                              最早复查=held.get(site,''),已另取=False))
        snapshot()
        return code
    def get(r,url,tool='HTTPS',gateway_page=''):
        host=urlsplit(url).netloc
        check(host in plan['授权主机'],'超出核准来源')
        if _acq_host(url) in held or url in seen:
            e=start(r,url,'跳过')
            end(e,'HELD' if _acq_host(url) in held else 'REUSED')
            return e,None
        seen.add(url)
        e=start(r,url,tool)
        path=raw/('%03d.bin'%e['序号'])
        e.update(_real_get(url,path,gateway_page=gateway_page))
        if e.get('摘要'):
            e['路径']=path.relative_to(root).as_posix()
            check(file_facts(root,e['路径'])['摘要值']==e['摘要'],'响应与落盘字节不一致')
        if e['状态']!='OK':
            end(e,e['状态'])
            return e,None
        return e,path
    def pdf(r,e,path):
        if not _acq_pdf(path,e):
            try:blocked=_acq_text(path.read_bytes()[:262144])[1]
            except (ValueError,UnicodeError,AssertionError):blocked=False
            return end(e,'CHALLENGE' if blocked else 'FORMAT')
        if 'sha256' in r and e['摘要']!=r['sha256']:return end(e,'CHANGED')
        dest=raw/('%03d.pdf'%e['序号'])
        with dest.open('xb') as f:f.write(path.read_bytes())
        check(hashlib.sha256(dest.read_bytes()).hexdigest()==e['摘要'],'原件副本改变')
        e['对照路径']=dest.relative_to(root).as_posix()
        return end(e,'MATCH' if 'sha256' in r else 'PDF_PENDING')
    def render(r,url):
        e=start(r,url,'内置Chromium')
        d=root/('B%03d'%e['序号'])
        res=_browser_capture(url,d,hosts=[urlsplit(url).netloc],node=a.node,playwright=a.core,chromium=a.chromium,resources=r.get('resources',()))
        e.update(读取时间=_board_time().isoformat(),HTTP=res.get('网页HTTP'),异常=res['异常'],状态='BROWSER')
        for key in ('Retry-After','等待值异常','跳转主机','阻止请求','拦截分类','渲染诊断','动态响应','DOM摘要','响应摘要','可见文本摘要'):
            if key in res:e[key]=res[key]
        if not res['成功']:
            kind={401:'DENIED',403:'DENIED',407:'DENIED',429:'LIMITED',451:'DENIED'}.get(e['HTTP'])
            if not kind:
                if '429' in e['异常']:kind='LIMITED'
                elif re.search('ACCESS_5[0-9]{2}',e['异常']):kind='SERVER'
                elif 'REDIRECT' in e['异常']:kind='REDIRECT'
                elif re.search('CHALLENGE|LOGIN|CAPTCHA|ACCESS',e['异常']):kind='CHALLENGE'
                elif e['HTTP'] and e['HTTP']>=500:kind='SERVER'
            e['状态']=kind or 'BROWSER'
            return end(e,e['状态'])
        e.update(路径=d.name+'/response.bin',摘要=res['响应摘要'],响应字节=(d/'response.bin').stat().st_size)
        try:
            visible=(d/'text.txt').read_text('utf-8')
            dom=(d/'dom.txt').read_bytes()
            if hashlib.sha256(dom).hexdigest()!=res['DOM摘要']:return end(e,'PARSE')
            view=_acq_scan(dom,url,r)
            if view['结果']!='CHALLENGE' and _discovery_clean(r['keyword']) not in _discovery_clean(visible):
                view['结果']='SUBJECT'
            if view['结果'] in ('PAGE','DYNAMIC') and r['kind']!='栏目' and _discovery_clean(r['keyword']) in _discovery_clean(visible):
                if res['附件'] and not res['待现场核']:
                    view.update(附件候选=list(dict.fromkeys(x['链接'] for x in res['附件'])),待核附件数=0,结果='PAGE')
            links=res.get('可见条目',[])
            if (links and r['kind']=='栏目' and view['结果'] in ('EMPTY','DYNAMIC','LIST')
                and any(_discovery_clean(r['keyword']) in _discovery_clean(x['标题']) for x in links)):
                view.update(结果='LIST',可见条目数=len(links))
                if url!=_city_transport:view['记录数']=len(links)
            if r['kind']=='栏目':
                view['可见条目数']=len(links)
                _acq_column(view,url,dom,links)
            e.update(view,渲染目录=d.name)
        except (OSError,ValueError,KeyError,TypeError,IndexError,AssertionError,RecursionError):
            return end(e,'PARSE')
        return complete(r,url,e)
    def complete(r,url,e):
        code=e['结果']
        if code=='DYNAMIC' and e['工具']=='HTTPS' and all(runtime) and not ('Retry-After' in e or e.get('等待值异常')):
            end(e,code)
            return render(r,url)
        if code!='PAGE' or r['kind'] not in ('网关核对','附件对照'):return end(e,code)
        if 'Retry-After' in e or e.get('等待值异常'):return end(e,'HELD')
        if r['kind']=='网关核对':
            if e.get('网关候选')!=[r['gateway']]:return end(e,'ATTACHMENT')
            end(e,'PAGE')
            f,path=get(r,r['gateway'],'公开下载网关',url)
            return pdf(r,f,path) if path else f['结果']
        files=e.get('附件候选',[])
        if len(files)!=1 or e['待核附件数']:return end(e,'ATTACHMENT')
        target=files[0]
        try:_real_url(target)
        except ValueError:return end(e,'ATTACHMENT')
        if not (urlsplit(target).netloc==urlsplit(url).netloc and
                re.search(r'(?i)\.pdf(?:$|[?&])',target)):return end(e,'ATTACHMENT')
        end(e,'PAGE')
        f,path=get(r,target,'同源PDF')
        return pdf(r,f,path) if path else f['结果']
    def visit(r,url):
        e,path=get(r,url)
        if path is None:return e['结果']
        if r['kind']=='PDF对照':return pdf(r,e,path)
        if e['类型'] not in ('text/html','application/xhtml+xml','text/plain'):return end(e,'FORMAT')
        data=path.read_bytes()
        try:
            if _acq_text(data)[1]:return end(e,'CHALLENGE')
            if r['kind'] in _acq_bids:
                bids.append(dict(group=r['group'],kind=r['kind'],url=url,final_url=url,status=200,time=e['读取时间'],
                                 path=e['路径'],size=len(data),sha256=e['摘要']))
                e.update(_acq_bidding(data,url,r,obj['code']))
            else:
                view=_acq_scan(data,url,r)
                if r['kind']=='栏目':_acq_column(view,url,data)
                e.update(view)
        except (ValueError,KeyError,TypeError,IndexError,AssertionError,RecursionError,OverflowError):
            return end(e,'PARSE')
        return complete(r,url,e)
    snapshot()
    for item in obj['items']:
        begin=len(events);pending=len(queue)
        for url in item['urls']:
            code=visit(item,url)
            if code in good or code in ('STORAGE','CHANGED','DRAFT'):break
        if code in good:
            for event in queue[pending:]:event['已另取']=True
        targets.append(dict(目标=item['id'],组=item['group'],类型=item['kind'],结果=code,
                            动作序号=list(range(begin+1,len(events)+1)),已另取=code in good and len(queue)>pending))
        snapshot()
    stats={}
    if bids:
        write(root/'observations.json',dict(code=obj['code'],year=obj['year'],items=bids))
        try:
            store=root/'K'
            summary=_collect_refresh(store,lambda:_collect_input(root/'observations.json'))
            audit=_collect_run(argparse.Namespace(action='verify',store=store))
            check(summary['快照']==audit['快照'],'采购复盘快照变化')
            info=summary['汇总']
            stats={k:info[k] for k in ('已解析公告','低空公告','本轮配对','历史项目','政府采购本期解析数','政府采购未解析数','政府采购本期表格待核数') if k in info}
            matrix=info['列表核对']
            stats.update(当前列表链接=matrix['已见详情数'],历史目标未见=len(matrix['未在当前列表出现']) if matrix['有可读列表'] else None)
            if stats['历史目标未见']:
                queue.append(dict(类别='HISTORY',下一步='用历史详情、采购人、项目号分别核对，未证末页',已另取=False))
            if stats.get('政府采购本期表格待核数'):
                queue.append(dict(类别='CLUE',下一步='双表提取仅作未核线索，另查更正和合同',已另取=False))
            if stats['历史项目']>(stats['本轮配对'] or 0):
                queue.append(dict(类别='PAIR',下一步='核项目全称、采购人、编号再查结果，不套同名件',已另取=False))
        except (OSError,ValueError,KeyError,TypeError,IndexError,OverflowError,RecursionError):
            stats={'状态':'复盘未通过，原文待核'}
            queue.append(dict(类别='PARSE',下一步='核对本地 observations.json 和原件，不重抓',已另取=False))
        snapshot()
    report=dict(plan,动作数=len(events),目标=targets,历史已查=history,历史凭据=prior,暂停来源=held,
                已发起=sum(v['工具']!='跳过' for v in events),待核网关文件数=sum(t['结果']=='PDF_PENDING' for t in targets),已取得可读目标数=sum(t['结果'] in good for t in targets),
                有可读结果=any(t['结果'] in good or t['结果']=='PDF_PENDING' for t in targets),对照字节相符数=sum(t['结果']=='MATCH' for t in targets),
                补查取得数=sum(t['已另取'] for t in targets),待核数=sum(not e['已另取'] for e in queue),
                采购复盘=stats,末页确认=False,已核新增入库数=0,总表已更改=False,允许自动验收=False,
                说明='仅保全公开样本，页面、列表和对照命中不代表正式核验或入库')
    write(root/'summary.json',report)
    files=_acq_files(root)
    write(root/'seal.json',dict(files=files,sha256=_fp(files)))
    _acq_verify(root)
    return report


def _acq_run(a):
    if a.action=='compare':return _opaque_run(a)
    if a.action=='shortlist':return _city_shortlist(a)
    if a.action=='selftest':
        test=dict(目标='测试',kind='详情',keyword='低空试点')
        url='https://public.example.gov.cn/art/2026/art_8.html'
        for body,code in [('<article>低空试点实施方案全文及适用条件。本文件为离线测试。</article>','PAGE'),
                          ('<script>render()</script>','DYNAMIC'),
                          ('<title>登录</title><article>低空试点实施方案核对</article>','CHALLENGE')]:
            _board_check(_acq_scan(body.encode(),url,test)['结果']==code,'页面分流自检失败')
        for name in ('city','bid','central','draft'):
            obj=_acq_sample(name)
            _acq_plan(obj,sorted({urlsplit(u).netloc for i in obj['items'] for u in i['urls']}))
        sample=_acq_sample('transport')
        _acq_plan(sample,['jtj.sx.gov.cn'])
        stub='<a href="/col/x/index.html">低空经济政策栏目</a><script>render()</script>'.encode()
        result=_acq_column(dict(结果='LIST',记录数=1),_city_transport,stub,[])
        _board_check(result['记录数']==0 and result['结果']=='DYNAMIC' and
                     len(sample['items'])==1 and sample['items'][0]['urls']==[_city_transport],
                     '栏目分流自检失败')
        return dict(状态='通过',已联网=False,虚构示例=True,分流核对=True,本栏核对=True,样本清单数=4,允许自动归档=False)
    if a.action=='inspect':
        src=_evidencecare_path(_collect_path(a.input))
        check=_board_check
        check(0<src.stat().st_size<=8*1024**2,'只核对单份本地网页或渲染结果')
        data=src.read_bytes()
        check(hashlib.sha256(data).hexdigest()==a.sha256,'留存与摘要不符')
        url=_real_url(a.page)
        _collect_scope(a.code,2026)
        if a.kind=='政府采购':
            check(urlsplit(url).netloc in _govproc_hosts and not a.keyword,'仅限已支持的政府采购地址')
            result=_acq_bidding(data,url,{'kind':a.kind},a.code)
            if result['结果']=='CLUE':
                x=_govproc_read(data,url,a.code)
                result.update(项目编号=x['number'],公告日期=x['date'],成交金额元=x['amount'],未核线索=True)
        else:
            check(urlsplit(url).netloc.endswith('.gov.cn') and a.keyword and 2<=len(a.keyword)<=100,'请给出政务页和关键词')
            result=_acq_scan(data,url,dict(kind=a.kind,keyword=a.keyword))
            if a.kind=='栏目':_acq_column(result,url,data)
        return dict(result,已联网=False,允许自动归档=False,末页确认=False,摘要=a.sha256)
    if a.action=='verify':
        report,_,seal=_acq_verify(a.folder)
        return dict(report,留存核对='通过',凭据摘要=seal,本次联网=False)
    if a.action=='sample':
        obj=_acq_sample(a.profile)
        plan=_acq_plan(obj,sorted({urlsplit(u).netloc for i in obj['items'] for u in i['urls']}))
        write(_collect_path(a.out),obj)
        return dict(plan,仅生成清单=True,已联网=False)
    obj=_learn_read(_collect_path(a.input))
    plan=_acq_plan(obj,a.source_host)
    held,seen,prior=_acq_history(a.prior)
    plan['核准摘要']=_fp([plan,prior])
    if a.action=='plan':return dict(plan,已联网=False,暂缓主机=sorted(held),已有地址数=len(seen))
    _board_check(a.action=='run' and a.live is True and a.expect==plan['核准摘要'],'清单或历史变化，请重新核对')
    return _acq_execute(a,obj,plan,held,seen,prior)
