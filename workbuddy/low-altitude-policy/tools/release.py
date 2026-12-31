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
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT/'src'/'low-altitude-policy'
spec=importlib.util.spec_from_file_location('updater',SRC/'scripts/update_skill.py')
u=importlib.util.module_from_spec(spec)
spec.loader.exec_module(u)

def as_json(value):
    return (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode()

def build():
    names={p.relative_to(SRC).as_posix() for p in u.tree_paths(SRC) if p.is_file()}
    u.require(names==u.PUBLIC,'发布源含多余的本地资料或缺文件，请仅在干净源码中构建')
    docs={name:u.normalized((SRC/name).read_bytes()) for name in sorted(names)}
    for key,content in docs.items():
        text=content.decode('utf-8')
        u.require(not re.search(r'(?i)(/workspace/|/home/agent|[a-z]:\\users\\|gh[pousr]_[a-z0-9]{20,}|github_pat_|-----BEGIN [A-Z ]*PRIVATE KEY|https?://[^/\s]+:[^/\s]+@)',text), '请核对可能含本机资料的文件 '+key)
        if key.endswith('.py'):
            compile(text,key,'exec')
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
