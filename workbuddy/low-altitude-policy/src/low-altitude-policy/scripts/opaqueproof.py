"""Isolated byte comparison for one official attachment. No archive capability."""
_opaque_site='https://jtj.sx.gov.cn'
_opaque_page=_opaque_site+'/col/col1229265925/dkjjzcwj/art/2026/art_2cb937c1c8d04dd2a49a7ea153e954ea.html'
_opaque_path='/api-gateway/jpaas-web-server/front/document/download'
_opaque_title='绍兴市低空飞行突发事件应急预案'


def _opaque_link(data):
    """Find one explicitly published anchor, never a script-generated or supplied URL."""
    from html.parser import HTMLParser
    from urllib.parse import quote,unquote
    class Links(HTMLParser):
        def __init__(self):
            super().__init__()
            self.hidden=[]
            self.current=None
            self.found=[]
            self.invalid=False
        def handle_starttag(self,t,pairs):
            if t=='base':self.invalid=True
            if t in ('area','base','br','col','embed','hr','img','input','link','meta','source','wbr'):return
            a=dict(pairs)
            if t in ('script','style','template','noscript','head','textarea','svg','iframe','object') or (
                self.hidden and t==self.hidden[-1]) or 'hidden' in a or 'inert' in a or (
                a.get('aria-hidden') or '').lower()=='true' or re.search(
                    r'display\s*:\s*none|visibility\s*:\s*hidden',a.get('style') or '',re.I):
                self.hidden.append(t)
            if t!='a' or self.hidden:return
            if self.current is not None:self.invalid=True
            url=a.get('href') or ''
            if len([key for key,_ in pairs if key=='href'])>1:self.invalid=True
            if re.search(r'(?i)document/download|\.pdf(?:[?#]|$)',url):
                if any(key.startswith('on') or key in ('ping','referrerpolicy') for key in a):
                    self.invalid=True
                self.current=[url,'']
        def handle_endtag(self,t):
            if t=='a' and self.current is not None and not self.hidden:
                self.found.append(self.current)
                self.current=None
            if self.hidden and self.hidden[-1]==t:self.hidden.pop()
        def handle_data(self,value):
            if not self.hidden and self.current is not None:self.current[1]+=value
    parser=Links()
    try:
        try:doc=data.decode('utf-8-sig')
        except UnicodeDecodeError:doc=data.decode('gb18030')
        parser.feed(doc)
        parser.close()
    except (UnicodeError,ValueError,AssertionError,RecursionError):
        raise ValueError('详情原文结构异常') from None
    check=_board_check
    check(not parser.invalid and parser.current is None and len(parser.found)==1 and
          _discovery_clean(parser.found[0][1]),'未找到唯一可见的公开附件链接')
    href=parser.found[0][0]
    # Absolute same-site HTTPS or root-relative only. Never interpolate decoded data.
    target=_opaque_site+href if href.startswith('/') else href
    err='原页附件不属于已核准的同站单件 PDF 网关'
    check(len(target)<=4096 and
          target.startswith(_opaque_site+_opaque_path+'?') and
          not re.search(r'%(?![A-Fa-f0-9]{2})',target),err)
    pair=re.fullmatch(r'fileUrl=([a-zA-Z0-9_+/%=-]{16,2800})&fileName=([^&?#\x00-\x1f\x7f]{1,1100})',target.split('?',1)[1])
    check(pair,'网关字段、长度或参数顺序待核')
    try:
        locator=unquote(pair[1],errors='strict')
        name=unquote(pair[2],errors='strict')
    except UnicodeError:raise ValueError(err) from None
    # Character validation only. No interpretation, reconstruction or second request.
    check(re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9+/_-]{15,1399}={0,2}',locator) and
          '//' not in locator and not re.match(r'(?i)(?:token|bearer|session|ticket|auth|cookie|password|secret|redirect|proxy)[_-]',locator),'文件定位形式待核，不解码内容或扩展范围')
    check(re.fullmatch(r'[A-Za-z0-9_()（）【】《》〔〕“”\u3400-\u9fff][A-Za-z0-9_.()（）【】《》〔〕“”、，·\u3400-\u9fff +—–-]{0,175}\.pdf',name,re.I|re.ASCII)
          and '..' not in name and not _discovery_sensitive(name),'文件名不符合公开 PDF 要求')
    # Quote literal UTF-8 characters and spaces only, keeping all escapes
    # and the exact opaque locator (including plus signs and padding) intact.
    encoded=target[:target.index('&fileName=')+10]+quote(pair[2],safe='()%+')
    check(len(encoded)<=4096,'公开附件地址超长')
    return encoded


def _opaque_pdf(data):
    return (data.startswith(b'%PDF-') and data.rstrip().endswith(b'%%EOF') and
            not _content_warning({'路径':'compare.pdf'},data[:65536],data[-65557:]))


def _opaque_plan(folder,reference,sha):
    check=_board_check
    root=_evidencecare_path(_collect_path(folder),'dir')
    ref=_evidencecare_path(_collect_path(reference))
    check(type(sha) is str and re.fullmatch('[0-9a-f]{64}',sha) and
          root not in ref.parents and 0<ref.stat().st_size<=32*1024**2,'需独立、已核对的本机对照件及完整摘要')
    buf=ref.read_bytes()
    check(_opaque_pdf(buf) and hashlib.sha256(buf).hexdigest()==sha,'独立对照件与指定摘要不符')
    summary,events,seal=_acq_verify(root)
    obj=_learn_read(root/'plan.json')
    plan=_acq_plan(obj,['jtj.sx.gov.cn'])
    check(obj['code']=='330600' and len(obj['items'])==len(events)==1 and
          all(summary.get(k)==v for k,v in plan.items()) and not summary['暂停来源'] and
          not summary.get('历史已查') and not summary.get('历史凭据'),'需使用无暂停、无其他访问的单件详情留存')
    row=obj['items'][0]
    e=events[0]
    check(row['kind']=='详情' and row['urls']==[_opaque_page] and e['目标']==row['id'] and
          e['工具']=='HTTPS' and e['网址']==_opaque_page and e['路径']=='raw/001.bin' and
          e['结果']=='PAGE' and e['页面类型']=='单篇' and e['关键词命中'] is True and
          e['HTTP']==200 and e['状态']=='OK' and e['类型'] in ('text/html','application/xhtml+xml') and
          not set(e).intersection(('Retry-After','等待值异常','跳转主机','暂停同站','最早复查')) and
          0<e['响应字节']<=8*1024**2,'只接受应急预案原始 HTTPS 详情页，拒绝跳转、停用或其他页面')
    data=_evidencecare_path(root/'raw'/'001.bin').read_bytes()
    scan=_acq_scan(data,_opaque_page,dict(kind='详情',keyword=_opaque_title))
    check(hashlib.sha256(data).hexdigest()==e['摘要'] and scan['结果']=='PAGE' and
          scan['关键词命中'] is True and scan['页面类型']=='单篇' and not scan['附件候选'] and not scan['网关候选'] and
          scan['待核附件数']==1,'应急预案标题、附件数量或原始页面不符')
    url=_opaque_link(data)
    info=dict(详情封签=seal,详情摘要=e['摘要'],对照摘要=sha,对照字节=len(buf),
              来源主机='jtj.sx.gov.cn',方式='原页单件只读对照',允许自动归档=False,总表已更改=False)
    info['预览号']=_fp(['published-pdf-v1',info])
    return info,url,buf


def _opaque_fetch(a,plan):
    """Called only with the anchor extracted from a checked detail. Never echo query or error bytes."""
    actual,url,_=_opaque_plan(a.folder,a.reference,a.sha256)
    _board_check(a.live is True and actual==plan and a.expect==plan["预览号"],"预览变化，禁止重发")
    return _opaque_read(url)


def _opaque_read(url):
    """One transport shared by the V005 comparison and approved local-policy reads."""
    import http.client
    import time
    import urllib.error
    import urllib.request
    _board_check(url.startswith(_opaque_site+'/') and
                 (url.startswith(_opaque_site+_opaque_path+'?fileUrl=') or
                  ('?' not in url and url.lower().endswith('.pdf') and _real_url(url)==url)),
                 '仅限交通局原页单件公开附件')
    r=dict(HTTP=None,状态='NETWORK',类型='',发起时间=_board_time().isoformat())
    start=time.monotonic()
    try:
        req=urllib.request.Request(url,method='GET',headers={'Accept':'application/pdf, application/octet-stream',
                                    'Accept-Encoding':'identity','User-Agent':'WorkBuddy-Low-Altitude-Policy'})
        try:response=_fetchpublic_agent().open(req,timeout=12)
        except urllib.error.HTTPError as exc:response=exc
        with response as f:
            status=f.getcode()
            if type(status) is not int or not 100<=status<=599 or f.geturl()!=url:
                r['状态']='INVALID'
                return r,None
            r['HTTP']=status
            r['状态']=('OK' if status==200 else 'PARTIAL' if status in (206,304) else
                       'REDIRECT' if 300<=status<400 else 'DENIED' if status in (401,403,407,451) else
                       'LIMITED' if status==429 else 'SERVER' if status>=500 else 'HTTP')
            _real_headers(f.headers,r,url)
            if r['状态']!='OK':return r,None
            if f.headers.get('Location') is not None or 'Retry-After' in r or '等待值异常' in r:
                r['状态']='HELD'
                return r,None
            r['状态'],body=_real_body(f,r,start)
            if r['状态']!='OK':return r,None
            if r['类型'] not in ('application/pdf','application/x-pdf','application/octet-stream') or not _opaque_pdf(body):
                try:challenge=_acq_text(body[:262144])[1]
                except (ValueError,AssertionError,RecursionError):challenge=False
                r['状态']='CHALLENGE' if challenge else 'FORMAT'
                return r,None
            return r,body
    except TimeoutError:r['状态']='TIMEOUT'
    except urllib.error.URLError as exc:r['状态']='TIMEOUT' if isinstance(exc.reason,TimeoutError) else 'NETWORK'
    except http.client.IncompleteRead:r['状态']='PARTIAL'
    except (http.client.HTTPException,OSError,ValueError,EOFError):r['状态']='NETWORK'
    return r,None


def _opaque_result(plan,receipt,body,ref):
    check=_board_check
    check(type(receipt) is dict and set(receipt)=={'HTTP','状态','发起时间'} and
          (receipt['HTTP'] is None or type(receipt['HTTP']) is int and 100<=receipt['HTTP']<=599)
          and type(receipt['发起时间']) is str and re.fullmatch(r'[0-9T:+.-]{19,35}',receipt['发起时间'])
          and receipt['状态'] in ('OK','NETWORK','TIMEOUT','INVALID','PARTIAL','REDIRECT','DENIED',
          'LIMITED','SERVER','HTTP','HELD','CHALLENGE','FORMAT','LIMIT'),'单件回读响应字段异常')
    hit=receipt['状态']=='OK'
    check(hit==(body is not None) and (not hit or receipt['HTTP']==200 and _opaque_pdf(body)),'对照响应类型或文件不符')
    match=hit and body==ref
    return dict(plan,**receipt,已发起=1,结果=('MATCH' if match else 'CHANGED') if hit else receipt['状态'],
                对照字节相符=match,响应字节=len(body) if hit else None,
                摘要=hashlib.sha256(body).hexdigest() if hit else '',
                处置='只确认字节相符，不计新增' if match else '保留差异或缺口，禁止重发、替换和入库')


def _opaque_run(a):
    check=_board_check
    live,verify=a.live,a.verify
    check(not (live and verify) and (a.expect is not None)==live and
          (a.out is not None)==(live or verify),'预览不带输出，实取须给预览号及新目录，复核只带原输出目录')
    plan,url,ref=_opaque_plan(a.folder,a.reference,a.sha256)
    if not live and not verify:
        return dict(plan,结果='PREVIEW',已发起=0,对照字节相符=None,本次联网=False)
    out=_collect_path(a.out)
    marker=out.parent/('.compare-'+plan['详情封签']+'.once')
    check(out!=marker and out.parent.is_dir() and _collect_path(a.folder) not in out.parents
          and out!=_collect_path(a.folder),'输出须在独立私有工作目录，不能写入原留存')
    if live:
        check(a.expect==plan['预览号'] and not out.exists() and not marker.exists(),'预览变化、已有留存或已申请发送，不得重试')
        out.mkdir(mode=0o700)
        # Claim the source before opening the connection. Interruptions fail closed.
        with marker.open('x',encoding='utf-8') as stamp:
            json.dump(dict(预览号=plan['预览号']),stamp,ensure_ascii=False)
            stamp.flush()
            os.fsync(stamp.fileno())
        receipt,body=_opaque_fetch(a,plan)
        if body is not None:_real_store(out/'response.bin',body)
        result=_opaque_result(plan,{k:receipt[k] for k in ('HTTP','状态','发起时间')},body,ref)
        write(out/'result.json',result)
        files=_acq_files(out)
        write(out/'seal.json',dict(files=files,sha256=_fp(files)))
        check(_opaque_plan(a.folder,a.reference,a.sha256)==(plan,url,ref),'实取期间原证据变化，请核对已有留存，禁止重发')
    check(_learn_read(_evidencecare_path(marker))==dict(预览号=plan['预览号']),'预留标记变化，禁止重发')
    files=_acq_files(out)
    seal=_learn_read(_evidencecare_path(out/'seal.json'))
    check(set(files) in ({'result.json'},{'result.json','response.bin'}) and
          seal==dict(files=files,sha256=_fp(files)),'单件留存缺失或变化，禁止重发')
    raw=_learn_read(_evidencecare_path(out/'result.json'))
    body=_evidencecare_path(out/'response.bin').read_bytes() if 'response.bin' in files else None
    result=_opaque_result(plan,{k:raw.get(k) for k in ('HTTP','状态','发起时间')},body,ref)
    check(_fp(result)==_fp(raw) and _acq_files(out)==files,'原件或对照结论不符，禁止重发')
    return dict(result,本次联网=live,留存核对='通过',凭据摘要=seal['sha256'])
