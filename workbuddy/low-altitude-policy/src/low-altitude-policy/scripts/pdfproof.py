"""Local proof of PDF text. No network, executable lookup or implicit permission."""


def _pdfproof_passive(raw):
    """Reject active, incremental or opaque containers before invoking the text reader."""
    why='NEW_PDF 仅核对结构明确且无活动内容的独立主件'
    check=_board_check
    check(type(raw) is bytes and 0<len(raw)<=24*1024**2 and
          re.match(rb'%PDF-(?:1\.[0-7]|2\.0)[\r\n]',raw) and raw.count(b'%%EOF')==1,why)
    end=re.search(rb'startxref\s+([0-9]{1,10})\s+%%EOF\s*\Z',raw)
    check(end and 0<int(end[1])<end.start(),why)
    table=raw[int(end[1]):end.start()]
    check(len(table)<=1100000 and table.startswith(b'xref') and table.count(b'trailer')==1
          and not re.search(rb'/Prev\b|#[0-9A-Fa-f]{2}',table),why)
    # Parse only object headers for PDF name checks. Random compressed payloads
    # can contain /JS-like bytes, and are never interpreted as dictionary names.
    offsets=[int(x) for x in re.findall(rb'(?m)^([0-9]{10})[ \t]+00000[ \t]+n\b',table)]
    offsets.sort()
    check(1<=len(offsets)<=16000 and len(set(offsets))==len(offsets),why)
    start=int(end[1])
    headers=[table]
    for left,right in zip(offsets,offsets[1:]+[start]):
        check(0<left<right<=start,why)
        block=raw[left:right].strip()
        check(block.endswith(b'endobj') and re.match(rb'[0-9]{1,7}\s+0\s+obj\b',block),why)
        stream=re.search(rb'\bstream\r?\n',block)
        head=block[:stream.start()] if stream else block
        check(len(head)<1024**2 and not re.search(rb'#[0-9a-fA-F]{2}|\bendobj\b',head[:-6]),why)
        if stream:
            check(block[:-6].rstrip().endswith(b'endstream') and
                  not re.search(rb'/(?:F|FFilter|FDecodeParms)\b',head),why)
        headers.append(head)
    raw=b'\n'.join(headers)
    # Check PDF name tokens even when an escaped byte is present in the first position.
    # A rejection is a manual-review outcome, never an instruction to rewrite a file.
    check(not re.search(rb'/(?:JavaScript|JS|Launch|OpenAction|AA|Action|AcroForm|EmbeddedFiles?|Filespec|EF|'
                        rb'RichMedia|XFA|XRef|XRefStm|ObjStm|Encrypt|Crypt|SubmitForm|GoToR|GoToE|GoTo|'
                        rb'ImportData|URI|Sound|Movie|Rendition|Screen|FileAttachment|3D|Link|Widget|'
                        rb'Hide|ResetForm|Named|SetOCGState|Thread|Trans|GoTo3DView)\b',raw,re.I)
          and not re.search(rb'/[A-Za-z0-9_.-]{0,128}#[a-fA-F0-9]{2}',raw),why)
    # An image-only scan or a broken page tree cannot satisfy the old per-page checks.
    n=len(re.findall(rb'/Type\s*/Page\b',raw))
    check(1<=n<=80 and b'/Contents' in raw and b'/Font' in raw,why)
    return n


def _pdfproof_tool(folder,tool):
    """Trust is assigned explicitly by the local operator, not by a document or PATH."""
    fail='NEW_TOOL 需本机已核准的文本提取程序绝对路径'
    check=_board_check
    check(isinstance(tool,(Path,str)),fail)
    exe=Path(tool)
    check(_offline_local(exe) and exe.name.lower()==('pdftotext.exe' if os.name=='nt' else 'pdftotext'),fail)
    exe=_evidencecare_path(exe)
    check(exe.resolve(strict=True)==exe and os.access(exe,os.X_OK)
          and not exe.is_relative_to(Path(folder).resolve(strict=True))
          and (os.name=='nt' or not exe.stat().st_mode & 0o022),fail)
    stamp=_evidencecare_stat(exe)
    check(0<stamp[2]<=100*1024**2,fail)
    with exe.open('rb') as f:
        _evidencecare_handle(f,stamp,'工具')
        magic=f.read(4)
    check(magic[:2]==b'MZ' if os.name=='nt' else magic in
          (b'\x7fELF',b'\xcf\xfa\xed\xfe',b'\xfe\xed\xfa\xcf',b'\xca\xfe\xba\xbe'),fail)
    return exe,stamp


def _pdfproof_run(executable,raw):
    """Send verified bytes to stdin. Bound stdout, stderr and time, including malformed documents."""
    import subprocess
    import threading
    args=[str(executable),'-enc','UTF-8','-eol','unix','-f','1','-l','81','-','-']
    env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','SYSTEMDRIVE'}}
    with tempfile.TemporaryFile('w+b') as source:
        source.write(raw)
        source.seek(0)
        with subprocess.Popen(args,stdin=source,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                              cwd=executable.parent,env=env,shell=False,close_fds=True,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
            outputs={}
            def drain(name,pipe,limit):
                try:
                    data=pipe.read(limit+1)
                    if len(data)<=limit:
                        outputs[name]=data
                        return
                except (OSError,ValueError):
                    pass
                try:proc.kill()
                except OSError:pass
            threads=[threading.Thread(target=drain,args=(k,s,n),daemon=True)
                     for k,s,n in (('text',proc.stdout,3000000),('errors',proc.stderr,16384))]
            try:
                for t in threads:t.start()
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise ValueError('NEW_TOOL 文本提取超时') from None
            finally:
                for t in threads:
                    if t.ident is not None:t.join(timeout=2)
            _board_check(len(outputs)==2,'NEW_TOOL 文本提取超限或未完成')
            return outputs['text'],outputs['errors'],proc.returncode


def _pdfproof_seal(raw,pages):
    """Only the caller's private journal can attest to this binding, not a user-supplied packet."""
    import zlib
    check=_board_check
    reason='NEW_TEXT 提取页数、文本或顺序需复核'
    n=_pdfproof_passive(raw)
    check(type(pages) is list and len(pages)==n
          and all(type(p) is str and 1<=len(p)<=30000 for p in pages)
          and sum(map(len,pages))<=600000,reason)
    clean=[_discovery_clean(p) for p in pages]
    check(all(len(re.findall('[\u3400-\u9fff]',p))>=8 and
              not re.search(r'[\x00-\x1f\x7f-\x9f\ufffd]',p) for p in clean),reason)
    check(not any(_discovery_sensitive(p) for p in clean) and not _discovery_sensitive(''.join(clean)),
          'NEW_PRIVACY 逐页文本提示隐私或受限信息')
    try:_discovery_pdf(raw,clean)
    except (StopIteration,KeyError,TypeError,IndexError,OverflowError,zlib.error) as exc:
        raise ValueError('NEW_PDF 页树或正文流未通过核对') from None
    return dict(格式='pdf-pages-1',摘要值=hashlib.sha256(raw).hexdigest(),大小=len(raw),
                页数=n,逐页摘要=[hashlib.sha256(p.encode('utf-8')).hexdigest() for p in pages])


def _pdfproof_check(raw,pages,proof):
    _board_check(isinstance(proof,dict) and _fp(proof)==_fp(_pdfproof_seal(raw,pages)),
                 'NEW_TEXT 逐页凭据与原件或文本不符')
    return True


def _pdfproof_extract(folder,rel,sha,tool):
    """Read a trusted local executable once. Never fall back to another executable or OCR."""
    import subprocess
    try:
        root=_evidencecare_path(folder,'dir')
        raw,old=_discovery_read(root,rel,sha,True)
        count=_pdfproof_passive(raw)
        exe,stamp=_pdfproof_tool(root,tool)
        output,errors,code=_pdfproof_run(exe,raw)
        _board_check(code==0 and not errors.strip() and 0<len(output)<=3000000,
                     'NEW_TOOL 文本提取不完整或程序报告告警')
        parts=output.decode('utf-8-sig').split('\f')
        # Require the extractor's own page delimiters. Never split by line count or
        # infer absent pages from the candidate or the page tree.
        _board_check(len(parts)==count+1 and not parts[-1].strip(),'NEW_TEXT 页界或页数不符')
        pages=[s.strip() for s in parts[:-1]]
        _pdfproof_seal(raw,pages)
        _board_check(_evidencecare_stat(exe)==stamp and _evidencecare_stat(root/rel)==old and
                     _discovery_read(root,rel,sha,True)[0]==raw,'NEW_BYTES 取证期间工具或原件变化')
        return pages
    except (ValueError,OSError,TypeError,RuntimeError,AttributeError,IndexError,
            KeyError,OverflowError,subprocess.SubprocessError) as exc:
        if isinstance(exc,ValueError) and re.fullmatch(r'NEW_[A-Z_]+ [\u3400-\u9fff 、，。A-Z]+',str(exc)):raise
        raise ValueError('NEW_TOOL 需核对提取程序、原件与文本完整性') from None
