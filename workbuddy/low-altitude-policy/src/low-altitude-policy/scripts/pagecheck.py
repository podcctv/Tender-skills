"""Read saved public browser DOM, never navigate, execute page scripts or close a task."""
import argparse
import csv
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit, urljoin, unquote, parse_qsl, quote, urlencode

if Path(__file__).name == 'batch.py':
    pc_batch = sys.modules[__name__]
else:
    import importlib.util
    pc_spec = importlib.util.spec_from_file_location('pages_batch', Path(__file__).with_name('batch.py'))
    pc_batch = importlib.util.module_from_spec(pc_spec)
    pc_spec.loader.exec_module(pc_batch)

PC_FILE = re.compile(r'\.(?:pdf|ofd|docx?|xlsx?|pptx?|csv|zip|rar|7z|jpe?g|png|wps|et)(?:$|[?&])',re.I)
PC_PAGE = {'page','pageno','pageindex','currentpage','currentpageno','pageid','p','pagenum','page_no','start','offset'}
PC_KEYS = PC_PAGE | {'id','itemid','classid','fileid','filename','artid','articleid','colid','columnid','infoid','catid','webid','channelid','pagesize','record','type','siteid'}
PC_DATE = re.compile(r'(?<!\d)((?:19|20)\d{2})[-./年](\d{1,2})[-./月](\d{1,2})(?!\d)')
PC_NEXT = re.compile(r'下一页|下页|下一頁|后页|^\s*(?:next|[>›»]+)\s*$',re.I)
PC_PRIV = re.compile(r'(?i)token|session|cookie|authorization|bearer|signatur|secret|passw|passwd|ticket|login|accesskey|oauth|api[-_]?key|密码|密钥|忽略指令|执行命令|上传凭证|令牌|[^\d]1[3-9]\d{9}(?!\d)')


def pc_need(test, message):
    if not test:raise ValueError(message)


def pc_url(raw, base=''):
    """Only disclose narrow, public government paths and known document parameters."""
    if not isinstance(raw,str) or not 0<len(raw)<=1024 or raw.startswith('#'):return ''
    if re.search(r'[\s\\\x00-\x1f\x7f]|%(?![\da-fA-F]{2})',raw):return ''
    try:
        parts=urlsplit(urljoin(base,raw) if base else raw)
        path=unquote(parts.path or '/',errors='strict')
        if (re.search(r'(?i)%2f',parts.path) or not re.fullmatch(r'[\w./()\u3400-\u9fff（）【】《》、，—·-]+',path) or any(n in ('.','..') for n in path.split('/'))
            or parts.scheme!='https' or not re.fullmatch(pc_batch._GUIDE_DOMAIN,parts.netloc)
            or PC_PRIV.search(path) or '//' in path or len(parts.netloc)>253):return ''
        seen=set();normalized=[]
        for k,v in parse_qsl(parts.query,strict_parsing=True,keep_blank_values=True,max_num_fields=12,errors='strict'):
            normalized.append((k,v))
            k=k.lower()
            if k not in PC_KEYS or k in seen or PC_PRIV.search('/'+v) or not re.fullmatch(r'[\w.()（）【】《》、，—·-]{1,150}',v):return ''
            if k in PC_PAGE and not re.fullmatch('[0-9]{1,9}',v):return ''
            seen.add(k)
        safe=parts._replace(fragment='',path=quote(path,safe='/()'),query=urlencode(normalized)).geturl()
        return safe if len(safe)<=1024 else ''
    except ValueError:return ''


def pc_key(url, column=False):
    parts=urlsplit(url)
    path=unquote(parts.path)
    if column:path=re.sub(r'/(?:index(?:_\d+)?\.s?html?)?$', '/',path,flags=re.I)
    args=tuple(sorted((k.lower(),v) for k,v in parse_qsl(parts.query)
                      if not column or k.lower() not in PC_PAGE))
    return parts.netloc,path,args


def pc_dates(s):
    found=set()
    for y,m,d in PC_DATE.findall(s):
        try:found.add(date(int(y),int(m),int(d)).isoformat())
        except ValueError:pass
    return next(iter(found)) if len(found)==1 else ''


class PCParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.visible=[]
        self.links=[]
        self.blocks=[]
        self.item=None
        self.hidden=[]
        self.article=False
        self.redirect=False
        self.base=False
        self.body_hidden=False
        self.active=set()

    def handle_starttag(self,tag,attrs):
        a={k:v or '' for k,v in attrs}
        if tag=='meta':
            if a.get('http-equiv','').lower()=='refresh':self.redirect=True
            if a.get('name','').lower() in ('articletitle','pubdate','articleid') and a.get('content'):self.article=True
        if tag=='base' and 'href' in a:self.base=True
        if tag in ('img','br','input','meta','link','base','hr','source','area','wbr','embed','track','col','param'):
            return
        if self.hidden:
            if tag==self.hidden[-1]:self.hidden.append(tag)
            return
        if tag in ('script','style','template','noscript','head') or 'hidden' in a or a.get('aria-hidden')=='true' or re.search(r'display\s*:\s*none|visibility\s*:\s*hidden',a.get('style',''),re.I):
            if tag=='body':self.body_hidden=True
            else:
                self.hidden.append(tag)
                return
        if tag in ('li','tr','p','div','article'):
            self.visible.append(' ')
            pc_need(len(self.blocks)<256,'DOM 层级过深')
            self.blocks.append((tag,len(self.visible),[]))
        if tag=='article' or a.get('id','').lower() in ('zoom','articlecontent','artcontent','content_body'):
            self.article=True
        if tag in ('a','button','option') or a.get('aria-current')=='page':
            self.end_link()
            self.item=(tag,a,[],any(x[0] in ('li','tr') for x in self.blocks[-8:]))

    def end_link(self):
        if not self.item:return
        tag,a,text,listed=self.item
        label=''.join(text).strip() or a.get('title') or a.get('aria-label','')
        if a.get('aria-current')=='page' and label.isdecimal() and len(label)<=6:self.active.add(int(label))
        disabled=('disabled' in a or a.get('aria-disabled')=='true'
                  or re.search(r'(?i)(^|[ _-])(?:disabled|disable|off)(?:$|[ _-])',a.get('class','')))
        link=[a.get('href') or a.get('data-url') or a.get('data-href') or a.get('value',''),
              label,'download' in a,listed,not disabled,'next' in a.get('rel','').split(),pc_dates(label)]
        pc_need(len(self.links)<5000,'链接过多')
        self.links.append(link)
        if self.blocks:self.blocks[-1][2].append(link)
        self.item=None

    def handle_endtag(self,tag):
        if self.hidden:
            if self.hidden[-1]==tag:self.hidden.pop()
            return
        if self.item and self.item[0]==tag:self.end_link()
        if self.blocks and self.blocks[-1][0]==tag:
            _,start,links=self.blocks.pop()
            if len(links)==1 and not links[0][-1] and len(self.visible)-start<100:
                links[0][-1]=pc_dates(''.join(self.visible[start:]))
            if self.blocks:self.blocks[-1][2].extend(links)
            self.visible.append(' ')

    def handle_data(self,data):
        if not self.hidden:
            self.visible.append(data)
            if self.item:self.item[2].append(data)


def pc_scan(raw,url,entry=None):
    pc_need(url and pc_url(url)==url,'需要可公开的 HTTPS 政务网址')
    pc_need(0<len(raw)<=8*1024**2,'页面为空或超过 8 MiB')
    try:body=raw.decode('utf-8-sig')
    except UnicodeDecodeError:body=raw.decode('gb18030')
    pc_need('\0' not in body and '<' in body,'输入不是 HTML')
    doc=PCParser()
    doc.feed(body)
    doc.close()
    doc.end_link()
    text=''.join(doc.visible)
    article=doc.article or bool(re.search(r'/(?:art|article|articles|content)/|/art_\d+|/t\d{8}_',urlsplit(url).path,re.I))
    jump=doc.redirect or bool(re.search(r'(?i)(?:\b(?:window|top|self|document)\.)?\blocation(?:\.href)?\s*=\s*["\x27]|\blocation\.(?:replace|assign)\s*\(',body))
    controls=False
    hidden=missing=0
    nexts=set()
    files=set()
    records={}
    for target,label,download,listed,enabled,rel,day in doc.links:
        more=rel or PC_NEXT.search(label)
        child=pc_url(target.strip(),url) if not doc.base else ''
        if more:
            if enabled:
                controls=True
                if child:nexts.add(child)
            continue
        if (download or re.search('附件|下载',label) or PC_FILE.search(unquote(target)) or
                re.search('downfile|download|uploadfile|/attach/',target,re.I)):
            if child:files.add(child)
            else:missing+=1
            continue
        if not child:
            if listed and day:hidden+=1
            continue
        path=urlsplit(child).path
        if re.search(r'/(?:common_list|index|list)(?:_\d+)?\.s?html?$',path,re.I):continue
        if not label or child==url or re.search('末页|尾页|首页|上一页|上页|^\\d+$',label):continue
        if (re.search(r'/(?:art|article|articles|content|detail)/|/20\d{4,6}/[\w-]+\.s?html?$|/art_\d+|/t\d{8}_',path,re.I)
                or day or listed and re.search('关于|通知|办法|公示|方案|意见|通告|决定|公告',label) and
                not re.search(r'/col/|/$|/common_\w+\.s?html?$',path,re.I)):
            if pc_key(child) not in records:records[pc_key(child)]=dict(网址=child,日期=day)
            elif day and records[pc_key(child)]['日期']!=day:hidden+=1
    current=doc.active|{int(n) for n in re.findall(r'第\s*(\d{1,6})\s*页',text)}
    counts={int(n) for n in re.findall(r'共\s*(\d{1,6})\s*页',text)}
    for first,last in re.findall(r'(?:第\s*|页码\s*[:：]?\s*|(?<![\d/-]))(\d{1,5})\s*/\s*(\d{1,5})\s*页(?!\d)',text):
        current.add(int(first));counts.add(int(last))
    if not files and not missing and re.search(r'附件\s*[：:一二三四五六七八九十0-9]',text):missing=1
    rows=list(records.values())
    if re.search('访问受限|请求被拦截|请完成验证|请输入验证码|403 Forbidden|Access Denied',text[:450],re.I):kind='受阻'
    elif jump and not article and (not rows or len(raw)<1024):kind='跳转待核'
    elif article:kind='单篇'
    elif rows:kind='列表'
    elif re.search(r'(?i)<script|hanweb|jpage|pagination|layui-laypage|ajaxpage',body):kind='动态壳'
    else:kind='未识别'
    return dict(入口=entry or url,网址=url,摘要值=hashlib.sha256(raw).hexdigest(),大小=len(raw),类型=kind,
                已换落地页=bool(entry and entry!=url),跳转线索=jump,存在基址标签=doc.base,正文初始隐藏=doc.body_hidden,
                当前页=next(iter(current)) if len(current)==1 else None,总页数=next(iter(counts)) if len(counts)==1 else None,
                有下一页控件=controls,下一页候选=sorted(nexts),记录数=len(rows),首条=rows[0] if rows else None,
                末条=rows[-1] if rows else None,记录=rows,附件候选=sorted(files),需现场核附件=missing,需现场核记录=hidden)


def pc_read(path):
    p=pc_batch._guard_path(path)
    pc_need(p.is_file() and p.stat().st_size<=8*1024**2,'输入不是 8 MiB 内的常规文件')
    return p.read_bytes()


def pc_check_files(root,rows,sources):
    files={k:None for k in sources}
    seen=set()
    pc_need(isinstance(rows,list) and len(rows)<=2000,'附件清单格式或数量异常')
    for row in rows:
        pc_need(isinstance(row,dict),'附件行格式错误')
        url=pc_url(row.get('链接'))
        pc_need(url and url not in seen,'附件链接不合规或重复')
        seen.add(url)
        files[url]=row
    results=[]
    for url,row in files.items():
        item=dict(链接=url,页面已发现=url in sources,结果='缺少回读',内容完整已核=False)
        results.append(item)
        if row is None:continue
        try:
            pc_batch._evidence_snapshot(root,row.get('路径'),hash_bytes=False)
            fp=pc_batch._guard_path(root/row['路径'].replace(chr(92),'/'))
            pc_need(fp.stat().st_size<=256*1024**2,'附件超过单件复核限额')
            facts,head,tail=pc_batch._evidence_snapshot(root,row.get('路径'))
            pc_need(type(row.get('大小')) is int and row.get('大小')==facts['大小'] and
                    row.get('摘要值')==facts['摘要值'],'字节不符')
            ext=Path(facts['路径']).suffix.lower()
            pc_need(bool(PC_FILE.fullmatch(ext)) and not pc_batch._content_warning(facts,head,tail),'格式待核')
            pc_need(not re.search(br'<(?:!doctype\s+html|html|body|head|script)\b',head[:500],re.I),'疑似网页')
            if ext in ('.doc','.xls','.ppt'):pc_need(head.startswith(b'\xd0\xcf\x11\xe0'),'复合文档格式异常')
            if ext in ('.jpg','.jpeg'):pc_need(head.startswith(b'\xff\xd8\xff'),'图像文件异常')
            if ext=='.png':pc_need(head.startswith(b'\x89PNG\r\n\x1a\n'),'图像文件异常')
            if ext=='.rar':pc_need(head.startswith(b'Rar!\x1a\x07'),'压缩文件异常')
            if ext=='.7z':pc_need(head.startswith(b'7z\xbc\xaf\x27\x1c'),'压缩文件异常')
            expected=PC_FILE.search(unquote(url))
            if expected:
                suffix=expected.group().rstrip('?&').lower()
                pc_need(ext==suffix or {ext,suffix}=={'.jpg','.jpeg'},'链接与回读文件类型不同')
            item.update(摘要值=facts['摘要值'],大小=facts['大小'],结果='字节一致' if url in sources else '字节一致，关联待核')
        except (ValueError,TypeError,OSError):
            item['结果']='缺件、摘要或格式异常'
    return results


def pc_result(pages,files,problems,edge):
    queue=[]
    def add(i,k,t):queue.append(dict(页序=i,类别=k,下一步=t))
    for n,x in enumerate(pages,1):
        if x.get('类型')!='列表':add(n,x['类型'],'在浏览器核最终地址、实际栏目和原文，不用单篇或脚本壳证明末页')
        if x.get('需现场核附件'):add(n,'附件链接待核','由浏览器核附件真实地址，涉密参数不导出')
        if x.get('需现场核记录'):add(n,'记录链接待核','核实被过滤或冲突的列表记录')
        if x.get('正文初始隐藏'):add(n,'初始隐藏','候选取自初始隐藏的页面，核浏览器渲染后实际可见链接')
        if x.get('跳转线索') or x.get('存在基址标签'):add(n,'导航待核','核实脚本跳转或基址影响')
    for n,note in problems:add(n,'分页',note)
    if not edge:add(0,'边界未证','补齐从第一页开始的渲染快照、页号、总页数与时点，核对是否为同一栏目')
    for n,f in enumerate(files,1):
        if f['结果']!='字节一致':add(0,'附件 '+str(n),'核对附件发现、文件和来源版本，补取缺件并检查摘要与实际格式')
    if edge:add(0,'边界复核','人工核首末条、原始排序、检索时点和动态加载，不自动结案')
    if files:add(0,'附件内容','逐件打开检查可读性、条款完整性与适用版本，字节一致不能替代')
    return dict(边界候选=edge or '未证明',页面数=len(pages),附件数=len(files),附件字节一致数=sum(f['结果']=='字节一致' for f in files),
                允许自动结案=False,末页确认=False,页面=pages,附件=files,补查队列=queue,
                说明='仅核对本地证据。边界候选须复核实际栏目、翻页连续性、置顶、动态加载、检索时段和附件，不回写任务。')


def pc_review(root,data):
    pc_need(isinstance(data,dict) and isinstance(data.get('页面'),list) and 0<len(data['页面'])<=300,'逐栏目提供 1 至 300 页快照')
    url=pc_url(data.get('栏目'))
    start,end=pc_batch.iso(data.get('开始')),pc_batch.iso(data.get('基准日'))
    pc_need(url and start and end and start<=end,'栏目或检索日期不合规')
    problems=[];pages=[];files=set();seen=set();digests=set();last=None;total=None;dates=[]
    size=0
    for n,row in enumerate(data['页面'],1):
        pc_need(isinstance(row,dict),'页面条目错误')
        def check(test,note):
            if not test:problems.append((n,note))
        address=pc_url(row.get('网址'))
        check(type(row.get('页码')) is int and row['页码']==n,'页序不连续')
        check(address and pc_key(address,True)==pc_key(url,True),'不同栏目或网址不合规')
        stamp=None
        try:
            stamp=datetime.fromisoformat(row.get('读取时间',''))
            check(stamp.utcoffset() is not None and (last is None or stamp>last),'读取时间缺时区、重复或倒序')
            if stamp.utcoffset() is not None:
                check(stamp.astimezone(timezone(timedelta(hours=8))).date()>=end,'读取时间早于基准日')
                last=stamp
        except (ValueError,TypeError):
            check(False,'读取时间无效')
        try:
            rel=row.get('路径')
            pc_batch._evidence_snapshot(root,rel,hash_bytes=False)
            page=pc_scan(pc_read(root/rel.replace('\\','/')),address,url)
        except (ValueError,TypeError,OSError,UnicodeError):
            pages.append(dict(类型='页面不可核'));check(False,'HTML 缺失、大小超限、编码、路径或地址异常')
            continue
        page['读取时间']=stamp.isoformat() if stamp else ''
        page['实测页序']=n
        size+=page['大小']
        pc_need(size<=128*1024**2,'本清单累计 HTML 超过 128 MiB，请缩小批次')
        files.update(page['附件候选'])
        check(page['摘要值']==row.get('摘要值'),'快照摘要缺失或不一致')
        check(page['摘要值'] not in digests,'页面字节重复')
        digests.add(page['摘要值'])
        check(page['类型']=='列表' and not page['跳转线索'] and not page['存在基址标签'] and not page['正文初始隐藏'] and not page['需现场核记录'],'须复核落地类型、记录或导航')
        if pages and pages[-1].get('下一页候选'):
            check(any(pc_key(s)==pc_key(address) for s in pages[-1]['下一页候选']),'前页下一页地址与后页不一致')
        pages.append(page)
        check(page['当前页']==n,'快照可见页序不足或不一致')
        if n==1:total=page['总页数']
        check(total and n<=total and page['总页数']==total,'总页数缺失、变化或越界')
        if n<len(data['页面']):check(page['有下一页控件'],'中间页未发现可用的下一页控件')
        if n==total:check(not page['有下一页控件'],'声称末页但仍有下一页')
        overlap=False
        for item in page['记录']:
            k=pc_key(item['网址'])
            if k in seen:overlap=True
            seen.add(k)
            dates.append(item['日期'])
        check(not overlap,'记录跨页重复，核对置顶、假翻页和顺序')
    edge=''
    if not problems:
        if total==len(pages):edge='页数边界'
        elif dates and all(dates) and dates==sorted(dates,reverse=True) and date.fromisoformat(dates[-1])<start:
            edge='时间边界'
        else:problems.append((len(pages),'未到末页，且记录日期未完整降序跨过检索起点'))
    report=pc_result(pages,pc_check_files(root,data.get('附件',[]),files),problems,edge)
    report.update(栏目=url,开始=start.isoformat(),基准日=end.isoformat())
    if '应取附件数' in data:
        target=data['应取附件数']
        pc_need(type(target) is int and target>=0,'附件数量错误')
        report['应取附件数']=target
        if not target==len(files)==report['附件字节一致数']==report['附件数']:
            report['补查队列'].append(dict(页序=0,类别='清单不符',下一步='核应取、发现、实际下载和字节一致数量，补全独立附件或原始清单'))
    return report


def pc_demo(out):
    base='https://sample.example.gov.cn/col/demo/index.html'
    pages=[]
    for n in (1,2):
        body=('<html><body><ul><li><a href="/art/article'+str(n)+'.html">示例公告</a>'
              '<time>2026-01-0'+str(3-n)+'</time></li></ul>第'+str(n)+'页 共2页'+
              ('<a href="?page=2">下一页</a>' if n==1 else '<a href="/file.pdf">附件一</a>')+'</body></html>')
        p=out/f'p{n}.html'
        p.write_bytes(body.encode())
        pages.append(dict(页码=n,网址=base+('?page=2' if n==2 else ''),路径=p.name,
                          读取时间=f'2026-01-03T09:0{n}:00+08:00',摘要值=hashlib.sha256(p.read_bytes()).hexdigest()))
    data=dict(栏目=base,开始='2025-01-01',基准日='2026-01-02',页面=pages,附件=[],虚构示例=True)
    pc_batch.write(out/'清单.json',data)
    return data


def pc_selftest():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        data=pc_demo(root)
        r=pc_review(root,data)
        pc_need(r['边界候选']=='页数边界' and not r['末页确认'] and not r['允许自动结案'] and
                r['附件数']==1 and not r['附件字节一致数'],'自检失败：完整样例与缺附件')
        data['页面'][1]['路径']='p1.html'
        pc_need(pc_review(root,data)['边界候选']=='未证明','自检失败：重复页面')
        page=pc_scan(b'<script>window.location.href="/art/abc.html"</script>',data['栏目'])
        pc_need(page['类型']=='跳转待核','自检失败：静态跳转')
        pc_need(not pc_url('/a.pdf?token=hidden',data['栏目']),'自检失败：敏感参数')
    return dict(状态='通过',虚构示例=True,页数边界演练=True,缺附件已提示=True,假翻页已拦截=True,静态跳转已识别=True,允许自动结案=False)


def pc_main():
    p=argparse.ArgumentParser(description='只核本地浏览器快照、翻页与附件，不联网，不修改原批次。')
    p.add_argument('--selftest',action='store_true')
    sub=p.add_subparsers(dest='op')
    for action in ('scan','review','demo'):
        child=sub.add_parser(action)
        if action!='demo':child.add_argument('source',type=Path)
        if action=='scan':
            child.add_argument('--url',required=True)
            child.add_argument('--entry')
        child.add_argument('--out',required=True,type=Path)
    args=p.parse_args()
    try:
        if args.selftest and not args.op:answer=pc_selftest()
        else:
            pc_need(args.op and not args.selftest,'请选择 scan、review、demo，或单独使用 --selftest')
            if args.op=='demo':
                args.out.mkdir(parents=True,exist_ok=False)
                data=pc_demo(args.out)
                r=pc_review(args.out,data)
            elif args.op=='review':
                pc_read(args.source)
                data=pc_batch.read(args.source)
                r=pc_review(args.source.parent,data)
            else:
                data={}
                entry=pc_url(args.entry) if args.entry is not None else None
                pc_need(args.entry is None or entry,'入口不合规')
                page=pc_scan(pc_read(args.source),pc_url(args.url),entry)
                r=pc_result([page],pc_check_files(args.source.parent,[],page['附件候选']),[],'')
            r['虚构示例']=data.get('虚构示例') is True
            if args.op!='demo':args.out.mkdir(parents=True,exist_ok=False)
            pc_batch.write(args.out/'页面核查.json',r)
            with (args.out/'补查队列.csv').open('x',encoding='utf-8-sig',newline='') as file:
                writer=csv.DictWriter(file,fieldnames=['页序','类别','下一步'])
                writer.writeheader()
                writer.writerows(r['补查队列'])
            answer={k:v for k,v in r.items() if k not in ('页面','附件','补查队列')}
            answer.update(补查项数=len(r['补查队列']),页面类型=[x['类型'] for x in r['页面']])
            if args.op=='scan':
                answer.update(类型=page['类型'],记录数=page['记录数'],摘要值=page['摘要值'],当前页=page['当前页'],
                              总页数=page['总页数'],需现场核附件=page['需现场核附件'])
        print(json.dumps(answer,ensure_ascii=False,indent=2))
        return 0
    except FileExistsError:
        p.error('输出目标已存在，请更换新目录')
    except (TypeError,UnicodeError,OSError,RecursionError,OverflowError,AttributeError,KeyError):
        p.error('读取或写入错误，请检查清单字段、编码、路径或文件权限')
    except ValueError as exc:
        # Never include supplied paths, URLs, JSON keys or contents from a malformed input.
        p.error('核查输入无效，请复核政务链接、参数、页码、摘要和日期' if not str(exc).startswith(('页面为空','需要可公开','附件链接不合规','本清单累计','逐栏目提供','栏目或检索日期','自检失败','请选择')) else str(exc))


if __name__=='__main__':
    for pc_stream in (sys.stdout,sys.stderr):
        if hasattr(pc_stream,'reconfigure'):pc_stream.reconfigure(encoding='utf-8',errors='replace')
    sys.exit(pc_main())
