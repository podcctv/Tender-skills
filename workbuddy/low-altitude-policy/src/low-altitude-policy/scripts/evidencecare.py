"""Local diagnostics for references and verified, non-destructive single-file recovery."""
_evidencecare_windows=os.name=='nt'


def _evidencecare_parser(sub):
    parser=sub.add_parser('evidencecare',help='本机证据只读诊断、尝试原字节保全与单件隔离恢复')
    cmd=parser.add_subparsers(dest='care_action',required=True)
    cmd.add_parser('selftest')
    cmd.add_parser('demo').add_argument('--out',type=Path,required=True)
    vault=cmd.add_parser('archive',help='只为既有尝试按原摘要追加本机留存，不覆盖原件或改写断点')
    vault.add_argument('--folder',type=Path,required=True)
    vault.add_argument('--candidate',type=Path,action='append',default=[])
    vault.add_argument('--out',type=Path)
    vault.add_argument('--preview',action='store_true')
    vault.add_argument('--trace',action='append',default=[],metavar='ID',
                       help='仅预览，按完整尝试记录号独立核对当前原件与留存字节，可重复')
    for op in ('inspect','recover'):
        p=cmd.add_parser(op)
        p.add_argument('--folder',type=Path,required=True)
        p.add_argument('--out',type=Path,required=op=='recover')
        if op=='inspect':
            p.add_argument('--candidate',type=Path,action='append',default=[])
            p.add_argument('--relative',action='append',default=[])
        else:
            p.add_argument('--item',required=True)
            p.add_argument('--candidate',type=Path,required=True)


def _evidencecare_error(exc):
    """Stable reason codes only. Do not forward OS messages, names or private paths."""
    import errno
    reason=getattr(exc,'errno',None)
    win=getattr(exc,'winerror',None)
    if win in (32,33) or reason in (errno.EBUSY,errno.EAGAIN):return 'EVIDENCE_BUSY'
    if win==206 or reason==errno.ENAMETOOLONG:return 'EVIDENCE_LONG_PATH'
    if isinstance(exc,FileNotFoundError) or reason==errno.ENOENT:return 'EVIDENCE_MISSING'
    if isinstance(exc,PermissionError) or reason in (errno.EACCES,errno.EPERM):return 'EVIDENCE_DENIED'
    if isinstance(exc,NotADirectoryError) or reason==errno.ENOTDIR:return 'EVIDENCE_PARENT'
    if isinstance(exc,RuntimeError) or reason==errno.ELOOP:return 'EVIDENCE_BLOCKED'
    return 'EVIDENCE_IO'


def _evidencecare_path(path,kind='file'):
    """Check every existing component, including ancestors of a supplied batch root."""
    path=Path(path)
    _board_check(not str(path).startswith(('//','\\\\')) and '..' not in path.parts
                 and not (path.drive and not path.is_absolute()),'EVIDENCE_BLOCKED')
    path=path.absolute()
    _board_check(not str(path).startswith(('//','\\\\')),'EVIDENCE_BLOCKED')
    for p in reversed((path,*path.parents)):
        if p==path and kind=='new':break
        st=p.lstat()
        _board_check(not stat.S_ISLNK(st.st_mode) and not getattr(st,'st_file_attributes',0)&0x400,
                     'EVIDENCE_BLOCKED')
        if p!=path or kind=='dir':
            _board_check(stat.S_ISDIR(st.st_mode),'EVIDENCE_PARENT')
        else:
            _board_check(stat.S_ISREG(st.st_mode) and st.st_nlink==1,'EVIDENCE_BLOCKED')
            _board_check(st.st_size>0,'EVIDENCE_EMPTY')
    return path


def _evidencecare_rel(value):
    if not present(value):return None
    name=value.replace('\\','/')
    if any(not p or p.endswith((' ','.')) or re.search(r'[<>:"|?*\x00-\x1f]',p)
           or re.fullmatch(r'(?i)(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\..*)?',p)
           for p in name.split('/')):return None
    return name


def _evidencecare_stat(path):
    st=_evidencecare_path(path).lstat()
    return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns


def _evidencecare_handle(stream,stamp,label):
    """Match path and open handle, but never equate two Windows views of ctime."""
    st=os.fstat(stream.fileno())
    current=(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
    _board_check(stat.S_ISREG(st.st_mode) and st.st_nlink==1
                 and not getattr(st,'st_file_attributes',0)&0x400 and current[:4]==stamp[:4]
                 and (_evidencecare_windows or current[4]==stamp[4]),label+'已被替换或属性变化')
    return current


def _evidencecare_transfer(source,staged,stamp,size,label):
    """Compare each timestamp against itself on the same interface before and after reading."""
    flags=os.O_RDONLY|getattr(os,'O_BINARY',0)|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0)
    _board_check(_evidencecare_stat(source)==stamp,label+'发生变化')
    with os.fdopen(os.open(source,flags),'rb') as src,staged.open('xb') as dest:
        original=_evidencecare_handle(src,stamp,label)
        remain=size
        while remain:
            block=src.read(min(remain,1048576))
            _board_check(block,label+'读取不完整')
            dest.write(block)
            remain-=len(block)
        _board_check(not src.read(1),label+'大小变化')
        dest.flush()
        os.fsync(dest.fileno())
        _board_check(_evidencecare_handle(src,stamp,label)==original and _evidencecare_stat(source)==stamp,
                     label+'读取期间变化')


def _evidencecare_problem(exc):
    if isinstance(exc,ValueError) and re.fullmatch(r'EVIDENCE_[A-Z_]+',str(exc)):return str(exc)
    if isinstance(exc.__cause__,(OSError,RuntimeError)):return _evidencecare_error(exc.__cause__)
    if isinstance(exc,(OSError,RuntimeError)):return _evidencecare_error(exc)
    return 'EVIDENCE_UNSTABLE'


def _evidencecare_asset(file,as_name=None):
    """Retain no source text in the cache. Large attachments are hashed as streams."""
    try:
        stamp=_evidencecare_stat(file)
        data,head,tail=_evidence_snapshot(file.parent,file.name)
        _board_check(_evidencecare_stat(file)==stamp,'EVIDENCE_UNSTABLE')
        warning=_content_warning(dict(data,路径=as_name or file.name),head,tail)
        return ('EVIDENCE_CONTENT' if warning else 'OK'),data['摘要值'],data['大小'],stamp
    except (OSError,ValueError,RuntimeError) as exc:
        return _evidencecare_problem(exc),None,None,None


def _evidencecare_inputs(folder,extra,guards):
    def load(rel,optional=False):
        file=folder/rel
        try:stamp=_evidencecare_stat(file)
        except FileNotFoundError:
            if optional:
                guards[file]=None
                return None
            raise
        _board_check(stamp[2]<=64*1024*1024,'台账超过单件诊断范围')
        data=read(file)
        _board_check(isinstance(data,dict) and _evidencecare_stat(file)==stamp,'台账格式异常或读取期间变化')
        guards[file]=stamp
        return data
    master=load('plan.json')
    result=load('results.json')
    scope=master.get('范围号')
    _board_check(scope==result.get('范围号')==digest({k:v for k,v in master.items() if k!='范围号'}),
                 '计划与台账不属于同一范围')
    refs=[]
    def add(kind,value,sha=None,size=None,ref=None):
        _board_check(len(refs)<100000,'引用过多，请分批核对')
        name=_evidencecare_rel(value)
        tag='R'+_fp([scope,kind,len(refs),ref,value,sha,size])[:24]
        refs.append((kind,tag,name,sha,size))
    for kind,col,identity in (('文件版本','原件路径','版本号'),('附件','路径','附件号'),('检索日志','证据','任务号')):
        lines=result.get(kind)
        _board_check(isinstance(lines,list),'缺少原件、附件或检索台账')
        for row in lines:
            _board_check(isinstance(row,dict),'台账条目格式异常')
            if kind=='检索日志' and not row.get(col) and row.get('状态')=='未查':continue
            add(kind,row.get(col),row.get('摘要值'),row.get('大小'),row.get(identity))
    log=load('续查/任务进度.json',True)
    if log is not None:
        _board_check(log.get('范围号')==scope and isinstance(log.get('尝试记录'),dict),'续查记录范围或结构不符')
        for records in log['尝试记录'].values():
            _board_check(isinstance(records,list),'尝试记录须为数组')
            for row in records:
                _board_check(isinstance(row,dict),'尝试记录格式异常')
                add('尝试记录',row.get('证据'),row.get('摘要值'),row.get('大小'),row.get('记录号'))
    channel=load('栏目任务.json',True)
    if channel is not None:
        _board_check(channel.get('范围号')==scope and isinstance(channel.get('子任务'),list),'栏目台账范围或结构不符')
        for row in channel['子任务']:
            _board_check(isinstance(row,dict),'栏目任务格式异常')
            rel=row.get('证据')
            if not rel and not row.get('子任务号'):continue
            add('栏目记录',rel,ref=row.get('子任务号'))
            name=refs[-1][2]
            if not name:continue
            try:
                doc=load(name)
                _board_check(doc.get('子任务号')==row.get('子任务号') and doc.get('任务号')==row.get('任务号')
                             and isinstance(doc.get('页次记录'),list),'栏目归属不符')
                for page in doc['页次记录']:
                    _board_check(isinstance(page,dict),'页次记录格式异常')
                    add('分页快照',page.get('快照'),page.get('快照摘要'),ref=page.get('页码'))
            except (OSError,ValueError,RuntimeError):
                add('分页清单待核',None)
    for rel in extra:add('指定路径',rel)
    return scope,refs


def _evidencecare_unchanged(guards):
    for file,before in guards.items():
        try:now=_evidencecare_stat(file)
        except FileNotFoundError:now=None
        _board_check(now==before,'核验期间证据或台账发生变化，请重读静止副本')


def _evidencecare_review(folder,candidates=(),extra=()):
    folder=_evidencecare_path(folder,'dir')
    guards={}
    scope,refs=_evidencecare_inputs(folder,extra,guards)
    _board_check(len(candidates)<=64,'请仅指定已授权的候选文件，单次最多64件')
    sources=[_evidencecare_asset(Path(p).absolute()) for p in candidates]
    # Match the complete recorded digest and exact byte count, never names or MIME types.
    paths=Counter()
    claims={}
    def valid(sha):
        return isinstance(sha,str) and bool(re.fullmatch('[0-9a-fA-F]{64}',sha))
    for kind,tag,name,sha,size in refs:
        if name:
            key=os.path.normcase(name)
            paths[key]+=1
            hashes,sizes=claims.setdefault(key,(set(),set()))
            if sha not in (None,''):hashes.add(sha.lower() if valid(sha) else '?')
            if size is not None:sizes.add(size if type(size)==int and size>0 else '?')
    info={}
    formats={}
    kind_counts=Counter()
    rows=[]
    for pos,(kind,tag,name,sha,size) in enumerate(refs,1):
        kind_counts[kind]+=1
        key=os.path.normcase(name) if name else None
        matches=[]
        observed=actual_size=None
        if not name:
            code='EVIDENCE_UNSAFE_PATH' if kind!='分页清单待核' else 'EVIDENCE_MANIFEST'
        else:
            path=folder/name
            if key not in info:
                info[key]=_evidencecare_asset(path)
                status,_,_,stamp=info[key]
                if stamp or status=='EVIDENCE_MISSING':
                    if path in guards:_board_check(guards[path]==stamp,'读取期间证据变化')
                    guards[path]=stamp
            code,observed,actual_size,_=info[key]
            hashes,sizes=claims[key]
            if len(hashes)>1 or len(sizes)>1:code='EVIDENCE_CONFLICT'
            elif code=='OK':
                if sha in (None,''):code='EVIDENCE_NO_HASH'
                elif not valid(sha) or observed!=sha.lower():code='EVIDENCE_HASH'
                elif size is not None and (type(size)!=int or size!=actual_size):code='EVIDENCE_SIZE'
                elif size is None:code='HASH_ONLY'
            if (code=='EVIDENCE_MISSING' and kind in ('文件版本','附件') and name.startswith('evidence/')
                and not any(p.startswith('.') for p in name.split('/')) and valid(sha)
                and type(size)==int and size>0 and '?' not in hashes|sizes):
                for i,(state,h,n,stamp) in enumerate(sources,1):
                    if state!='OK' or h!=sha.lower() or n!=size:continue
                    file=Path(candidates[i-1]).absolute()
                    suffix=Path(name).suffix.lower()
                    if file.suffix.lower()!=suffix:
                        if (i,suffix) not in formats:
                            formats[i,suffix]=_evidencecare_asset(file,name)
                        if formats[i,suffix]!=('OK',h,n,stamp):continue
                    matches.append(i)
        rows.append(dict(序号=pos,对象号=tag,类别=kind,同类序号=kind_counts[kind],路径摘要=_fp(key)[:16] if key else None,
                         同路径引用数=paths[key],代码=code,实测大小=actual_size,
                         期望大小=size if type(size)==int else None,实测摘要=observed,
                         期望摘要=sha.lower() if valid(sha) else None,匹配候选序号=matches,
                         可隔离恢复=len(matches)==1))
    _evidencecare_unchanged(guards)
    stats=Counter(r['代码'] for r in rows)
    return dict(格式='evidencecare-1',范围摘要=_fp(scope)[:16],引用数=len(rows),唯一相对路径数=len(info),
                复用读取数=sum(paths.values())-len(info),已核字节数=stats['OK'],
                异常数=len(rows)-stats['OK']-stats['HASH_ONLY']-stats['EVIDENCE_NO_HASH'],
                待补依据数=stats['HASH_ONLY']+stats['EVIDENCE_NO_HASH'],
                可隔离恢复数=len({r['路径摘要'] for r in rows if r['可隔离恢复']}),
                代码统计=dict(stats),候选状态=[v[0] for v in sources],明细=rows,
                原批次已更改=False,允许上传=False,说明='按引用逐条核对。重复路径复用字节，保留角色。候选序号从1开始。')


def _evidencecare_destination(out,folder=None):
    path=_evidencecare_path(out,'new')
    forbidden=[REF.parent,Path.home()/'.workbuddy'/'skill-state',Path.home()/'.workbuddy'/'skills']
    if folder:forbidden.append(folder)
    _board_check(not any(path.is_relative_to(p) for p in forbidden) and not os.path.lexists(path),
                 '输出须是批次、安装及状态目录外的全新本机私有目录')
    return path


def _evidencecare_recover(folder,item,candidate,out):
    """One authorized missing object to one fresh quarantine, never alter the batch or issue a grant."""
    folder=_evidencecare_path(folder,'dir')
    target=_evidencecare_destination(out,folder)
    source=_evidencecare_path(candidate)
    review=_evidencecare_review(folder,[source])
    selected=[r for r in review['明细'] if r['对象号']==item and r['可隔离恢复']]
    _board_check(len(selected)==1,'须指定唯一缺失原件或附件，且候选与完整登记摘要、大小均相符')
    row=selected[0]
    guards={}
    _,refs=_evidencecare_inputs(folder,[],guards)
    choices=[v[2] for v in refs if v[1]==item]
    _board_check(len(choices)==1 and choices[0],'登记对象变化')
    name=choices[0]
    code,sha,size,stamp=_evidencecare_asset(source,name)
    _board_check(code=='OK' and sha==row['期望摘要'] and size==row['期望大小'],'候选内容或原件格式未通过')
    # Use inert output names even for HTML. Do not open, unpack or execute the payload.
    with tempfile.TemporaryDirectory(prefix='.care-',dir=target.parent) as tmp:
        staged=Path(tmp)/'隔离件.bin'
        _evidencecare_transfer(source,staged,stamp,size,'候选')
        _board_check(_evidencecare_asset(staged,name)[:3]==('OK',sha,size) and _evidencecare_stat(source)==stamp,
                     '隔离件独立回读或候选复核失败')
        _evidencecare_unchanged(guards)
        _board_check(review==_evidencecare_review(folder,[source]),'台账、候选或证据已变化，请重新诊断')
        receipt=dict(对象号=item,类别=row['类别'],路径摘要=row['路径摘要'],同路径引用数=row['同路径引用数'],
                     状态='已隔离核对，原批次仍缺件',文件名=staged.name,大小=size,摘要值=sha,
                     原批次已更改=False,允许上传=False,允许自动结案=False)
        write(Path(tmp)/'隔离核对.json',receipt)
        _evidencecare_destination(target,folder).mkdir(mode=0o700)
        # Reserve the name first. The receipt appears only after the independently checked bytes.
        staged.rename(target/staged.name)
        (Path(tmp)/'隔离核对.json').rename(target/'隔离核对.json')
    return receipt


def _evidencecare_demo():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        folder=root/'样例'
        (folder/'evidence').mkdir(parents=True)
        doc={'主题':'虚构演练'}
        scope=digest(doc)
        write(folder/'plan.json',dict(doc,范围号=scope))
        proof='虚构示例，正文含三份内嵌附件。'.encode()
        (folder/'evidence/body.html').write_bytes(proof)
        copy=root/'候选.txt'
        copy.write_bytes('虚构示例，历史快照。'.encode())
        facts=dict(摘要值=hashlib.sha256(proof).hexdigest(),大小=len(proof))
        record=dict(版本号='DEMO',原件路径='evidence/old.txt',大小=copy.stat().st_size,
                    摘要值=hashlib.sha256(copy.read_bytes()).hexdigest())
        write(folder/'results.json',dict(范围号=scope,文件版本=[record],
              附件=[dict(facts,路径='evidence/body.html',附件号='A'+str(i)) for i in range(1,4)],
              检索日志=[dict(任务号='S1',状态='部分',证据='../其他')]))
        report=_evidencecare_review(folder,[copy])
        _board_check(report['复用读取数']==2 and report['可隔离恢复数']==1 and
                     report['代码统计']=={'OK':3,'EVIDENCE_MISSING':1,'EVIDENCE_UNSAFE_PATH':1},'证据演练未通过')
        done=_evidencecare_recover(folder,report['明细'][0]['对象号'],copy,root/'隔离')
        _board_check(not (folder/'evidence/old.txt').exists()
                     and (root/'隔离'/done['文件名']).read_bytes()==copy.read_bytes(),'隔离演练未通过')
        sample=dict(编号='检索日志:S0001',证据='evidence/body.html',**facts)
        sample['记录号']=digest(sample)
        pinned=_evidencecare_pin(folder,sample)
        prior=_evidencecare_stat(pinned)
        _board_check(_evidencecare_pin(folder,sample)==pinned and _evidencecare_stat(pinned)==prior
                     and pinned.read_bytes()==proof and _evidencecare_match(folder,sample),'尝试留存复核未通过')
        return dict(report,虚构示例=True,离线通过=True,模拟隔离核对=done,尝试留存实写=True,同件复用=True)


def _evidencecare_run(a):
    try:
        if a.care_action in ('demo','selftest'):
            report=_evidencecare_demo()
            if a.care_action=='selftest':return {k:v for k,v in report.items() if k not in ('明细','模拟隔离核对')}
            folder=None
        else:
            folder=_evidencecare_path(a.folder,'dir')
            if a.care_action=='archive':
                target=_evidencecare_destination(a.out,folder) if a.out else None
                result=_evidencecare_archive(folder,a.candidate,preview=a.preview,trace=getattr(a,'trace',()))
                if target:
                    target.mkdir(mode=0o700)
                    write(target/'尝试保全.json',result)
                return result
            if a.care_action=='recover':
                return _evidencecare_recover(folder,a.item,a.candidate,a.out)
            report=_evidencecare_review(folder,a.candidate,a.relative)
        if a.out:
            target=_evidencecare_destination(a.out,folder)
            target.mkdir(mode=0o700)
            write(target/'证据诊断.json',report)
            return {k:v for k,v in report.items() if k!='明细'}
        return report
    except (OSError,RuntimeError) as exc:
        raise ValueError('本次证据处理未完成，保留原件并核实本机输入与输出位置。'+_evidencecare_error(exc)) from exc


def _evidencecare_record(item):
    """Validate the original attempt before deriving any storage key."""
    _board_check(isinstance(item,dict) and present(item.get('编号')) and
                 item.get('记录号')==digest({k:v for k,v in item.items() if k not in ('登记时间','记录号')}),
                 '尝试记录号不符，拒绝留存')
    rel=_evidencecare_rel(item.get('证据'))
    sha=item.get('摘要值')
    _board_check(rel and not rel.casefold().startswith('续查/尝试留存/') and
                 isinstance(sha,str) and re.fullmatch('[a-f0-9]{64}',sha),'尝试证据相对路径或原摘要不合规')
    sizes=[item[k] for k in ('大小','响应字节数') if item.get(k) is not None]
    _board_check(all(type(n)==int and n>0 for n in sizes) and len(set(sizes))<=1,'尝试登记大小有冲突')
    return rel,sha,sizes[0] if sizes else None


def _evidencecare_scope(folder):
    plan=read(_evidencecare_path(folder/'plan.json'))
    scope=plan.get('范围号')
    _board_check(scope==digest({k:v for k,v in plan.items() if k!='范围号'}),'批次范围发生变化')
    return scope


def _evidencecare_slot(folder,scope,sha):
    _board_check(re.fullmatch('[a-f0-9]{20}',scope) and re.fullmatch('[a-f0-9]{64}',sha),'留存键不合规')
    return folder/'续查'/'尝试留存'/scope/sha/'原件.bin'


def _evidencecare_bytes(path,cache,guards=None):
    """A denied response can prove an attempt. Matching bytes never certify usable policy content."""
    try:stamp=_evidencecare_stat(path)
    except FileNotFoundError:stamp=None
    if guards is not None:
        _board_check(guards.setdefault(path,stamp)==stamp,'证据读取期间变化')
    if not stamp:return None
    if (path,stamp) not in cache:
        facts=file_facts(path.parent,path.name)
        _board_check(_evidencecare_stat(path)==stamp,'证据读取期间变化')
        cache[path,stamp]=(facts['摘要值'],facts['大小'])
    return cache[path,stamp]


def _evidencecare_match(folder,item,*,cache=None,scope=None):
    """Resolve only historical attempt proofs. Current document checks must still use their original paths."""
    try:
        rel,sha,size=_evidencecare_record(item)
        cache={} if cache is None else cache
        folder=_evidencecare_path(folder,'dir')
        def same(facts):return bool(facts and facts[0]==sha and (size is None or facts[1]==size))
        # Validate the reference even when the stored bytes can prove the attempt.
        # A damaged existing vault slot must never be hidden by a good live path.
        raw=_evidencecare_bytes(folder/rel,cache)
        target=_evidencecare_slot(folder,scope or _evidencecare_scope(folder),sha)
        saved=_evidencecare_bytes(target,cache)
        return same(raw if saved is None else saved)
    except (OSError,ValueError,TypeError,RuntimeError,AttributeError):
        return False


def _evidencecare_copy(target,source,expected):
    """Publish a complete inert file once, via a temporary sibling directory on the same volume."""
    parent=target.parent.parent
    for p in (parent.parent.parent,parent.parent,parent):
        _evidencecare_path(p.parent,'dir')
        p.mkdir(mode=0o700,exist_ok=True)
        _evidencecare_path(p,'dir')
    stamp=_evidencecare_stat(source)
    with tempfile.TemporaryDirectory(prefix='.pin-',dir=parent) as temp:
        slot=Path(temp)/'stage'
        slot.mkdir(mode=0o700)
        staged=slot/target.name
        _evidencecare_transfer(source,staged,stamp,expected[1],'证据')
        _board_check(_evidencecare_bytes(staged,{})==expected and _evidencecare_stat(source)==stamp,
                     '留存件独立回读或证据复核失败')
        _evidencecare_path(parent,'dir')
        _board_check(not os.path.lexists(target.parent),'留存位置已占用，请先核对')
        slot.rename(target.parent)
    _board_check(_evidencecare_bytes(target,{})==expected,'留存件落盘后回读不符')


def _evidencecare_pin(folder,item):
    """Persist the current bytes before recording a new attempt. Never alter the caller's record."""
    try:
        folder=_evidencecare_path(folder,'dir')
        rel,sha,size=_evidencecare_record(item)
        target=_evidencecare_slot(folder,_evidencecare_scope(folder),sha)
        expected=_evidencecare_bytes(folder/rel,{})
        _board_check(expected and expected[0]==sha and (size is None or expected[1]==size),
                     '尝试证据已变化，停止登记并核对原件')
        previous=_evidencecare_bytes(target,{})
        if previous is None:_evidencecare_copy(target,folder/rel,expected)
        else:_board_check(previous==expected,'历史留存件摘要异常，禁止覆盖')
        return target
    except (OSError,RuntimeError) as exc:
        raise ValueError('尝试保全失败，请核对本机目录权限和空间。'+_evidencecare_error(exc)) from exc


def _evidencecare_attempts(folder):
    return _evidencecare_archive(folder,preview=True)


def _evidencecare_archive(folder,candidates=(),*,preview=False,trace=()):
    """Backfill only proven bytes. Reconstruct the recorded snapshot input from the saved views."""
    folder=_evidencecare_path(folder,'dir')
    _board_check(len(candidates)<=64,'请指定不超过64件已获准的本机原件')
    paths=('plan.json','results.json','栏目任务.json','续查/任务进度.json','续查/待办队列.json','续查/异常记录.json')
    guards={folder/name:_evidencecare_stat(folder/name) for name in paths}
    _board_check(all(v[2]<=64*1024*1024 for v in guards.values()),'台账超过单件诊断范围')
    scope=_evidencecare_scope(folder)
    plan,data,channels,last,q,alerts=[read(folder/name) for name in paths]
    _board_check(all(isinstance(o,dict) and o.get('范围号')==scope for o in (plan,data,channels,last,q,alerts))
                 and all(o.get('格式')=='policy-1.2' and o.get('快照号')==last.get('快照号') for o in (last,q,alerts)),
                 '批次与三表范围或快照不符')
    frozen,_=check_baseline(folder,plan)
    history=last['尝试记录']
    jobs=q['可执行']+q['受限待核']
    omit={'尝试次数','断点','分栏断点','受阻子任务','可续子任务'}
    extras={'格式','快照号','下一动作','受限待核数','可执行数','栏目基线','尝试记录'}
    report={k:v for k,v in last.items() if k not in extras}
    report.update(提示=alerts['提示'],待核栏目=alerts['待核栏目'],
                  待办=sorted([{k:v for k,v in job.items() if k not in omit} for job in jobs],
                              key=lambda job:(job['优先级'],job['编号'])))
    _board_check(isinstance(history,dict) and frozen==last['栏目基线']
                 and last['快照号']==digest([report,frozen,history])
                 and last['可执行数']==len(q['可执行']) and last['受限待核数']==len(q['受限待核'])
                 and q['受限待核']==alerts['受限待核'],'断点内容不一致，保留历史')
    for job in jobs:
        visits=history.get(job['编号'],[])
        _board_check(job.get('尝试次数')==len(visits) and job.get('断点')==(visits[-1] if visits else None),
                     '待办与尝试历史不符')
    items=[]
    ids=set()
    for key,rows in history.items():
        _board_check(isinstance(rows,list),'尝试记录应为数组')
        for item in rows:
            rel,sha,size=_evidencecare_record(item)
            _board_check(key==item['编号'] and item['记录号'] not in ids,'尝试归属不符或记录重复')
            ids.add(item['记录号'])
            items.append((item,folder/rel,_evidencecare_slot(folder,scope,sha),sha,size))
    _board_check(not trace or preview and len(trace)<=64 and len(trace)==len(set(trace))
                 and set(trace)<=ids,'逐条复核仅限预览，请提供最多64个不同的完整尝试记录号')
    cache={}
    choices={}
    for candidate in candidates:
        source=_evidencecare_path(candidate)
        facts=_evidencecare_bytes(source,cache,guards)
        choices.setdefault(facts[0],(source,facts))
    to_copy={}
    deficits=[]
    current=retained=available=0
    replayable=set()
    traced=[]
    missing=[]
    for item,path,target,sha,size in items:
        def matches(pair):return bool(pair and pair[0]==sha and (size is None or pair[1]==size))
        raw=saved=None
        rid=item['记录号']
        try:
            raw=_evidencecare_bytes(path,cache,guards)
            saved=_evidencecare_bytes(target,cache,guards)
            if matches(raw):
                current+=1
                choices[sha]=(path,raw)
            if saved is not None:
                _board_check(matches(saved),'EVIDENCE_VAULT_CONFLICT')
                retained+=1
                replayable.add(rid)
                continue
            if matches(raw):replayable.add(rid)
            code='EVIDENCE_HASH' if raw else 'EVIDENCE_MISSING'
        except (ValueError,OSError,RuntimeError) as exc:
            code=_evidencecare_problem(exc)
        finally:
            if rid in trace:
                traced.append(dict(记录号=rid,登记摘要=sha,原路径摘要=raw[0] if raw else None,
                    原路径字节数=raw[1] if raw else None,留存摘要=saved[0] if saved else None,
                    留存字节数=saved[1] if saved else None,原路径相符=matches(raw),留存相符=matches(saved),
                    可回放=rid in replayable,写入来源='不凭现有字节推断'))
        missing.append((item,target,sha,size,code))
    # An independent original path in this same journal may already contain
    # identical bytes. Resolve once per digest, without merging attempt IDs.
    for item,target,sha,size,code in missing:
        if code in ('EVIDENCE_HASH','EVIDENCE_MISSING') and sha in choices:
            source,facts=choices[sha]
            if size is None or size==facts[1]:
                available+=1
                to_copy.setdefault(target,(source,facts))
                continue
            code='EVIDENCE_SIZE'
        ident=item['编号']
        if not re.fullmatch(r'[一-鿿]{2,8}:[a-zA-Z]{1,5}[0-9]{1,7}',ident):ident='ID-'+digest(ident)
        deficits.append(dict(编号=ident,记录号=item['记录号'],摘要值=sha,代码=code))
    _evidencecare_unchanged(guards)
    written=0
    if not preview:
        for target,(source,facts) in to_copy.items():
            _evidencecare_copy(target,source,facts)
            guards.pop(target,None)
            _board_check(_evidencecare_bytes(target,cache,guards)==facts,'留存件写入后变化')
            written+=1
    _evidencecare_unchanged(guards)
    actual=len(replayable) if preview else len(items)-len(deficits)
    return dict(已可回放数=actual,当前不可回放数=len(items)-actual,逐条复核=traced,格式='attempt-vault-1',范围号=scope,快照号=last['快照号'],仅预览=preview,尝试数=len(items),
                原路径匹配数=current,可新增件数=len(to_copy),新增保全数=written,已保全数=retained+(0 if preview else available),
                缺口数=len(deficits),缺口=deficits,全部匹配=not deficits,允许上传=False,允许自动结案=False,
                原件已更改=False,三表已更改=False,说明='保全副本只用于重放历史尝试，不能补作当期原件、效力依据或上传凭据。')
