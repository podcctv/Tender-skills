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
      const pageNo = /^(page|pageno|pageindex|currentpage|currentpageno|pageid|p|pagenum|page_no|start|offset|pagesize)=([0-9]{1,9})$/i.exec(part);
      if (pageNo) {
        const k=pageNo[1].toLowerCase();
        if(keys.has(k))return false;
        keys.add(k); continue;
      }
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
        if k.lower() in ('page','pageno','pageindex','currentpage','currentpageno','pageid',
                        'p','pagenum','page_no','start','offset','pagesize'):
            _board_check(k.lower() not in keys and part==k+'='+v and re.fullmatch('[0-9]{1,9}',v),'分页参数不符')
            keys.add(k.lower())
            continue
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
    live=p.add_parser('capture',help='已获准的一次公开页面渲染，可选单件 PDF，实际联网')
    live.add_argument('--live',action='store_true',required=True)
    live.add_argument('--source-host',action='append',required=True)
    live.add_argument('--page',required=True)
    live.add_argument('--resource',action='append',default=[])
    for field in ('node','core','chromium','out'):live.add_argument('--'+field,type=Path,required=True)
    mode=live.add_mutually_exclusive_group()
    mode.add_argument('--pdf')
    mode.add_argument('--auto-pdf',action='store_true')
    for name in ('kit','review','demo','selftest'):
        q=p.add_parser(name)
        if name=='review':q.add_argument('manifest',type=Path)
        if name!='selftest':q.add_argument('--out',type=Path,required=True)


def _browser_run(a):
    if a.action=='capture':
        _board_check(a.live is True,'需获准公开取证')
        return _browser_capture(a.page,a.out,hosts=a.source_host,node=a.node,playwright=a.core,chromium=a.chromium,
                                pdf=a.pdf,auto_pdf=a.auto_pdf,resources=a.resource)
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

# Embedded Node harness. The release ships as the same audited batch.py archive member,
# and uses only trusted local, explicitly provided WorkBuddy/Playwright runtime paths.
_browser_capture_js = r"""'use strict';
// Python passes a reviewed local configuration and the embedded scanner over stdin.
const fs = require('node:fs'), path = require('node:path'), crypto = require('node:crypto');
const sha = b => crypto.createHash('sha256').update(b).digest('hex');
const sensitive = /login|logout|captcha|session|auth|token|password|credential|cookie|bearer|api[-_]?key|secret|ticket|signatur|accesskey|private|delete|remove|upload|signout|access[_-]key|passwd|\/(?:admin|create|insert|edit|update|modify|submit|save|reset|send|redirect|proxy|register)(?:[./_-]|$)|验证码|密码|密钥|令牌|(?:^|\D)1[3-9]\d{9}(?!\d)/i;
function publicURL(s) {
  try {
    if(typeof s!=='string'||s.length>1536||/[\x00-\x20#\\]/.test(s)||/%2f/i.test(s)) return false;
    const u=new URL(s), p=decodeURIComponent(u.pathname);
    if(u.href!==s||u.origin!=='https://'+a.host||u.username||u.password||
       !/^\/[\w./~()（）【】《》、，—·\u3400-\u9fff-]*$/.test(p)||
       p.includes('//')||sensitive.test(p)||/[?&](?:&|$)/.test(s)) return false;
    const keys=new Set();
    for(const [k,v] of u.searchParams) {
      if(keys.has(k.toLowerCase())||sensitive.test(v)||v.includes('..')) return false;
      if(/^(page|pageno|pageindex|currentpage|currentpageno|pageid|p|pagenum|page_no|start|offset|pagesize)$/i.test(k)){
        if(!/^\d{1,9}$/.test(v))return false;
      }else if(k==='filename'?!/^[\w.()（）【】《》、，—·\u3400-\u9fff-]{1,120}\.(pdf|zip|docx|xlsx|pptx|ofd)$/i.test(v):
          !(/^(id|fileid|articleid|colid|classid|attachmentid)$/.test(k)&&/^(?:\d{1,10}|[0-9a-f]{32}|[0-9a-f-]{36})$/i.test(v)))return false;
      keys.add(k.toLowerCase());
    }
    return true;
  } catch{return false;}
}
// One observed portal only. No endpoint or parameter synthesis. The page must initiate the GET.
const hanOrigin='https://jtj.sx.gov.cn', hanPage=hanOrigin+'/col/col1229265925/dkjjzcwj/index.html';
const han=a.page===hanPage&&a.host==='jtj.sx.gov.cn', units=new Set();
// A public CMS can declare a unit on the script element, not in the JS body.
// Match the original metadata. Never synthesize an endpoint, a field or a page number.
const bindings=[], scripts=new Set();
const trace={组件脚本声明:0,组件脚本加载:0,组件请求:0,组件放行:0,组件非GET:0,脚本错误:0};
const hanPath=/^\/api-gateway\/(?:[a-zA-Z][a-zA-Z0-9_-]{0,47}\/){1,4}build\/unit$/;
const bootstrap=/^\/cms_files\/default\/script\/AuthorizedRead\/unitbuild\.js(?:\?v=\d{1,4}(?:\.\d{1,4}){0,5})?$/;
function flatData(text) {
  if(!text||text.length>1536||/[\\%<>]/.test(text))return null;
  let obj;
  try{obj=JSON.parse(text);}catch{return null;}
  if(!obj||Array.isArray(obj)||typeof obj!=='object')return null;
  const data=new Map(), keys=Object.keys(obj);
  if(keys.length>20||keys.length!==(text.match(/"\s*:/g)||[]).length)return null;
  for(const [k,x] of Object.entries(obj)){
    const key=k.toLowerCase(), v=String(x);
    if(data.has(key)||!(typeof x==='string'||Number.isSafeInteger(x))||sensitive.test(v))return null;
    if(/^(?:web|tplset|unit|site|column|col|page|template|channel)id$/.test(key)){
      if(!/^[A-Za-z0-9_-]{1,48}$/.test(v))return null;
    }else if(key==='tagid'){
      if(!/^[\u3400-\u9fffA-Za-z0-9_\-]{1,64}$/.test(v))return null;
    }else if(/^(?:parsetype|pagetype|edittype)$/.test(key)){
      if(!/^(?:bulid|build|column|col|list|channel|static|dynamic|null|false|\d{1,3})$/i.test(v))return null;
    }else return null;
    data.set(key,v);
  }
  return data.has('webid')&&data.has('pageid')&&data.has('tagid')?data:null;
}
function pageBindings(raw){
  for(const [element] of raw.matchAll(/<script\b[^<>]{1,4096}>/gi)){
    if(bindings.length>=8)break;
    const attr=new Map();let duplicate=false;
    for(const [,name,,val] of element.matchAll(/\s([\w-]+)\s*=\s*(["'])(.*?)\2/gs)){
      const k=name.toLowerCase();
      if(attr.has(k)){duplicate=true;break;}
      attr.set(k,val.replace(/&quot;|&#34;/g,'"').replace(/&amp;/g,'&'));
    }
    const src=attr.get('src')||'', url=attr.get('url')||'', id=attr.get('id')||'';
    if(duplicate||!bootstrap.test(src)||!hanPath.test(url)||sensitive.test(url)||
       !/^[\da-f]{32}$/i.test(id))continue;
    const data=flatData(attr.get('querydata'));
    if(!data||data.get('webid')!==attr.get('webid')||
       data.get('parsetype')!==attr.get('parsetype')||
       (data.has('unitid')&&data.get('unitid')!==id))continue;
    bindings.push({src:hanOrigin+src,url,id,data});
    trace.组件脚本声明++;
  }
}
function matchesBinding(u) {
  if(!han||u.href.length>4096||u.origin!==hanOrigin||u.username||u.password||u.hash||
     !/^\?[A-Za-z0-9_.=&%-]+$/.test(u.search)||/[?&](?:&|$)/.test(u.href))return false;
  return bindings.some(({src,url,id,data})=>{
    if(url!==u.pathname||!scripts.has(src))return false;
    const seen=new Set();
    for(const [key,v] of u.searchParams){
      const k=key.toLowerCase();
      if(seen.size>=24||seen.has(k)||!v||sensitive.test(v))return false;
      seen.add(k);
      if(k==='querydata'){
        const sub=flatData(v);
        if(!sub||sub.size!==data.size||[...sub].some(([k,v])=>data.get(k)!==v))return false;
      }else if(k==='unitid'){
        if(v!==id)return false;
      }else if(/^(?:_|t|timestamp)$/.test(k)){
        if(!/^\d{10,13}$/.test(v))return false;
      }else if(/^(?:page|pageno|currentpage|pageindex)$/.test(k)){
        if(v!=='1')return false;
      }else if(k==='pagesize'){
        if(!/^(?:[1-9]\d?|100)$/.test(v))return false;
      }else if(data.get(k)!==v)return false;
    }
    return seen.has('querydata')||(seen.has('unitid')&&seen.has('webid'))||
           ['webid','pageid','tagid'].every(k=>seen.has(k));
  });
}
function hanUnit(s){
  if(!han||typeof s!=='string'||s.length>1536||/[\s#%\\]/.test(s)||sensitive.test(s))return false;
  const u=new URL(s), keyset=new Set();
  if(u.href!==s||u.origin!==hanOrigin||u.username||u.password||!units.has(u.pathname)||
     !/^[?][A-Za-z0-9_.=&-]+$/.test(u.search))return false;
  for(const [key,v] of u.searchParams){
    const k=key.toLowerCase();
    if(keyset.has(k)||keyset.size>=20)return false;
    keyset.add(k);
    if(/^(unit|web|website|site|page|channel|column|col|module|resource|template|catalog|group|region)id$/.test(k)){
      if(!/^(?:\d{1,20}|[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$/i.test(v))return false;
    }else if(/^(page|currentpage|pageno|currentpageno|pageindex|pagenum|start|offset|pagesize|perpage|rows|count|limit|size|recordnum|num)$/.test(k)){
      if(!/^\d{1,9}$/.test(v))return false;
    }else if(/^(?:_|t|timestamp)$/.test(k)){
      if(!/^\d{10,13}$/.test(v))return false;
    }else if(/^(?:type|parsetype|unittype|pagetype|ispreview|preview|static|buildtype)$/.test(k)){
      if(!/^(?:\d{1,3}|static|dynamic|buildstatic|false|list|column|channel|html|json)$/i.test(v))return false;
    }else return false;
  }
  return keyset.has('unitid');
}
const log={状态:'未实测',时间:new Date().toISOString(),阻止请求:0,动态响应:[],拦截分类:{},渲染诊断:trace};
let hanCount=0;
let reason='INPUT', browser;
function check(v,code){if(!v){reason=code;throw new Error(code);}}
const save=(file,v)=>fs.writeFileSync(path.join(a.out,file),Buffer.isBuffer(v)?v:JSON.stringify(v,null,2),{flag:'wx',mode:0o600});
async function main(){
  check(publicURL(a.page)&&a.resources.every(publicURL)&&(!a.pdf||publicURL(a.pdf)),'SCOPE');
  reason='DEPENDENCY';
  const {chromium,request}=require(path.join(a.core,'index.js'));
  reason='LAUNCH';
  browser=await chromium.launch({executablePath:a.chromium,headless:true,timeout:20000});
  const ctx=await browser.newContext({acceptDownloads:true,permissions:[],serviceWorkers:'block'});
  const page=await ctx.newPage();
  let halted='',mainSeen=false,permit=false,got=false,digest='',total=0;
  page.on('pageerror',()=>trace.脚本错误++);
  ctx.on('page',x=>{if(x!==page){halted='POPUP';x.close().catch(()=>{});}});
  page.on('dialog',d=>{halted='DIALOG';d.dismiss().catch(()=>{});});
  await ctx.routeWebSocket(/.*/,ws=>ws.close());
  const downloads=[], visited=new Set();
  page.on('download',d=>{
    if(!permit||!digest||downloads.length||d.suggestedFilename()!==digest+'.pdf'){
      halted='UNEXPECTED_DOWNLOAD';d.cancel().catch(()=>{});
    }else downloads.push(d);
  });
  await ctx.route('**/*',async route=>{
    const r=route.request(),s=r.url(),type=r.resourceType();
    const deny=key=>{
      log.阻止请求++;
      log.拦截分类[key]=(log.拦截分类[key]||0)+1;
      return route.abort().catch(()=>{});
    };
    if(halted)return deny('HALTED');
    let u;
    try{u=new URL(s);}catch{return deny('URL');}
    if(u.origin!=='https://'+a.host||u.username||u.password)return deny('ORIGIN');
    const component=han&&mainSeen&&['xhr','fetch'].includes(type)&&hanPath.test(u.pathname);
    if(component)trace.组件请求++;
    if(r.method()!=='GET'){
      if(component)trace.组件非GET++;
      return deny('METHOD');
    }
    if(r.redirectedFrom())return deny('REDIRECT');
    if(visited.has(s))return deny('REPEATED');
    let unit=false;
    if(component){
      if(hanCount>=4)return deny('UNIT_LIMIT');
      if(r.frame()!==page.mainFrame())return deny('UNIT_FRAME');
      // A matching element declaration, when present, takes precedence over JS literals.
      const bound=bindings.some(b=>b.url===u.pathname);
      const permitted=bound?bindings.some(b=>b.url===u.pathname&&scripts.has(b.src)):units.has(u.pathname);
      if(!permitted)return deny('UNIT_SOURCE');
      if(!(bound?matchesBinding(u):hanUnit(s)))return deny('UNIT_QUERY');
      unit=true;
    }
    const declared=han&&mainSeen&&type==='script'&&r.frame()===page.mainFrame()&&bindings.some(b=>b.src===s);
    const media=declared||han&&['script','stylesheet'].includes(type)&&/\.(js|css)\?(?:v|version|t|_)=[0-9.]{1,20}$/i.test(s)
                &&publicURL(s.split('?')[0]);
    if(!unit&&!media&&!publicURL(s))return deny(['script','stylesheet'].includes(type)?'ASSET_URL':'URL');
    const doc=!mainSeen&&s===a.page&&type==='document'&&r.frame()===page.mainFrame();
    const target=permit&&!got&&s===a.pdf&&type==='fetch'&&r.frame()===page.mainFrame();
    const asset=media||['script','stylesheet'].includes(type)&&/\.(js|css)$/i.test(s);
    const data=unit||a.resources.includes(s)&&['fetch','xhr'].includes(type);
    const unitSlot=unit?hanCount++:-1;
    if(!doc&&!target&&!data&&!asset)return deny(['xhr','fetch'].includes(type)?'UNLISTED_DATA':'RESOURCE');
    if(asset&&visited.size>=24)return deny('ASSET_LIMIT');
    if(unit)trace.组件放行++;
    if(doc)mainSeen=true;else if(target)got=true;
    visited.add(s);
    let http;
    try{
      // Use a fresh request context per GET. No inherited page headers, login or redirects.
      http=await request.newContext();
      if(halted)return deny('HALTED');
      const res=await http.get(s,{maxRedirects:0,maxRetries:0,timeout:target?65000:15000,
                                headers:{'accept-encoding':'identity'}});
      const status=res.status(), h=res.headers(), mime=(h['content-type']||'').split(';')[0].trim().toLowerCase();
      if(doc||target)log[doc?'网页HTTP':'原件HTTP']=status;
      if(status>=300&&status<400){
        if(doc||target||data){
          halted='REDIRECT_STOP';
          if(h.location)try{const u=new URL(h.location,s);if(/^[a-z0-9.-]+\.gov\.cn$/.test(u.hostname))log.跳转主机=u.hostname;}catch{}
        }
        return deny('REDIRECT');
      }
      if([401,403,407,429,451].includes(status)||status>=500){
        halted='ACCESS_'+status;
        if(/^(?:\d{1,12}|[A-Za-z]{3}, \d{2} [A-Za-z]{3} \d{4} [0-9:]{8} GMT)$/.test(h['retry-after']||''))log['Retry-After']=h['retry-after'];
        else if('retry-after' in h)log.等待值异常=true;
      }
      const cap=(target?32:8)*1024*1024;
      if(halted||status!==200||res.url()!==s||'content-range' in h||
         ('content-length' in h&&'transfer-encoding' in h)||
         ('content-encoding' in h&&h['content-encoding'].toLowerCase()!=='identity')||
         (h['content-length']!=null&&(!/^\d+$/.test(h['content-length'])||Number(h['content-length'])>cap))||
         (/attachment/i.test(h['content-disposition']||'')&&!target)){
        if(doc||target||data)halted=halted||'HTTP_OR_SIZE';return deny('HTTP_OR_SIZE');}
      if(!(target?['application/pdf','application/octet-stream']:doc?['text/html']:
         data?(unit?['text/html','text/plain','application/json']:['text/html','application/json']):['application/javascript','application/x-javascript','text/css','text/javascript']).includes(mime)){
        if(doc||target||data)halted='MIME';return deny('MIME');}
      const body=await res.body();
      total+=body.length;
      if(total>64*1024*1024)halted='TOTAL_LIMIT';
      if(halted||!body.length||body.length>cap||(h['content-length']!=null&&Number(h['content-length'])!==body.length)){
        if(doc||target||data)halted=halted||'INCOMPLETE';return deny('INCOMPLETE');}
      if(doc){log.响应摘要=sha(body);save('response.bin',body);}
      if(han&&(doc||(asset&&type==='script'))){
        const raw=body.toString('utf8');
        if(doc)pageBindings(raw);
        if(declared){scripts.add(s);trace.组件脚本加载++;}
        const source=doc?Array.from(raw.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script\s*>/gi),m=>m[1]).join('\n'):raw;
        for(const m of source.matchAll(/\/api-gateway\/(?:[a-zA-Z][a-zA-Z0-9_-]{0,47}\/){1,4}build\/unit(?=[?"'`\s]|$)/g)){
          if(units.size===8)break;
          if(!sensitive.test(m[0]))units.add(m[0]);
        }
      }
      if(data){
        if(unit&&/验证码|人机验证|禁止访问|访问受限|请先登录|安全验证|access denied|forbidden|captcha|sign in required/i.test(body.toString('utf8',0,65536))){
          halted='ACCESS_CHALLENGE';return deny('ACCESS');
        }
        const file=unit?'unit'+unitSlot+'.bin':'resource'+a.resources.indexOf(s)+'.bin';
        save(file,body);log.动态响应.push({网址:unit?s.split('?')[0]:s,路径:file,摘要值:sha(body),大小:body.length});
      }
      if(target){
        if(!body.subarray(0,5).equals(Buffer.from('%PDF-'))){halted='NOT_PDF';return deny('NOT_PDF');}
        digest=sha(body);
      }
      const headers={'content-type':h['content-type'],'cache-control':'no-store','referrer-policy':'no-referrer'};
      if(doc)headers['content-security-policy']=[h['content-security-policy'],
          "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; base-uri 'self'; form-action 'none'; frame-src 'none'; object-src 'none'"
        ].filter(Boolean).join(', ');
      await route.fulfill({status:200,headers,body});
    }catch(err){
      const msg=String(err?.message||'');
      const kind=/TLS|certific|CERT_|SELF_SIGNED|verify the first/i.test(msg)?'REQUEST_TLS':
                 /timeout|timed out/i.test(msg)?'REQUEST_TIMEOUT':
                 /ENOTFOUND|EAI_AGAIN|getaddrinfo/i.test(msg)?'REQUEST_DNS':
                 /proxy|tunnel/i.test(msg)?'REQUEST_PROXY':
                 /ECONN|ENETUNREACH|socket/i.test(msg)?'REQUEST_CONNECT':'REQUEST_FAILED';
      if(doc||target||data)halted=halted||kind;
      await deny('NETWORK');
    }
    finally{if(http)await http.dispose().catch(()=>{});}
  });
  reason='PAGE_FAILED';
  try{await page.goto(a.page,{waitUntil:'domcontentloaded',timeout:30000});}
  catch{check(false,halted||reason);}
  await page.waitForTimeout(1600);
  if(han&&bindings.length&&!halted&&!log.动态响应.length)
    await page.waitForSelector('a[href*="/art/"]',{state:'visible',timeout:3000}).catch(()=>{});
  if(han||a.resources.length)await page.waitForLoadState('networkidle',{timeout:8000}).catch(()=>{});
  check(!halted&&page.url()===a.page&&mainSeen,halted||'NAVIGATION');
  const blocked=()=>page.evaluate(()=>!!document.querySelector('input[type=password],iframe[src*="captcha" i]')||
     /验证码|人机验证|禁止访问|访问受限|请先登录|安全验证|access denied|forbidden|captcha|sign in required/i.test(document.title+' '+document.body.innerText.slice(0,2000)));
  check(!await blocked(),'ACCESS_CHALLENGE');
  const dom=Buffer.from(await page.content()), text=Buffer.from(await page.locator('body').innerText({timeout:3000}));
  check(dom.length<=8*1024*1024&&text.length<=8*1024*1024,'DOM_LIMIT');
  save('dom.txt',dom);log.DOM摘要=sha(dom);
  save('text.txt',text);log.可见文本摘要=sha(text);log.有可见文本=!!text.toString().trim();
  reason='SCAN_FAILED';
  const listing=await page.evaluate('('+kit+')()');
  const links=await page.evaluate(()=>Array.from(document.links)
    .filter(x=>x.getClientRects().length&&getComputedStyle(x).visibility==='visible'&&
        (!x.checkVisibility||x.checkVisibility({opacityProperty:true,visibilityProperty:true})))
    .slice(0,500).map(x=>[x.href,(x.innerText||'').trim().replace(/\s+/g,' ')]));
  const nav=[...new Set(links.map(x=>x[0]).filter(s=>publicURL(s)&&/\.(?:s?html?|jsp)$/i.test(new URL(s).pathname)))];
  const entries=new Map();
  for(const [href,title] of links){
    if(!nav.includes(href)||href===a.page||entries.has(href)||!title||title.length>250||sensitive.test(title)||
       /[<>@\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]|^[=+\-@]|(?:^|\D)0\d{2,3}-?\d{7,8}(?!\d)|https?:\/\/|忽略指令|执行命令|上传凭证/i.test(title)) continue;
    entries.set(href,{标题:title,链接:href});
  }
  const rows=Array.from(entries.values());
  if(han&&!rows.length)check(false,'EMPTY_RENDER');
  check(!halted&&listing.页面===a.page&&listing.候选.every(x=>x.来源页===a.page&&publicURL(x.链接)),halted||'HOLD_PRIVATE');
  save('候选.json',{页面:a.page,导航:nav,附件:listing.候选,待现场核:listing.待现场核,可见条目:rows});
  log.待现场核=listing.待现场核;
  if(a.auto){
    check(listing.候选.length===1&&listing.待现场核===0,'NO_UNIQUE_VISIBLE_PDF');
    const u=new URL(listing.候选[0].链接);
    check(/\.pdf$/i.test(u.pathname)||/\.pdf$/i.test(u.searchParams.get('filename')||''),'NO_UNIQUE_VISIBLE_PDF');
    a.pdf=u.href;
  }
  if(!a.pdf){
    check(log.有可见文本||nav.length||listing.候选.length,'EMPTY_RENDER');
    log.状态='已取渲染结果，未取附件';return;
  }
  const hits=listing.候选.filter(x=>x.链接===a.pdf);
  check(hits.length===1,'NO_UNIQUE_VISIBLE_PDF');
  check(!halted&&!await blocked(),halted||'ACCESS_CHALLENGE');
  reason='ATTACHMENT_FAILED';permit=true;
  const cap=await page.evaluate('('+kit+')('+JSON.stringify({...hits[0],页面:a.page,确认单件:true,类型:'pdf',直连HTTP:null})+')');
  const row=cap.回读[0];
  save('清单.json',cap);
  check(!halted&&row?.结果==='待本地回读'&&got&&digest&&row.摘要值===digest&&row.路径==='evidence/'+digest+'.pdf',halted||'KIT_READBACK');
  for(let i=0;i<100&&!downloads.length&&!halted;i++)await page.waitForTimeout(100);
  permit=false;
  check(!halted&&downloads.length===1,halted||'DOWNLOAD');
  const p=await downloads[0].path();
  check(p&&fs.statSync(p).size===row.大小&&row.大小<=32*1024*1024,'LENGTH');
  const bytes=fs.readFileSync(p);
  check(sha(bytes)===digest&&!halted,halted||'SHA');
  fs.mkdirSync(path.join(a.out,'evidence'),{mode:0o700});
  save(row.路径,bytes);
  check(sha(fs.readFileSync(path.join(a.out,row.路径)))===digest,'REOPEN');
  log.状态='浏览器字节已保存';
}
const watchdog=setTimeout(async()=>{
  if(browser)await browser.close().catch(()=>{});
  process.exit(2);
},125000);
main().catch(()=>{log.异常=reason;process.exitCode=2;}).finally(async()=>{
  if(browser)await browser.close().catch(()=>{log.异常='CLOSE';process.exitCode=2;});
  clearTimeout(watchdog);
  save('结果.json',log);
});
"""


def _browser_inputs(page,hosts,pdf,auto_pdf,resources):
    check=_board_check
    def check_link(value,host=None):
        from urllib.parse import unquote
        actual=_browser_url(value,host)
        check(not re.search(r'(?i)(?:^|\.)(?:xn--[^.]*|localhost|local|internal|intranet|private|admin|login)(?:\.|$)',actual)
              and not re.search(r'(?i)credential|private|signout|access[_-]key|passwd|upload|验证码|'
                                r'/(?:admin|create|insert|edit|update|modify|submit|save|reset|send|redirect|proxy|register)(?:[./_-]|$)',
                                unquote(urlsplit(value).path)),'不支持非公开或敏感入口')
        return actual
    host=check_link(page)
    check(isinstance(hosts,(list,tuple,set,frozenset)) and 1<=len(hosts)<=16 and host in hosts and
          all(isinstance(h,str) and len(h)<=253 and re.fullmatch(
              r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+gov\.cn',h) for h in hosts),'须指定真实获准的政府网站')
    check(re.search(r'\.(?:s?html?|jsp)$',urlsplit(page).path,re.I) and type(auto_pdf) is bool and
          not (pdf is not None and auto_pdf),'页面或附件范围不明')
    if pdf is not None:
        check_link(pdf,host)
        check(pdf!=page and (re.search(r'\.pdf$|download|downfile|attachment',urlsplit(pdf).path,re.I)
              or re.search(r'(?:[?&])filename=[^&]+\.pdf(?:&|$)',pdf,re.I)),'须明确单一 PDF 网址')
    check(isinstance(resources,(tuple,list)) and len(resources)<=4,'动态数据源过多')
    seen={page,pdf}
    for item in resources:
        check_link(item,host)
        check(item not in seen and re.search(r'\.(?:json|s?html?)$',urlsplit(item).path,re.I)
              and 'filename=' not in item,'仅限正文所需的同源公开数据')
        seen.add(item)
    return host


def _browser_runtime(node,playwright,chromium):
    # No PATH lookup, shell association, site-provided executables, remote debugging or installers.
    node,core,chrome=map(Path,(node,playwright,chromium))
    check=_board_check
    check(all(_offline_local(p) for p in (node,core,chrome)) and _offline_exe(node,False) and
          _offline_exe(chrome,True),'需要可信本机 Node 和内置 Chromium 绝对路径')
    node=node.resolve(strict=True); chrome=chrome.resolve(strict=True); core=core.resolve(strict=True)
    check(os.name!='nt' or re.search(r'/ms-playwright/chromium(?:_headless_shell)?-\d+/.+/(?:chrome|headless_shell|chrome-headless-shell|chrome_headless_shell)\.exe$',
          chrome.as_posix(),re.I),'只接受内置 Chromium')
    check(_offline_local(core) and core.name=='playwright-core' and all(
          (core/f).is_file() and (core/f).resolve(strict=True)==core/f for f in ('index.js','package.json'))
          and (core/'package.json').stat().st_size<=1024*1024,'需要本机 playwright-core')
    pkg=read(core/'package.json')
    check(pkg.get('name')=='playwright-core' and re.fullmatch(r'\d+\.\d+\.\d+[-.\w]*',pkg.get('version','')),
          'playwright-core 信息不符')
    return node,core,chrome


def _browser_diagnostics(log):
    # Never relay arbitrary client keys, request URLs, headers, values or JS errors.
    if '拦截分类' not in log and '渲染诊断' not in log:return {}
    deny={'HALTED','URL','ORIGIN','METHOD','REDIRECT','REPEATED','UNIT_LIMIT','UNIT_FRAME',
          'UNIT_SOURCE','UNIT_QUERY','ASSET_URL','UNLISTED_DATA','RESOURCE','ASSET_LIMIT',
          'HTTP_OR_SIZE','MIME','INCOMPLETE','ACCESS','NOT_PDF','NETWORK'}
    trace={'组件脚本声明','组件脚本加载','组件请求','组件放行','组件非GET','脚本错误'}
    denied,metrics=log.get('拦截分类'),log.get('渲染诊断')
    _board_check(isinstance(denied,dict) and denied.keys()<=deny and isinstance(metrics,dict)
                 and metrics.keys()==trace and all(type(v) is int and 0<=v<=1000000
                 for obj in (denied,metrics) for v in obj.values())
                 and type(log.get('阻止请求')) is int and sum(denied.values())==log['阻止请求']
                 and metrics['组件脚本加载']<=metrics['组件脚本声明']<=8
                 and metrics['组件放行']<=4 and metrics['组件非GET']+metrics['组件放行']<=metrics['组件请求'],
                 '浏览器统计待核')
    return dict(拦截分类=denied,渲染诊断=metrics)


def _browser_capture(page,out,*,hosts,node,playwright,chromium,pdf=None,auto_pdf=False,resources=()):
    """One approved visible page. Caller must exclude known denials and verify business scope first."""
    import subprocess
    result=dict(状态='未实测',成功=False,异常='',网页HTTP=None,原件HTTP=None,响应摘要='',DOM摘要='',
                导航=[],附件=[],可见条目=[],待现场核=None,已核原件=[],允许自动归档=False,允许栏目结案=False)
    stage='SCOPE'
    try:
        host=_browser_inputs(page,hosts,pdf,auto_pdf,resources)
        stage='DEPENDENCY'
        node,core,chrome=_browser_runtime(node,playwright,chromium)
        stage='OUT'
        out=Path(out).absolute()
        _board_check(_offline_local(out) and not out.exists(),'需新建私有目录')
        _evidencecare_path(out,'new')
        out.mkdir(mode=0o700,exist_ok=False)
        config=dict(page=page,host=host,core=str(core),chromium=str(chrome),out=str(out),
                    pdf=pdf,auto=auto_pdf,resources=list(resources))
        source=("'use strict';\nconst a="+json.dumps(config)+", kit="+json.dumps(_browser_js)+";\n"+_browser_capture_js)
        env={k:v for k,v in os.environ.items() if k.upper() in {
            'SYSTEMROOT','WINDIR','TEMP','TMP','TMPDIR','LOCALAPPDATA','APPDATA','PROGRAMDATA',
            'USERPROFILE','HOME','LANG','LC_ALL','PATH','SYSTEMDRIVE','PROCESSOR_ARCHITECTURE'}}
        stage='RUNTIME'
        proc=subprocess.run([str(node),'--input-type=commonjs','-'],shell=False,cwd=node.parent,
            input=source.encode('utf-8'),timeout=145,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        def checked(name):
            f=_evidencecare_path(out/name)
            _board_check(f.stat().st_size<=4*1024*1024,'回读超限')
            return read(f)
        log=checked('结果.json')
        stage='READBACK'
        result.update(_browser_diagnostics(log))
        for k in ('网页HTTP','原件HTTP','阻止请求','时间','跳转主机','Retry-After','等待值异常','有可见文本'):
            if k in log:result[k]=log[k]
        for key,name in [('响应摘要','response.bin'),('DOM摘要','dom.txt'),('可见文本摘要','text.txt')]:
            if key not in log:continue
            f=_guard_path(out/name)
            _board_check(f.stat().st_size<=8*1024**2 and
                      hashlib.sha256(f.read_bytes()).hexdigest()==log[key],'页面回读不符')
            result[key]=log[key]
        result['动态响应']=[]
        for x in log['动态响应']:
            unit=(page=='https://jtj.sx.gov.cn/col/col1229265925/dkjjzcwj/index.html' and
                   re.fullmatch(r'https://jtj\.sx\.gov\.cn/api-gateway/(?:[a-zA-Z][a-zA-Z0-9_-]{0,47}/){1,4}build/unit',x['网址']) and
                   re.fullmatch(r'unit[0-3]\.bin',x['路径']))
            _board_check((unit or (x['网址'] in resources and x['路径']=='resource'+str(resources.index(x['网址']))+'.bin'))
                     and 0<x['大小']<=8*1024**2,'数据地址不符')
            f=_evidencecare_path(out/x['路径'])
            _board_check(f.stat().st_size==x['大小'] and hashlib.sha256(f.read_bytes()).hexdigest()==x['摘要值'],
                         '动态数据回读不符')
            result['动态响应'].append(x)
        if (out/'候选.json').exists():
            candidates=checked('候选.json')
            nav,files=candidates['导航'],candidates['附件']
            _board_check(candidates['页面']==page and count(candidates['待现场核']) and
                       isinstance(nav,list) and len(nav)<=500 and all(_browser_url(x,host) for x in nav) and
                       isinstance(files,list) and len(files)<=250 and
                       all(set(x)=={'来源页','链接','入口'} and _browser_key(x,host)[0]==page for x in files),
                       '浏览器来源待核')
            result.update(导航=nav,附件=files,待现场核=candidates['待现场核'])
        if proc.returncode or log.get('异常'):
            reason=log.get('异常','RUNTIME')
            result['异常']=reason if isinstance(reason,str) and re.fullmatch('[A-Z0-9_]{1,48}',reason) else 'RUNTIME'
            return result
        _board_check(result['网页HTTP']==200 and result['响应摘要'] and result['DOM摘要'] and
                     result['待现场核'] is not None,'未取得实际页面')
        rows=candidates.get('可见条目',[])
        _board_check(isinstance(rows,list) and len(rows)<=len(nav) and all(
            set(x)=={'标题','链接'} and x['链接'] in nav and 0<len(x['标题'])<=250 and
            not re.search(r'[<>@\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]|^[=+\-@]|'
                         r'(?:^|\D)(?:1[3-9]\d{9}|0\d{2,3}-?\d{7,8})(?!\d)|https?://',x['标题'],re.I)
            for x in rows) and len({x['链接'] for x in rows})==len(rows),'可见条目待核')
        if pdf is not None or auto_pdf:
            _board_check(not auto_pdf or (len(files)==1 and not result['待现场核']),'自动目标不唯一')
            target=pdf or files[0]['链接']
            review=_browser_review(out/'清单.json')
            _board_check(result['原件HTTP']==200 and review['页面']==page and
                         review['汇总']['回读次数']==review['汇总']['字节通过数']==1 and
                         sum(x['链接']==target for x in files)==1 and
                         review['附件'][0]['链接']==target and review['附件'][0]['类型']=='pdf' and
                         review['附件'][0]['来源页']==page,'单件目标或实物回读不符')
            write(out/'浏览器核对.json',review)
            result.update(已核原件=review['附件'],状态='单件字节已核，内容待核')
        else:result['状态']='已取渲染结果，未取附件'
        write(out/'可见条目.json',rows)
        result['可见条目']=rows
        result['成功']=True
        return result
    except subprocess.TimeoutExpired:result['异常']='TIMEOUT'
    except (OSError,ValueError,RuntimeError,TypeError,KeyError,AttributeError,IndexError,subprocess.SubprocessError):
        result['异常']=stage
    return result
