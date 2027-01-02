#!/usr/bin/env python3
"""Build only reviewed, explicitly distributable files. Run from a clean checkout."""
import importlib.util
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import textwrap
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT/'src'/'low-altitude-policy'
spec=importlib.util.spec_from_file_location('updater',SRC/'scripts/update_skill.py')
u=importlib.util.module_from_spec(spec)
spec.loader.exec_module(u)

def as_json(value):
    return (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode()

def packaged_sources():
    # Previous updaters only accept the established archive paths. Bundle audited text
    # assets and the CLI at build time without eval, runtime extraction or new dependencies.
    additions={'references/areas.csv','references/nav-zj.csv','scripts/opportunity.py','references/opportunity.md'}
    additions.update({'scripts/pagecheck.py','references/pagecheck.md'})
    modules=('territory','evidencecare','gapscan','learning','shelf','supply','money','tenderflow','flowview','trace','priority','marketarea','deskview','market','browserproof','columns','scenes','pulse','rowcheck','depot','stability','clientmap','efficiency','operations','health','notice','tracking','feedback','transfer','renewal','govproc','radar','collectview','collect','fetchpublic','selection','order','solo','intake','retryqueue','cyclesearch','cycle','reconcile','discoverycheck','newdoc','daymetrics','dayruns','pilot','briefing','acquire','municipal','pdfproof','closure','cityflow','columnproof','opaqueproof','issuedfile','columnhandoff','issuedidentity','cityfiling')
    # The candidate filter is internal. Its user-facing instructions are in intake.md.
    guides=tuple(n for n in modules if n not in ('selection','retryqueue','cyclesearch','reconcile','municipal','pdfproof','closure','columnproof','opaqueproof','issuedfile','columnhandoff','issuedidentity'))
    additions.update({'scripts/'+n+'.py' for n in modules}|{'references/'+n+'.md' for n in guides})
    names={p.relative_to(SRC).as_posix() for p in u.tree_paths(SRC) if p.is_file()}
    u.require(names==u.PUBLIC|additions,'发布源含多余的本地资料或缺文件，请仅在干净源码中构建')
    docs={name:u.normalized((SRC/name).read_bytes()) for name in sorted(names)}
    for key,content in docs.items():
        text=content.decode('utf-8')
        u.require(not re.search(r'(?i)(/workspace/|/home/agent|[a-z]:\\users\\|gh[pousr]_[a-z0-9]{20,}|github_pat_|-----BEGIN [A-Z ]*PRIVATE KEY|https?://[^/\s]+:[^/\s]+@)',text), '请核对可能含本机资料的文件 '+key)
        if key.endswith('.py'):
            compile(text,key,'exec')
    def insert(body,tag,replacement,indent=''):
        left=indent+'# bundle:'+tag+':start'
        right=indent+'# bundle:'+tag+':end'
        u.require(body.count(left)==body.count(right)==1 and body.index(left)<body.index(right),'缺少唯一插入点')
        return body.split(left)[0]+textwrap.indent(replacement,indent)+body.split(right)[1]
    assets={n:docs.pop('references/'+n).decode('utf-8-sig') for n in ('areas.csv','nav-zj.csv')}
    batch=insert(docs['scripts/batch.py'].decode(),'data',
                 '_catalog_assets = '+repr(assets)+'\ndef _catalog_text(name):return _catalog_assets[name]')
    batch=insert(batch,'opportunity',docs.pop('scripts/opportunity.py').decode(),'        ')
    page_source=docs.pop('scripts/pagecheck.py').decode()
    batch=insert(batch,'pagecheck',page_source,'        ')
    batch=insert(batch,'coordination','\n\n'.join(docs.pop('scripts/'+n+'.py').decode() for n in modules))
    # Reuse the reviewed scanner, with no CLI side effects when loaded as a function.
    scanner=page_source.split('if Path(__file__).name')[0]+page_source[page_source.index('PC_FILE ='):page_source.index('def pc_read(')]
    batch=insert(batch,'feedbackscan',scanner+'\nreturn pc_scan\n','    ')
    for n in guides:docs['references/batch.md']+=b'\n'+docs.pop('references/'+n+'.md')
    compile(batch,'scripts/batch.py','exec')
    docs['scripts/batch.py']=batch.encode()
    docs['references/batch.md']+=b'\n'+docs.pop('references/opportunity.md')
    docs['references/batch.md']+=b'\n'+docs.pop('references/pagecheck.md')
    u.require(set(docs)==u.PUBLIC,'发行目录错误')
    return docs

def build():
    docs=packaged_sources()
    version=u.parse_info(docs['SKILL.md'])
    docs[u.INVENTORY]=as_json({'name':u.NAME,'version':version,'files':{k:u.sha(v) for k,v in docs.items()}})
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w') as z:
        for key,content in sorted(docs.items()):
            entry=zipfile.ZipInfo(u.NAME+'/'+key,(2025,1,1,0,0,0))
            entry.create_system=3
            entry.external_attr=0o100644 << 16
            z.writestr(entry,content,compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
    blob=output.getvalue()
    meta={'name':u.NAME,'version':version,'size':len(blob),'sha256':u.sha(blob),
          'updater_sha256':u.sha(docs['scripts/update_skill.py'])}
    with tempfile.TemporaryDirectory() as t:
        stage=Path(t)/u.NAME
        u.require(u.extract(blob,meta['sha256'],stage)==version,'导出失败')
        u.smoke(stage)
    return meta,blob

if __name__=='__main__':
    meta,blob=build()
    target=ROOT/'dist'/(u.NAME+'-'+meta['version']+'.zip')
    target.parent.mkdir(exist_ok=True)
    if target.exists():
        u.require(target.read_bytes()==blob,'版本对应的压缩包已存在且内容不同，请先递增版本')
    else:
        target.write_bytes(blob)
    (ROOT/'release.json').write_bytes(as_json(meta))
    print(as_json(meta).decode())
    installer=target.parent/('install-'+meta['version']+'.py')
    script=u.normalized((SRC/'scripts/update_skill.py').read_bytes())
    if installer.exists():
        u.require(installer.read_bytes()==script,'已有同版本安装脚本，禁止覆盖')
    else:
        installer.write_bytes(script)
