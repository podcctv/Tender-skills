# Public GET only. Never called implicitly by a patrol, a review, or a self-test.
def _fetchpublic_plan(path):
    raw=_learn_read(_collect_path(path))
    check=_board_check
    check(isinstance(raw,dict) and set(raw)=={'code','year','items'} and isinstance(raw['items'],list)
          and 1<=len(raw['items'])<=10,'公开取数清单须为单地区 1 至 10 项')
    code,year=raw['code'],raw['year']
    _collect_scope(code,year)
    area=_catalog(year)[1][code]
    state=dict(导航头='',导航={},索引头={},线索=[],现状={},异常明细={})
    jobs={};known={}
    for item in raw['items']:
        check(isinstance(item,dict) and set(item)=={'group','kind','url'} and
              all(isinstance(s,str) for s in item.values()) and item['kind'] in ('导航','采购','公告列表','政府采购'),
              '仅允许明确的本级导航或受支持采购入口，不接受请求头和额外字段')
        key=_collect_url({**item,'code':code})
        group=item['group']
        if item['kind']=='导航':
            if group not in known:
                route=_guide_plan(state,area,[group])['路线'][0]
                known[group]={v['入口'] for v in route['本级入口']}
            check(key in known[group],'仅允许对应地区和检索组的本级在册入口')
        _pulse_private(item)
        task=jobs.setdefault(key,dict(网址=item['url'],主机=urlsplit(key).hostname,类型=item['kind'],检索组=[],
                                      状态='未尝试',HTTP=None))
        if group not in task['检索组']:task['检索组'].append(group)
    return code,year,len(raw['items']),list(jobs.values())


def _fetchpublic_agent():
    import ssl
    import urllib.request
    class RefuseRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    return urllib.request.build_opener(RefuseRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))


def _fetchpublic_read(agent,task):
    import http.client
    import time
    import urllib.request
    import urllib.error
    # Preserve platform proxy settings and TLS checks. No cookies or browser session are transferred.
    url=task['网址']
    req=urllib.request.Request(url,method='GET',headers={'User-Agent':'WorkBuddy-Low-Altitude-Policy',
        'Accept-Encoding':'identity','Accept':'text/html, application/xhtml+xml, text/plain'})
    limit=8*1024**2
    start=time.monotonic()
    try:
        try:
            response=agent.open(req,timeout=12)
        except urllib.error.HTTPError as err:
            response=err
        with response as r:
            status=r.getcode()
            if type(status) is not int or not 100<=status<=599 or r.geturl()!=url:
                task['状态']='响应地址或状态异常'
                return
            task['HTTP']=status
            if status in (206,304) or r.headers.get('Content-Range') is not None:
                task['状态']='非完整响应'
                return
            lengths=r.headers.get_all('Content-Length',[])
            if lengths and (len(lengths)!=1 or not re.fullmatch('[0-9]{1,12}',lengths[0])
                            or r.headers.get('Transfer-Encoding') is not None):
                task['状态']='长度声明异常'
                return
            if lengths and int(lengths[0])>limit:
                task['状态']='响应超限'
                return
            if any(v.lower()!='identity' for v in r.headers.get_all('Content-Encoding',[])):
                task['状态']='响应编码待核'
                return
            buf=bytearray()
            while len(buf)<=limit:
                if time.monotonic()-start>=30:
                    task['状态']='读取超时'
                    return
                part=r.read1(min(65536,limit+1-len(buf)))
                if not part:break
                buf.extend(part)
            if len(buf)>limit:task['状态']='响应超限'
            elif lengths and int(lengths[0])!=len(buf):task['状态']='长度不符'
            elif not buf:task['状态']='无响应字节'
            else:
                task['状态']='已保存响应' if status==200 else '已保存异常响应'
                return bytes(buf)
    except (urllib.error.URLError,http.client.HTTPException,OSError,ValueError,UnicodeError,EOFError):
        # Server error strings, redirects and proxy messages can contain credentials.
        task['状态']='传输或证书待核'


def _fetchpublic_save(path,obj):
    _guard_path(_collect_path(path))
    fd,tmp=tempfile.mkstemp(dir=path.parent,suffix='.tmp')
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(obj if isinstance(obj,bytes) else (json.dumps(obj,ensure_ascii=False,indent=2)+'\n').encode())
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _fetchpublic_run(a):
    import time
    code,year,count_in,jobs=_fetchpublic_plan(a.input)
    root=_collect_path(a.out)
    root.mkdir(mode=0o700,parents=True,exist_ok=False)
    (root/'raw').mkdir(mode=0o700)
    held=set();items=[]
    def journal():
        _fetchpublic_save(root/'访问记录.json',dict(code=code,year=year,计划条数=count_in,独立地址数=len(jobs),明细=jobs))
    journal()
    agent=_fetchpublic_agent()
    interrupted=False
    attempted=0
    try:
        for n,task in enumerate(jobs,1):
            if task['主机'] in held:
                task['状态']='同主机暂缓'
                journal()
                continue
            if attempted:time.sleep(2)
            attempted+=1
            task.update(状态='已发起，等待核对',发起时间=_board_time().isoformat())
            journal()
            body=_fetchpublic_read(agent,task)
            task['读取时间']=_board_time().isoformat()
            status=task['HTTP']
            if status is None or status in (401,403,407,429) or status>=500 or body is None:
                held.add(task['主机'])
            if body:
                rel='raw/%02d.bin'%n
                _fetchpublic_save(root/rel,body)
                task.update(路径=rel,响应字节=len(body),摘要=hashlib.sha256(body).hexdigest())
                for g in task['检索组']:
                    items.append(dict(group=g,kind=task['类型'],url=task['网址'],final_url=task['网址'],
                        status=status,time=task['读取时间'],path=rel,sha256=task['摘要'],size=len(body)))
                _fetchpublic_save(root/'observations.json',dict(code=code,year=year,items=items))
            journal()
    except KeyboardInterrupt:
        interrupted=True
        journal()
    return dict(状态='已中断，先核对已落盘清单' if interrupted else '已结束，需复核内容' if items else '未取得可复盘响应',
                计划条数=count_in,独立地址数=len(jobs),已发起=attempted,同主机暂缓数=sum(j['状态']=='同主机暂缓' for j in jobs),
                已保存响应数=sum('路径' in j for j in jobs),完整200数=sum(j['状态']=='已保存响应' for j in jobs),
                可复盘记录数=len(items),清单='observations.json' if (root/'observations.json').is_file() else None,
                记录='访问记录.json',总表已更改=False,允许自动验收=False,允许自动归档=False)
