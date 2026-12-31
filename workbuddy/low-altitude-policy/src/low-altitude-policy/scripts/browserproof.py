"""Offline companion for a single public attachment in an authorized browser."""
_browser_limit = 256 * 1024 * 1024
_browser_mimes = {
    'pdf':'application/pdf', 'zip':'application/zip', 'ofd':'application/ofd',
    'docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'xlsx':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'pptx':'application/vnd.openxmlformats-officedocument.presentationml.presentation',
}
_browser_js = r"""async (choice) => {
  'use strict';
  const types = __MIMES__, cap = 256 * 1024 * 1024, now = () => new Date().toISOString();
  const priv = /token|session|auth|secret|cookie|bearer|signatur|passw|ticket|accesskey|api[-_]?key|captcha|login|logout|delete|remove|密码|密钥|令牌|(?:^|\D)1[3-9]\d{9}(?!\d)/i;
  function safe(u) {
    let path;
    try { path = decodeURIComponent(u.pathname); } catch { return false; }
    if (u.protocol !== 'https:' || u.origin !== location.origin ||
        !/^(?:[a-z0-9-]+\.)+gov\.cn$/.test(u.hostname) || u.port ||
        u.username || u.password || u.hash || u.href.length > 1536 ||
        !/^\/[a-z0-9_./~()（）【】《》、，—·\u3400-\u9fff-]*$/i.test(path) ||
        /%2f/i.test(u.pathname) || path.includes('//') || priv.test(path)) return false;
    const keys = new Set();
    for (const part of u.search.slice(1).split('&').filter(Boolean)) {
      let decoded;
      try { decoded = decodeURIComponent(part); } catch { return false; }
      const m = /^(id|fileid|articleid|colid|classid|filename|attachmentid)=([a-zA-Z0-9_.()（）【】《》、，—·\u3400-\u9fff-]{1,128})$/.exec(decoded);
      if (!m || keys.has(m[1]) || m[2].includes('..') || priv.test(m[2])) return false;
      if (m[1] === 'filename' ? !/\.(pdf|zip|docx|xlsx|pptx|ofd)$/i.test(m[2]) :
          !/^(?:[0-9]{1,10}|[0-9a-f]{32}|[0-9a-f-]{36})$/i.test(m[2])) return false;
      keys.add(m[1]);
    }
    return !u.href.includes('#') && !/[?&](?:&|$)/.test(u.href);
  }
  function restricted(doc) {
    return doc.querySelector('input[type="password"],iframe[src*="captcha" i]') ||
      /登录|人机验证|验证码|安全验证|访问受限|禁止访问|access denied|forbidden|sign[ -]?in|log[ -]?in/i.test(doc.title);
  }
  if (!safe(new URL(location.href)) || window !== top || restricted(document)) throw Error('请在已授权的公开同源正文页运行，含私有参数时停止');
  const page = location.href, seen = new Set(), items = [], docs = new Set();
  let pending = 0, visited = 0;
  function scan(doc, depth) {
    if (docs.has(doc)) return;
    if (depth > 4 || docs.size >= 32 || !safe(new URL(doc.URL)) || restricted(doc)) { pending++; return; }
    docs.add(doc);
    for (const el of doc.querySelectorAll('a[href],iframe[src],embed[src],object[data]')) {
      if (++visited > 4096 || items.length >= 250) { pending++; break; }
      const tag = el.tagName.toLowerCase();
      if (!el.getClientRects().length || doc.defaultView.getComputedStyle(el).visibility !== 'visible') continue;
      try {
        let u = new URL(el.getAttribute(tag==='a'?'href':tag==='object'?'data':'src'), doc.baseURI);
        let method = tag;
        if (u.origin === location.origin && /\/(?:pdf)?viewer\.html?$/i.test(u.pathname)) {
          const keys = Array.from(u.searchParams.keys()), base = new URL(u.href);
          base.search = '';
          if (!safe(base) || keys.length !== 1 || !['file','url'].includes(keys[0])) { pending++; continue; }
          u = new URL(u.searchParams.get(keys[0]), base);
          method = 'viewer';
        }
        const file = /\.(?:pdf|docx|xlsx|pptx|ofd|zip)$/i.test(u.pathname) ||
                     /(?:download|downfile|attachment)/i.test(u.pathname) || u.searchParams.has('filename');
        if (tag === 'a' && !file && !el.hasAttribute('download')) continue;
        if (!safe(u)) { pending++; continue; }
        if (tag === 'iframe' && method !== 'viewer' && !file) {
          const child = el.contentDocument;
          if (child && child.URL === u.href && child.readyState === 'complete') scan(child, depth + 1);
          else pending++;
          continue;
        }
        if (!file && method !== 'viewer' && !el.hasAttribute('download') && el.type !== 'application/pdf') { pending++; continue; }
        const x = {来源页:doc.URL,链接:u.href,入口:method}, k = JSON.stringify(x);
        if (!seen.has(k)) { items.push(x); seen.add(k); }
      } catch { pending++; }
    }
  }
  scan(document, 0);
  const result = {格式:'browser-1',页面:page,候选:items,待现场核:pending,回读:[]};
  if (choice == null) return result;
  const hit = items.find(x => ['来源页','链接','入口'].every(k => x[k] === choice[k]));
  if (!hit || choice.页面 !== page || choice.确认单件 !== true || !Object.hasOwn(types,choice.类型) ||
      typeof choice.类型 !== 'string' || ![null,403,200].includes(choice.直连HTTP ?? null))
    throw Error('请重新发现候选并逐一明确来源、公开链接、类型和单件许可');
  const row = {...hit,类型:choice.类型,直连HTTP:choice.直连HTTP ?? null,浏览器HTTP:null,观察时间:now(),结果:'请求失败'};
  result.回读.push(row);
  const ctrl = new AbortController(), timer = setTimeout(() => ctrl.abort(), 120000);
  try {
    const r = await fetch(hit.链接,{method:'GET',mode:'same-origin',credentials:'same-origin',
      redirect:'error',cache:'no-store',referrerPolicy:'no-referrer',signal:ctrl.signal});
    row.浏览器HTTP = r.status;
    if (r.status !== 200 || r.redirected || r.url !== hit.链接 || !r.body || r.headers.has('Content-Range')) {
      row.结果 = '响应受限或不完整'; return result;
    }
    const mime = (r.headers.get('Content-Type') || '').split(';')[0].trim().toLowerCase();
    if (![types[row.类型],'application/octet-stream'].includes(mime)) { row.结果='响应类型异常'; return result; }
    const size = r.headers.get('Content-Length');
    if (size !== null && (!/^[0-9]+$/.test(size) || +size > cap)) { row.结果='大小超限'; return result; }
    const chunks = [], pieces = [], reader = r.body.getReader();
    let n = 0, buffered = 0;
    function flush() {
      if (buffered) pieces.push(new Blob(chunks));
      buffered = 0;
      chunks.length = 0;
    }
    for (;;) {
      const chunk = await reader.read();
      if (chunk.done) break;
      n += chunk.value.length;
      if (n > cap) { row.结果='大小超限'; return result; }
      chunks.push(chunk.value);
      buffered += chunk.value.length;
      if (buffered >= 4 * 1024 * 1024) flush();
    }
    if (!n || (size !== null && !r.headers.has('Content-Encoding') && n !== +size)) {
      row.结果='响应受限或不完整'; return result;
    }
    flush();
    const blob = new Blob(pieces,{type:mime});
    pieces.length = 0;
    const head = await blob.slice(0,32).text(), end = await blob.slice(-65557).text();
    if (row.类型 === 'pdf' ? !/^%PDF-\d\.\d/.test(head) || !/%%EOF\s*$/.test(end) :
        !head.startsWith('PK\x03\x04') || !end.includes('PK\x05\x06')) { row.结果='内容异常'; return result; }
    row.结果='摘要或下载失败';
    const hash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await blob.arrayBuffer())),
      x => x.toString(16).padStart(2,'0')).join('');
    const a = document.createElement('a'), file = hash + '.' + row.类型;
    a.href = URL.createObjectURL(blob); a.download = file;
    try { a.click(); } finally { setTimeout(() => URL.revokeObjectURL(a.href),60000); }
    Object.assign(row,{结果:'待本地回读',摘要值:hash,大小:n,路径:'evidence/' + file,MIME:mime});
  } catch { row.结果 = ctrl.signal.aborted ? '请求超时' : row.结果; }
  finally { clearTimeout(timer); ctrl.abort(); }
  return result;
}""".replace('__MIMES__',json.dumps(_browser_mimes))


def _browser_url(s, host=None):
    from urllib.parse import unquote
    priv=r'token|session|auth|secret|cookie|bearer|signatur|passw|ticket|accesskey|api[-_]?key|captcha|login|logout|delete|remove|密码|密钥|令牌|(?:^|\D)1[3-9]\d{9}(?!\d)'
    _board_check(isinstance(s,str) and len(s)<=1536 and re.fullmatch(
        r'https://(?:[a-z0-9-]+\.)+gov\.cn/[A-Za-z0-9_./~%()-]*(?:\?[a-zA-Z0-9_.%=()&-]+)?',s),
        '仅接受公开 HTTPS 政务地址，不得包含身份、私有参数或片段')
    u=urlsplit(s)
    path=unquote(u.path)
    _board_check((not host or u.hostname==host) and '//' not in path and '%2f' not in u.path.lower() and
                 re.fullmatch(r'/[a-zA-Z0-9_./~()（）【】《》、，—·\u3400-\u9fff-]*',path) and
                 not re.search(r'(^|/)\.{1,2}(/|$)|'+priv,path,re.I),
                 '跨域或非公开路径，停止处理')
    keys=set()
    for part in u.query.split('&') if u.query else []:
        k,_,v=unquote(part).partition('=')
        _board_check(k in ('id','fileid','articleid','colid','classid','filename','attachmentid') and k not in keys
            and len(v)<=128 and '..' not in v and not re.search(priv,v,re.I)
            and re.fullmatch(r'[a-zA-Z0-9_.()（）【】《》、，—·\u3400-\u9fff-]+\.(pdf|zip|docx|xlsx|pptx|ofd)' if k=='filename'
                             else r'[0-9]{1,10}|[0-9a-f]{32}|[0-9a-f-]{36}',v,re.I),'链接含不受支持的参数')
        keys.add(k)
    return u.hostname


def _browser_key(row,host):
    _board_check(isinstance(row,dict) and row.get('入口') in ('a','iframe','embed','object','viewer'),'附件入口信息不完整')
    for k in ('来源页','链接'):_browser_url(row.get(k),host)
    return (row['来源页'],row['链接'],row['入口'])


def _browser_content(root,row):
    ext=row['类型']
    _board_check(isinstance(row['摘要值'],str) and re.fullmatch('[0-9a-f]{64}',row['摘要值'])
        and row['路径']=='evidence/'+row['摘要值']+'.'+ext and type(row['大小']) is int
        and 0<row['大小']<=_browser_limit and row['MIME'] in ('application/octet-stream',_browser_mimes[ext]),
        '文件名、长度、媒体类型或摘要异常')
    path=root/row['路径']
    _evidence_snapshot(root,row['路径'],hash_bytes=False)
    _board_check(_guard_path(path).stat().st_size==row['大小'],'回读大小不符')
    facts,head,tail=_evidence_snapshot(root,row['路径'])
    _board_check(facts=={k:row[k] for k in facts},'回读摘要不符')
    _board_check(not _content_warning(facts,head,tail),'文件标记异常')
    if ext=='pdf':
        _board_check(head.startswith(b'%PDF-') and tail.rstrip().endswith(b'%%EOF'),'PDF 边界异常')
    else:
        import zipfile
        _board_check(head.startswith(b'PK\x03\x04') and len(tail)>=22 and b'PK\x05\x06' in tail,'容器边界异常')
        import struct
        end=tail[tail.rfind(b'PK\x05\x06'):]
        _board_check(len(end)>=22 and 0<int.from_bytes(end[10:12],'little')<=5000 and int.from_bytes(end[12:16],'little')<=4*1024**2,'容器目录异常')
        try:
            with zipfile.ZipFile(path) as z:
                names=z.namelist()
                need={'ofd':'OFD.xml','docx':'word/document.xml','xlsx':'xl/workbook.xml','pptx':'ppt/presentation.xml'}
                _board_check(len(set(names))==len(names) and (ext=='zip' or need[ext] in names) and
                    (ext in ('ofd','zip') or '[Content_Types].xml' in names),'容器类型不符')
                _board_check(all(not f.flag_bits&1 and '..' not in f.filename.replace('\\','/').split('/')
                    and not re.search(r'^[\\/]|:',f.filename) for f in z.infolist()),'容器目录待核')
        except (zipfile.BadZipFile,struct.error,NotImplementedError,UnicodeError):raise ValueError('容器结构异常') from None
        _board_check(file_facts(root,row['路径'])==facts,'文件发生变化')
    return facts


def _browser_review(manifest):
    _board_check(_guard_path(manifest).stat().st_size<=4*1024**2,'清单过大，应按页拆分')
    try:data=read(manifest)
    except (ValueError,RecursionError):raise ValueError('浏览器清单 JSON 无效或有重复字段') from None
    check=_board_check
    check(isinstance(data,dict) and set(data)=={'格式','页面','候选','待现场核','回读'} and data['格式']=='browser-1'
          and count(data['待现场核']) and isinstance(data['候选'],list) and len(data['候选'])<=250
          and isinstance(data['回读'],list) and len(data['回读'])<=500,'浏览器清单字段或数量异常')
    host=_browser_url(data['页面'])
    demo=host=='offline.example.gov.cn'
    keys=set()
    for x in data['候选']:
        key=_browser_key(x,host)
        check(key not in keys and set(x)=={'来源页','链接','入口'},'候选重复或字段不符')
        keys.add(key)
    logs=[]; verified={}; variants={}; blocked=set(); seen=set()
    for row in data['回读']:
        key=_browser_key(row,host)
        check(key in keys,'附件来源不在本页候选中')
        fields={'来源页','链接','入口','类型','直连HTTP','浏览器HTTP','观察时间','结果'}
        if row.get('结果')=='待本地回读':fields.update({'大小','路径','摘要值','MIME'})
        check(set(row)==fields and isinstance(row['类型'],str) and row['类型'] in _browser_mimes and
              row['结果'] in ('待本地回读','请求超时','请求失败','响应受限或不完整','响应类型异常','大小超限','内容异常','摘要或下载失败')
              and (row['直连HTTP'] is None or type(row['直连HTTP']) is int and row['直连HTTP'] in (200,403))
              and (row['浏览器HTTP'] is None or type(row['浏览器HTTP']) is int and 100<=row['浏览器HTTP']<600),
              '回读字段、类型或状态异常')
        try:stamp=datetime.fromisoformat(row['观察时间'].replace('Z','+00:00'))
        except (ValueError,AttributeError):raise ValueError('观察时间异常') from None
        check(stamp.tzinfo is not None and re.fullmatch(r'[0-9T.:+Z-]{20,35}',row['观察时间']),'须提供含时区的观察时间')
        ref={k:row[k] for k in ('来源页','链接','入口','类型')}
        audit=dict(ref,直连HTTP=row['直连HTTP'],浏览器HTTP=row['浏览器HTTP'],观察时间=row['观察时间'],结果=row['结果'])
        logs.append(audit)
        seen.add(key)
        if row['结果']!='待本地回读':
            blocked.add(key[1])
            continue
        check(row['浏览器HTTP']==200,'仅完整成功响应可进入本地核对')
        try:facts=_browser_content(manifest.parent,row)
        except (ValueError,OSError,RuntimeError,OverflowError) as e:
            audit['结果']='本地未通过'
            audit['原因']=str(e) if type(e) is ValueError and str(e) in (
                '回读大小不符','回读摘要不符','文件标记异常','PDF 边界异常','容器目录异常','容器类型不符',
                '容器结构异常','容器目录待核','文件发生变化','文件名、长度、媒体类型或摘要异常'
            ) else '核实本地文件、路径或容器'
            blocked.add(key[1])
            continue
        audit.update(facts,结果='字节已核')
        variants.setdefault(key[1],set()).add((facts['摘要值'],row['类型']))
        verified[key]=dict(ref,**facts,定位='',可读性='待核',完整性='待核',公开归档=False)
    conflicts={url for url,vs in variants.items() if len(vs)>1}
    excluded=conflicts|blocked
    rows=[v for k,v in sorted(verified.items()) if k[1] not in excluded]
    summary=dict(演练=demo,候选数=len(keys),回读次数=len(logs),未尝试=len(keys-seen),待现场核=data['待现场核'],
                 字节通过数=len(rows),独立实物数=len({x['摘要值'] for x in rows}),异常链接数=len(excluded),
                 同址冲突数=len(conflicts),直连403浏览器200=sum(x['直连HTTP']==403 and x['浏览器HTTP']==200
                    and x['结果']=='字节已核' and x['链接'] not in excluded for x in logs),
                 允许自动归档=False,允许栏目结案=False)
    return dict(汇总=summary,页面=data['页面'],逐次记录=logs,附件=rows,待核链接=sorted(excluded),
                未取候选=[x for x in data['候选'] if _browser_key(x,host) not in seen],
                提醒='直连状态为现场另报。路径相对原清单目录。仍须另核真实来源、版本、完整性、可读性与隐私。')


def _browser_kit(out):
    with (out/'browser.js').open('x',encoding='utf-8',newline='\n') as f:f.write(_browser_js+'\n')
    return dict(脚本='browser.js',上限字节=_browser_limit,已联网=False,已下载=False,允许自动归档=False)


def _browser_demo(out):
    _browser_kit(out)
    root='https://offline.example.gov.cn/'
    (out/'evidence').mkdir()
    candidates=[dict(来源页=root+'detail.html',链接=root+s+'.pdf',入口=m)
                for s,m in (('agenda','viewer'),('blocked','a'),('html','iframe'),('later','embed'))]
    rows=[]
    for i,c in enumerate(candidates[:3]):
        row=dict(c,直连HTTP=403 if not i else None,浏览器HTTP=200 if i!=1 else 403,
                 类型='pdf',观察时间='2026-12-31T12:00:00.000Z',结果='响应受限或不完整')
        if i!=1:
            b=(b'%PDF-1.4\n% SYNTHETIC HEADER TEST ONLY\n1 0 obj\n<<>>\nendobj\n%%EOF\n'
               if i==0 else b'<html><title>403</title></html>')
            h=hashlib.sha256(b).hexdigest()
            row.update(路径='evidence/'+h+'.pdf',大小=len(b),摘要值=h,MIME='application/pdf',结果='待本地回读')
            (out/row['路径']).write_bytes(b)
        rows.append(row)
    p=out/'清单.json'
    write(p,dict(格式='browser-1',页面=root+'detail.html',候选=candidates,待现场核=1,回读=rows))
    return _browser_review(p)


def _browser_parser(sub):
    p=sub.add_parser('browser',help='生成同源单件附件工具并离线回读').add_subparsers(dest='action',required=True)
    for name in ('kit','review','demo','selftest'):
        q=p.add_parser(name)
        if name=='review':q.add_argument('manifest',type=Path)
        if name!='selftest':q.add_argument('--out',type=Path,required=True)


def _browser_run(a):
    if a.action=='selftest':
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            s=_browser_demo(root)['汇总']
            _board_check(s['演练'] and s['字节通过数']==s['未尝试']==s['直连403浏览器200']==1
                         and s['异常链接数']==2 and not s['允许自动归档'],'浏览器回读演练基线不符')
            p=root/'清单.json'; d=read(p)
            x=d['回读'][0]
            (root/x['路径']).write_bytes(b'X'*x['大小'])
            _board_check(_browser_review(p)['汇总']['字节通过数']==0,'未拦截摘要变化')
            for bad in ('https://offline.example.gov.cn/a.pdf?token=x','https://else.gov.cn/a.pdf'):
                try:_browser_url(bad,'offline.example.gov.cn')
                except ValueError:continue
                raise ValueError('未拦截不受支持的链接')
        return dict(状态='通过',演练=True,已联网=False,真实浏览器已验证=False,允许自动归档=False)
    if a.action=='review':report=_browser_review(a.manifest)
    a.out.mkdir(parents=True,exist_ok=False)
    if a.action=='kit':return _browser_kit(a.out)
    if a.action=='demo':report=_browser_demo(a.out)
    write(a.out/'浏览器核对.json',report)
    return report['汇总']
