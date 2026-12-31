#!/usr/bin/env python3
"""从一份已保存的政务网页生成可追溯的 JSON。仅使用 Python 3.10+ 标准库。"""
import argparse
import codecs
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, unquote

VOID = set("area base br col embed hr img input link meta param source track wbr".split())
IGNORE = set("script style noscript template head title svg canvas".split())
SHELL = set("nav footer aside form button".split())
BLOCK = set("address article blockquote caption dd div dl dt fieldset figure figcaption h1 h2 h3 h4 h5 h6 header hr li main ol p pre section table tbody td tr th ul".split())
NOISE = re.compile(r"(^|[ _-])(nav(igation)?|breadcrumb|footer|sidebar|share|related|print-btn|tools|recommend|copyright|pager|menu|crumb|position|weixin|sitemap|search)([ _-]|$)", re.I)
MAIN = re.compile(r"trs[_-]?editor|zoom(con)?\b|ucap[-_]?content|zw[-_]?con|zhengwen|article[-_]?(content|body|text|detail)|content[-_]?(body|text|detail)|detail[-_]?(box|txt|content|text)|text[-_]?content|news[-_]?(con|body|text)|rich_media_content|nfw[-_]?content|^zw$|^正文$", re.I)
ATT = re.compile(r"附\s*[件表图录]|附送|文件下载|点击下载|下载[地址链接]*|原文下载|政策原文|查看原文|原始文件|红头文件|相关材料|样表|附文|电子版|attach|down(file|load)|filedown|getfile|download", re.I)
EXT = re.compile(r"\.(pdf|ofd|docx?|docm|dotx?|xls[xmb]?|csv|ppt[xm]?|wps|wpt|et|ett|dps|dpt|odt|ods|odp|rtf|txt|zip|rar|7z|tar|gz|bz2|png|jpe?g|jpe|jfif|gif|bmp|tiff?|webp|avif|svg|heic|shp|shx|dbf|prj|cpg|kml|kmz|gml|geojson|json|xml|gpkg|dwg|dxf|cad|gdb|gpx|mp4|mov|mp3|wav|flv|m4v|m3u8)(?![\w.]*[a-zA-Z0-9])", re.I)
DOCNO = re.compile(r"(?:[\u3400-\u9fffA-Za-z]{1,16}\s*[〔【\[(﹝]\s*(?:19|20)\d{2}\s*[〕】\])﹞]\s*\d{1,6}\s*号|(?:[\u3400-\u9fff]{0,16}?(?:令|公告)\s*)?(?:第\s*\d{1,5}\s*号)|(?:[\u3400-\u9fff]{1,14}令\s*)?(?:19|20)\d{2}\s*年\s*第\s*\d+\s*号|[A-Z]{2,10}\d{0,4}[-—](?:19|20)\d{2}[-—]\d{3,6})")
DATE = re.compile(r"(?<!\d)(?:(?:19|20)\d{2}\s*(?:年\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*[日号])?|[./-]\d{1,2}[./-]\d{1,2})(?:\s*\d{1,2}(?:[:时]\d{1,2}分?|时))?|[二一][〇零○一二三四五六七八九]{3}年[一二三四五六七八九十]{1,3}月[一二三四五六七八九十]{1,3}日|(?:19|20)\d{2}\s*年?\s*(?:至|到|[-~–—])\s*(?:19|20)\d{2}\s*年?)")
CHANGE = re.compile(r"废止|停止执行|不再执行|失效|修改|修正|修订|替代|取代|继续有效|现行有效|有效期|延长|延期|到期|施行|生效|实施期限|试行|暂行|废改立|清理结果|征求意见|草案|重新公布|重新发布|撤销|终止|作废|不再适用")
LABEL = re.compile(r"成文日期|发布时间|发文时间|发布日期|施行日期|实施时间|生效日期|索引号|发文字号|文号|发文机关|发布机构|发布单位|公开日期|主题分类|效力状态|有效性|是否有效|有效期|更新时间|来源\s*[:：]")

def clean(t):
    return ' '.join(t.replace('\u200b', '').replace('\ufeff', '').split())

def decode(raw, forced):
    if forced:
        return raw.decode(forced), forced, []
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode('utf-16'), 'utf-16', []
    m = re.search(rb'charset\s*=\s*["\x27\s]*([\w.-]+)',raw[:16384],re.I)
    hint = m.group(1).decode('ascii','ignore').lower() if m else ''
    for enc in ('utf-8-sig' if raw.startswith(codecs.BOM_UTF8) else 'utf-8', 'gb18030' if hint in ('gbk','gb2312','gb-2312') else hint, 'gb18030'):
        if not enc: continue
        try:
            return raw.decode(enc), enc, []
        except (LookupError, UnicodeError):
            pass
    return raw.decode('utf-8','replace'),'utf-8', ['网页编码无法确定，有替换字符，请指定 --encoding 重新解析。']

class Node:
    def __init__(self, tag, attrs, parent=None):
        self.tag, self.attrs, self.parent = tag, dict(attrs), parent
        self.kids = []
        self.key = ' '.join(str(self.attrs.get(a) or '') for a in ('id','class','role','itemprop')).strip()
        self.hidden = tag in IGNORE or 'hidden' in self.attrs or (self.attrs.get('aria-hidden') or '').lower()=='true' or bool(re.search(r'display\s*:\s*none|visibility\s*:\s*hidden', self.attrs.get('style') or '',re.I))
        self.noise = bool(tag in SHELL or NOISE.search(self.key))
        if parent: parent.kids.append(self)

class Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = self.cur = Node('root',[])
        self.nodes = []
    def handle_starttag(self,tag,attrs):
        if self.cur.tag == tag and tag in ('p','li','tr','td','th'):
            self.cur=self.cur.parent
        n = Node(tag,attrs,self.cur)
        self.nodes.append(n)
        if tag not in VOID: self.cur=n
    def handle_endtag(self, tag):
        x=self.cur
        while x.parent:
            if x.tag==tag:
                self.cur=x.parent
                break
            x=x.parent
    def handle_data(self,data):
        self.cur.kids.append(data)

def parents(n):
    while n:
        yield n
        n=n.parent

def visible(n):
    return not any(x.hidden for x in parents(n))

def plain(n):
    if isinstance(n,str): return n
    if n.tag in ('script','style','template','noscript') or (n.hidden and n.tag not in ('title','head')): return ''
    return ''.join(plain(c) for c in n.kids)

def blocks(n, skip=True):
    # 网页以表格布局时，外层单元格可能嵌套整篇文件。只折叠最内层数据行。
    nested_rows=set()
    stack=[n]
    while stack:
        item=stack.pop()
        if item.tag=='table':
            nested_rows.update(p for p in parents(item) if p.tag=='tr')
        stack.extend(c for c in item.kids if isinstance(c,Node))
    out,buf=[],[]
    def flush():
        val=clean(''.join(buf))
        buf.clear()
        if val: out.append({'类型':'段落','文本':val})
    def walk(x):
        if isinstance(x,str):
            buf.append(x)
            return
        if x.hidden or (skip and x.noise): return
        if x.tag=='tr' and x not in nested_rows:
            flush()
            cells=[clean(plain(c)) for c in x.kids if isinstance(c,Node) and c.tag in ('td','th')]
            if any(cells) and (len(cells)>1 or not any(isinstance(t,Node) and t.tag in BLOCK for c in x.kids if isinstance(c,Node) for t in c.kids)):
                out.append({'类型':'表格行','单元格':cells,'文本':' | '.join(cells)})
                return
        boundary=x.tag in BLOCK or x.tag=='br'
        if boundary: flush()
        for c in x.kids: walk(c)
        if boundary: flush()
    walk(n)
    flush()
    return out

def region(tree):
    body=next((x for x in tree.nodes if x.tag=='body'),tree.root)
    # 候选自下而上聚合，避免反复遍历长页面的每一层。
    choices=[]
    for n in reversed([tree.root]+tree.nodes):
        n.size=sum(len(clean(c)) if isinstance(c,str) else c.size for c in n.kids) if not (n.hidden or n.noise) else 0
        n.links=n.size if n.tag=='a' else sum(c.links for c in n.kids if isinstance(c,Node))
        if n.tag not in ('main','article','div','section','td','span','body','root'): continue
        rank=6 if MAIN.search(n.key) else 5 if n.tag=='article' else 4 if n.tag=='main' else 3 if re.search('content|detail|article|main|txt|text',n.key,re.I) else 0
        if not rank or not n.size or any(x.noise or x.hidden for x in parents(n)): continue
        score=(n.size-n.links*.85)**.45*(1+rank*.7)
        choices.append((score,n))
    if not choices: return body,True
    chosen=max(choices,key=lambda pair:pair[0])[1]
    if chosen.size<60 and body.size>chosen.size*6: return body,True
    return chosen,False

def httpjoin(base, value):
    value=value.strip()
    if not value or value.startswith('#'): return ''
    try:
        u=urljoin(base,value)
        p=urlsplit(u)
        if p.scheme not in ('http','https') or not p.hostname or p.username is not None or p.password is not None: return ''
        if any(ord(c)<32 for c in value): return ''
        return u
    except ValueError: return ''

def pick_files(tree,main,url,warn):
    base=url
    tag=next((n for n in tree.nodes if n.tag=='base' and n.attrs.get('href')),None)
    if tag:
        base=httpjoin(url,tag.attrs['href']) or url
        if urlsplit(base).netloc!=urlsplit(url).netloc: warn.append('网页指定了跨站 base 地址，请核对相对链接解析结果。')
    bucket={}
    blocked=0
    for n in tree.nodes:
        if n.tag not in ('a','img','embed','object','iframe','source','video','audio','area','input','button','span','div'): continue
        if any(x.tag in ('script','style','template','noscript','head') for x in parents(n)): continue
        a=n.attrs
        keys=['href','src','data-href','data-src','data-original','data-url','data-file','data-fileurl','data-download','data-path','fileurl','data-attachment','data-lazy-src']
        if n.tag=='object': keys.append('data')
        vals=[(key,a.get(key)) for key in keys if a.get(key)]
        if not vals and not a.get('onclick'): continue
        # onclick、javascript:、data: 只做缺口提示，不解释其中代码。
        inside=main in parents(n)
        caption=clean(a.get('download') or a.get('title') or a.get('alt') or (a.get('value') if n.tag=='input' else '') or (plain(n) if n.tag in ('a','button') or (n.tag in ('span','div') and n.size<=240) else ''))[:240]
        context=' '.join(x.key for x in list(parents(n))[:4])
        parent_text=clean(plain(n.parent))[:160] if n.parent and getattr(n.parent,'size',0)<=300 else ''
        around=bool(ATT.search(context+' '+parent_text))
        explicit=('download' in a or bool(ATT.search(caption)))
        found=False
        for attr,v in vals:
            u=httpjoin(base,v)
            if not u: continue
            decoded=unquote(unquote(u))
            ext=EXT.search(decoded) or EXT.search(caption)
            marker=explicit or around or bool(ATT.search(decoded))
            if not (marker or ext or (inside and n.tag in ('img','object','embed','iframe','audio','video','source')) or attr.startswith('data-file')): continue
            if any(x.noise for x in parents(n)) and not explicit: continue
            if n.tag=='img' and not inside and not (explicit or around): continue
            found=True
            category='正文图片或扫描件' if n.tag=='img' else '嵌入内容' if n.tag in ('iframe','object','embed','audio','video','source') else '附件或正文链接'
            item = {
                '名称': caption, '类型': category,
                '扩展名线索': ext.group(1).lower() if ext else '',
                'URL': u, '原始属性值': v, '属性': n.tag+'.'+attr,
                '位于主文区': inside, '跨主机': urlsplit(u).hostname != urlsplit(url).hostname,
            }
            if u not in bucket or (not bucket[u]['名称'] and caption): bucket[u]=item
        if not found and (explicit or around or (inside and n.tag in ('img','embed','iframe'))):
            blocked+=1
    if blocked: warn.append(f'发现{blocked}处附件或嵌入内容链接未能解析为 HTTP(S)，可能含脚本、内联数据或占位符，须人工核对。')
    return list(bucket.values()),base

def hints(items,pattern):
    rows=[]
    seen=set()
    for pos,raw in items:
        s=unicodedata.normalize('NFKC',raw)
        for match in pattern.finditer(s):
            t=match.group().strip()
            if (pos,t) in seen: continue
            seen.add((pos,t))
            rows.append({'候选':t,'位置':pos,'上下文':s[max(0,match.start()-28):match.end()+38]})
    return rows

def extract(raw,url,encoding=None):
    if not httpjoin('',url) or any(c.isspace() for c in url): raise ValueError('请输入不含账号密码的 HTTP(S) 绝对原始网址。')
    html,enc,warn=decode(raw,encoding)
    tree=Tree()
    tree.feed(html)
    tree.close()
    metas=[]
    for n in tree.nodes:
        if n.tag!='meta': continue
        a=n.attrs
        k=a.get('name') or a.get('property') or a.get('itemprop') or a.get('http-equiv') or ('charset' if 'charset' in a else '')
        val=a.get('content') or a.get('charset') or ''
        if k and val and not re.search('token|csrf|cookie|nonce|secret|session|api.key',k,re.I): metas.append({'键':k,'值':clean(val)})
    main,fallback=region(tree)
    title=next((clean(plain(n)) for n in tree.nodes if n.tag=='h1' and visible(n) and clean(plain(n))), '')
    title=title or next((m['值'] for m in metas if m['键'].lower() in ('articletitle','og:title','title')), '')
    title=title or next((clean(plain(n)) for n in tree.nodes if n.tag=='title'),'')
    body=blocks(main)
    for i,b in enumerate(body,1): b['序号']=i
    content='\n'.join(b['文本'] for b in body)
    lines=blocks(tree.root)
    fields=[b['文本'] for b in lines if LABEL.search(b['文本']) and len(b['文本'])<=240]
    files,base=pick_files(tree,main,url,warn)
    items=[('标题',title)]+[('meta.'+m['键'],m['值']) for m in metas if re.search('title|date|time|文号|日期|效力|有效|publish|issue|document|number|source|name|pub',m['键'],re.I)]
    items.extend((f'页内文本块{i}',b['文本']) for i,b in enumerate(lines,1))
    items.extend((f'附件候选{i}',b['名称']) for i,b in enumerate(files,1))
    if any(b['跨主机'] for b in files): warn.append('发现跨主机链接，请复核是否为发布机构指定的附件站点。')
    if fallback: warn.append('未可靠定位主文区，已回退到页面可见文本，可能混入导航或遗漏内容。')
    if not content: warn.append('空正文。检查扫描件、附件、动态加载或失效页面，禁止直接入有效库。')
    elif len(content)<100: warn.append('正文较短，可能仅为通知标题、跳转或附件入口，请检查全文。')
    if not files: warn.append('没有识别到附件链接。请核查正文是否提及附件、附表、原件或下载入口。')
    if re.search('附件|附表|附图|下载', ' '.join(t['文本'] for t in lines)) and not any(f['类型']=='附件或正文链接' for f in files):
        warn.append('页面提到附件或下载，但没有独立文件链接，需检查内嵌表格、外链及动态下载。')
    if any(f['类型']=='正文图片或扫描件' for f in files): warn.append('正文含图片，检查是否需另行 OCR 或提取表格与盖章信息。')
    warn.extend(['逐项核对发文、公布、网页更新、施行、奖补执行、申报起止及规划期限，候选日期未作合法性校验。','核对废止、修订、延期等行为的对象和时间。引用旧文或征求意见不能确定本文件效力，须对照官方原件、现行目录及清理决定。'])
    return {
        '原始URL': url, '链接解析基址': base, '编码': enc, 
        '原件字节数': len(raw), '原件SHA256': hashlib.sha256(raw).hexdigest(),
        '正文SHA256': hashlib.sha256(content.encode()).hexdigest() if content else None,
        '标题候选': title, '页面meta': metas, '页面信息候选': fields,
        '主文区': {'标签': main.tag, '标识': main.key, '回退': fallback},
        '正文': content, '正文块': body, '附件候选': files,
        '文号候选': hints(items,DOCNO), '日期候选': hints(items,DATE),
        '修订废止及效力线索': hints(items,CHANGE), '人工复核提示': warn,
    }

def run():
    parser=argparse.ArgumentParser(add_help=False,description='离线提取一份已保存的政务 HTML，输出 UTF-8 JSON。仅生成候选信息，不联网，不执行网页代码，不下载附件。',epilog='示例：python air_policy_extract.py page.html --url https://www.example.gov.cn/news/123.html -o page.json')
    parser.add_argument('-h','--help',action='help',help='显示使用方法并退出')
    parser.add_argument('html',type=Path,help='本地 HTML 文件路径')
    parser.add_argument('--url',required=True,help='原始网页 HTTP(S) 完整网址，用于还原相对链接')
    parser.add_argument('--encoding',help='强制指定源文件编码，例如 gb18030。默认自动尝试 UTF-8、网页声明编码与 GB18030。')
    parser.add_argument('-o','--output',type=Path,help='输出 JSON 文件路径，省略时写入标准输出')
    args=parser.parse_args()
    try:
        if not args.html.is_file() or args.html.stat().st_size>16*1024*1024: parser.error('需要 16 MiB 以内的本地常规 HTML 文件。')
        if args.output and (args.output.resolve()==args.html.resolve() or (args.output.exists() and args.html.samefile(args.output))):
            parser.error('拒绝用输出文件覆盖 HTML 原件。')
        obj=extract(args.html.read_bytes(),args.url,args.encoding)
        payload=(json.dumps(obj,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
        if args.output:
            with args.output.open('xb') as stream: stream.write(payload)
        else: sys.stdout.buffer.write(payload)
    except (OSError,ValueError,LookupError,RecursionError) as e:
        parser.error(f'处理失败，请检查路径、编码或文档结构。{e}')

if __name__=='__main__':
    run()
