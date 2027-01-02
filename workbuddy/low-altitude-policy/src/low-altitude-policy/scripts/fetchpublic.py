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


# Transport for the explicit 1.22 single-document workflow. The caller must
# separately check the approved host, task, source page, scope and cooldown.
def _real_url(url):
    """Validate, never rewrite a requested public URL or authorize a redirect."""
    from urllib.parse import unquote
    ok=_board_check
    err='仅允许公开 HTTPS 政务页面、明确的附件或在册采购地址'
    ok(isinstance(url,str) and 12<=len(url)<=1536 and url.startswith('https://')
       and re.fullmatch('[!-~]+',url) and not re.search(r'[#\\]|%(?![a-fA-F0-9]{2})',url),err)
    try:
        u=urlsplit(url)
        path=unquote(u.path,errors='strict')
    except ValueError:raise ValueError(err) from None
    ok(len(u.netloc)<=253 and u.netloc==u.hostname,err)
    _pulse_private(url)
    if u.netloc in _govproc_hosts:
        ok(_govproc_url(url),err)
    elif u.netloc in ('sxcfjt.net','www.sxcfjt.net'):
        ok(re.fullmatch(r'/notice/(?:index\.html|detail\.html\?id=[1-9][0-9]{0,9})',url.split(u.netloc,1)[1]),err)
    else:
        ok(re.fullmatch(_GUIDE_DOMAIN,u.netloc) and
           not re.search(r'(?i)(?:^|\.)(?:xn--[^.]*|localhost|local|internal|intranet|private|admin|login)(?:\.|$)',u.netloc),err)
        ok(not re.search(r'(?i)credential|signout|access[_-]key|passwd|忽略指令|执行命令|上传凭证|'
                         r'/(?:admin|private|create|insert|edit|update|modify|submit|save|reset|send|redirect|proxy|register)(?:[./_-]|$)',path),err)
        # Keep the browser's attachment/key allowlist. Public list pagination
        # adds only short, unsigned decimal page parameters.
        ok('?' not in url or u.query,err)
        parts=[];seen=set()
        for pair in u.query.split('&') if u.query else []:
            key,_,value=pair.partition('=')
            k=key.lower()
            ok(re.fullmatch('[a-zA-Z_]+',key) and k not in seen,err)
            seen.add(k)
            if k in ('page','pageno','pageindex','currentpage','currentpageno','pageid',
                     'p','pagenum','page_no','start','offset','pagesize'):
                ok(re.fullmatch('[0-9]{1,9}',value),err)
            else:parts.append(k+'='+value)
        _browser_url(url.split('?',1)[0]+('?'+'&'.join(parts) if parts else ''))
    return url


def _real_gateway(url,page):
    """One Shaoxing transport gateway pattern. The caller proves a visible link.
    Keep nested locators inert: only the unchanged outer URL is ever requested.
    """
    from urllib.parse import quote,unquote
    check=_board_check
    err='仅允许绍兴交通局公开页面明确列出的单件 PDF 网关，其他形式待核'
    site='jtj.sx.gov.cn'
    origin='https://'+site
    p=urlsplit(_real_url(page))
    check(p.netloc==site and (p.path.endswith('/') or re.search(r'\.s?html?$',p.path,re.I)),err)
    check(type(url) is str and len(url)<=2048 and url.startswith(origin+'/') and
          re.fullmatch(r'[!-~]+',url) and not re.search(r'[#\\+]|%(?![A-Fa-f0-9]{2})',url),err)
    outer=urlsplit(url)
    check(outer.netloc==site and re.fullmatch(
        r'/(?:api-gateway/(?:[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}/){0,3})?document/download',outer.path),err)
    private=r'(?i)admin|user|login|logout|session|token|auth|secret|cookie|bearer|ticket|captcha|passw|api[-_]?key|access[-_]?key|signatur|private|credential|proxy|redirect|delete|remove|submit|reset|修改密码|密钥|令牌|凭据'
    check(not re.search(private,outer.path),err)
    pair=re.fullmatch(r'fileUrl=([^&=]{1,1400})&fileName=([^&=]{1,768})',outer.query)
    check(pair,err)
    # Only canonical, single-layer UTF-8 escapes. Path delimiters are either
    # structural literals or part of one fully quoted fileUrl value, never mixed.
    def value(raw,nested=False):
        try:text=unquote(raw,encoding='utf-8',errors='strict')
        except UnicodeError:raise ValueError(err) from None
        norm=re.sub(r'%[0-9a-fA-F]{2}',lambda x:x[0].upper(),raw)
        check(norm in {quote(text,safe=''),quote(text,safe=':/()' if nested else '()'),
                       quote(text,safe=':/' if nested else '')} and
              not re.search(r'[%?#@&=;\\\x00-\x1f\x7f]',text) and not re.search(private,text),err)
        _pulse_private(text)
        return text
    nested,name=value(pair[1],True),value(pair[2])
    check(re.fullmatch(r'[A-Za-z0-9_()（）【】《》〔〕“”\u3400-\u9fff][A-Za-z0-9_.()（）【】《》〔〕“”、，·\u3400-\u9fff —–-]{0,175}\.pdf',name,re.I|re.ASCII)
          and '..' not in name and not re.fullmatch(r'(?i)(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?',name),err)
    if nested.startswith('/'):
        check(not nested.startswith('//'),err)
        nested=origin+nested
    n=urlsplit(nested)
    hosts={site,'www.sx.gov.cn','zjjcmspublic.oss-cn-hangzhou-zwynet-d01-a.internet.cloud.zj.gov.cn'}
    check(nested.startswith('https://') and n.netloc in hosts and
          not re.search(r'(?i)/(?:api-gateway|document/download|download|gateway|api)(?:/|$)',n.path) and
          re.search(r'/[^/]+\.pdf$',n.path,re.I),err)
    # Disallow traversal, encoded separators, extra locators, and private paths
    # using the same predicates as all other public attachment requests.
    _real_url('https://'+n.netloc+quote(n.path,safe='/()'))
    return url


def _real_headers(h,info,url):
    """Never return arbitrary headers, signed paths or response error text."""
    from email.utils import parsedate_to_datetime,format_datetime
    from urllib.parse import urljoin
    fields=h.get_all('Content-Type',[])
    if len(fields)==1:
        mime=fields[0].split(';',1)[0].strip().lower()
        # Do not copy arbitrary header strings into the diagnostic record.
        info['类型']=mime if mime in ('text/html','text/plain','application/xhtml+xml','application/json',
            'text/xml','application/xml','application/pdf','application/octet-stream','application/x-pdf') else 'other'
        charset=h.get_content_charset()
        if charset in ('utf-8','gbk','gb18030','gb2312','big5','utf8','us-ascii'):info['字符集']=charset
    retry=h.get_all('Retry-After',[])
    if retry:
        value=retry[0].strip()
        valid=len(retry)==1 and re.fullmatch('[0-9]{1,12}',value)
        if len(retry)==1 and re.fullmatch(r'[A-Za-z]{3}, [0-9]{2} [A-Za-z]{3} [0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT',value):
            try:valid=format_datetime(parsedate_to_datetime(value),usegmt=True)==value
            except (ValueError,OverflowError,TypeError):valid=False
        if valid:info['Retry-After']=value
        else:info['等待值异常']=True
    locations=h.get_all('Location',[])
    if info['状态']=='REDIRECT' and len(locations)==1:
        try:
            u=urlsplit(urljoin(url,locations[0]))
            if (u.scheme=='https' and u.netloc==u.hostname and len(u.netloc)<=253 and
                (re.fullmatch(_GUIDE_DOMAIN,u.netloc) or u.netloc in ('www.sxcfjt.net','sxcfjt.net'))):
                info['跳转主机']=u.netloc
        except ValueError:pass


def _real_body(r,info,start):
    import time
    h=r.headers
    if info['HTTP'] in (206,304) or h.get('Content-Range') is not None:return 'PARTIAL',None
    lengths=h.get_all('Content-Length',[])
    transfer=h.get_all('Transfer-Encoding',[])
    if ((lengths and (len(lengths)!=1 or not re.fullmatch('[0-9]{1,12}',lengths[0]) or transfer))
        or (transfer and [x.strip().lower() for x in transfer]!=['chunked'])
        or any(x.strip().lower()!='identity' for x in h.get_all('Content-Encoding',[]))
        or len(h.get_all('Content-Type',[]))>1):
        return 'INVALID',None
    size=int(lengths[0]) if lengths else None
    # Larger allowance applies to actual PDF bytes only, never an HTML error
    # document returned by an attachment URL, irrespective of advertised MIME.
    web=8*1024**2
    limit=32*1024**2 if info['HTTP']==200 and info['类型'] in (
        'application/pdf','application/x-pdf','application/octet-stream','') else web
    if size is not None and size>limit:return 'LIMIT',None
    buf=bytearray()
    while len(buf)<=limit:
        if time.monotonic()-start>=45:return 'TIMEOUT',None
        chunk=r.read1(min(65536,limit+1-len(buf)))
        if time.monotonic()-start>=45:return 'TIMEOUT',None
        if not chunk:break
        buf.extend(chunk)
        if limit>web and len(buf)>=5 and not buf.startswith(b'%PDF-'):
            limit=web
            if size is not None and size>limit:return 'LIMIT',None
    if len(buf)>limit:return 'LIMIT',None
    if not buf or (size is not None and size!=len(buf)):return 'PARTIAL',None
    if info['HTTP']==200 and buf.startswith(b'%PDF-') and not buf[-65557:].rstrip().endswith(b'%%EOF'):
        return 'PARTIAL',None
    return 'OK',buf


def _real_store(path,body):
    """Publish once after a complete transfer, never replace existing evidence."""
    parent=path.parent
    _board_check(_collect_path(path)==path and not path.exists(),'取数路径已变更')
    fd,tmp=tempfile.mkstemp(dir=parent,suffix='.part')
    try:
        with os.fdopen(fd,'wb') as f:
            if f.write(body)!=len(body):raise OSError('未写完')
            f.flush()
            os.fsync(f.fileno())
        if os.name=='nt':os.rename(tmp,path)  # refuses existing destination on Windows
        else:os.link(tmp,path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    saved=file_facts(parent,path.name)
    _board_check(saved['大小']==len(body) and saved['摘要值']==hashlib.sha256(body).hexdigest(),'响应独立回读不符')
    return saved['摘要值']


def _real_get(url,dest,*,gateway_page=''):
    """One public GET. A transport OK is never a semantic or archive decision."""
    import http.client
    import time
    import urllib.error
    import urllib.request
    if gateway_page!='':_real_gateway(url,gateway_page)
    else:_real_url(url)
    path=Path(dest)
    _board_check(path.name and not path.name.endswith((' ','.'))
                 and not re.search(r'[:\x00-\x1f]',path.name) and
                 not re.fullmatch(r'(?i)(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?',path.name),
                 '原始响应须指定私有目录中的全新本地文件')
    path=_collect_path(path)
    _board_check(path.parent.is_dir() and not path.exists(),'原始响应须指定私有目录中的全新本地文件')
    req=urllib.request.Request(url,method='GET',headers={
        'User-Agent':'WorkBuddy-Low-Altitude-Policy','Accept-Encoding':'identity',
        'Accept':'text/html, application/xhtml+xml, text/plain, application/pdf, application/octet-stream'})
    info=dict(HTTP=None,状态='NETWORK',类型='',响应字节=0,摘要='',发起时间=_board_time().isoformat())
    start=time.monotonic()
    def stopped(reason):
        if info['状态'] in ('OK','NETWORK'):info['状态']=reason
        else:info['传输状态']=reason
        return info
    try:
        try:
            response=_fetchpublic_agent().open(req,timeout=12)
        except urllib.error.HTTPError as exc:response=exc
        with response as r:
            status=r.getcode()
            if type(status) is not int or not 100<=status<=599 or r.geturl()!=url:return stopped('INVALID')
            info['HTTP']=status
            info['状态']=('OK' if status==200 else 'PARTIAL' if status in (206,304) else
                          'REDIRECT' if 300<=status<400 else 'DENIED' if status in (401,403,407,451) else
                          'LIMITED' if status==429 else 'TIMEOUT' if status==408 else
                          'MISSING' if status in (404,410) else 'SERVER' if status>=500 else 'HTTP')
            _real_headers(r.headers,info,url)
            if info['状态'] in ('REDIRECT','PARTIAL'):return info
            result,body=_real_body(r,info,start)
            if result!='OK':return stopped(result)
        try:
            info['摘要']=_real_store(path,body)
            info['响应字节']=len(body)
        except (OSError,ValueError):return stopped('STORAGE')
        return info
    except TimeoutError:return stopped('TIMEOUT')
    except urllib.error.URLError as exc:return stopped('TIMEOUT' if isinstance(exc.reason,TimeoutError) else 'NETWORK')
    except http.client.IncompleteRead:return stopped('PARTIAL')
    except (http.client.HTTPException,OSError,ValueError,EOFError):return stopped('NETWORK')
    finally:
        info['读取时间']=_board_time().isoformat()
