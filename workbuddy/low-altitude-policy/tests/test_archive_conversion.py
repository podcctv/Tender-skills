"""Offline WorkBuddy conversion drills with invented files, identities and transfers."""
import hashlib
import io
import unittest
import zipfile
from datetime import datetime,timedelta,timezone
from pathlib import Path
import test_automation as auto
import test_collab as fixtures
import test_team_cli as cli


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ArchiveConversion(unittest.TestCase):
    def setUp(self):
        self.c=c=fixtures.Collaboration()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.f=c.fixture
        self.logs=c.folder/'logs'
        self.logs.mkdir()

    def stage(self):
        self.f.team('--html-zip')
        return cli.load(self.f.manifest)['待核上传']

    def remote(self,packed,raw=None):
        data=raw if raw is not None else (self.c.folder/packed['暂存路径']).read_bytes()
        (self.logs/'download.zip').write_bytes(data)
        return dict(远端路径=packed['远端路径'],大小=len(data),摘要值=sha(data),已核=True,
                    文件标识='archive-1',回读路径='logs/download.zip')

    def legacy(self):
        c=self.c
        run=c.call()['运行号']
        args=['--run',run,'--key',c.key]
        self.assertTrue(c.call('upload',*args)['允许上传'])
        exported=b'transformed web node export'
        (self.logs/'export.bin').write_bytes(exported)
        real=b'{"node":"web-123"}'
        (self.logs/'transfer.json').write_bytes(real)
        web=dict(文件标识='web-123',节点类型='网页',远端路径=c.file['远端路径'],
                 摘要值=sha(exported),大小=len(exported),已核=True,回读路径='logs/export.bin')
        c.data.update(远端文件=[web])
        self.info=dict(**web,表标识='T-1',任务号='one',原运行号=run,原路径=c.file['远端路径'],
                       原摘要=c.key,原大小=c.file['大小'],读取时间=c.now.isoformat(),上传者已核=True,
                       原传输已结束=True,自动转换已核=True,原上传回执='logs/transfer.json',原上传回执摘要=sha(real))
        cli.save(self.logs/'verify.json',self.info)
        self.isolate=[*args,'--conversion','logs/verify.json','--no-inflight']
        return web,args

    def test_deterministic_zip_and_fresh_readback(self):
        packed=self.stage()[0]
        path=self.c.folder/packed['暂存路径']
        data=path.read_bytes()
        self.assertEqual(sha(data),packed['上传键'])
        self.assertNotEqual(packed['上传键'],packed['摘要值'])
        with zipfile.ZipFile(path) as z:
            self.assertEqual(z.namelist(),['source.html'])
            self.assertEqual(z.read('source.html'),(self.c.folder/'evidence/main.html').read_bytes())
        path.unlink()
        self.assertEqual(self.stage()[0],packed)
        self.assertEqual(path.read_bytes(),data)
        manifest=cli.load(self.f.manifest)
        report=self.f.mock_readback(manifest)
        r=report['回执'][0]
        r.update(摘要值=self.c.key,回读路径=packed['暂存路径'])
        cli.save(self.f.receipt,report)
        self.f.team('--html-zip','--receipts',self.f.receipt.name,error=True)
        r['回读路径']=self.remote(packed)['回读路径']
        cli.save(self.f.receipt,report)
        self.assertEqual(self.f.team('--receipts',self.f.receipt.name)['已核回执数'],2)
        self.assertEqual(self.f.results.read_bytes(),self.f.original)

    def test_changed_container_and_extra_members_cannot_be_settled(self):
        c=self.c
        packed=self.stage()[0]
        call=['--run',c.call()['运行号'],'--key',packed['上传键']]
        self.assertTrue(c.call('upload',*call)['允许上传'])
        tampered=io.BytesIO()
        with zipfile.ZipFile(tampered,'w') as z:
            z.writestr('source.html',b'one')
            z.writestr('../other',b'two')
        for bad in (tampered.getvalue(),b'not a zip',fixtures.b._html_bytes(b'changed','.html')):
            c.data.update(远端文件=[self.remote(packed,bad)])
            c.call('settle',*call,error=True)
        c.data.update(远端文件=[self.remote(packed)])
        self.assertEqual(c.call('settle',*call)['状态'],'已核')

    def test_conversion_needs_prior_ticket_and_independent_evidence(self):
        c=self.c
        web,args=self.legacy()
        packed=self.stage()[0]
        c.call('isolate',*self.isolate[:-1],error=True)
        c.call('isolate',*self.isolate[2:],error=True)
        for patch in [dict(上传者已核=False),dict(自动转换已核=False),dict(原传输已结束=False),
                      dict(文件标识='other'),dict(原摘要='b'*64),dict(原上传回执摘要='c'*64),
                      dict(读取时间='2020-01-01T00:00:00Z')]:
            cli.save(self.logs/'verify.json',{**self.info,**patch})
            c.call('isolate',*self.isolate,error=True)
        self.assertEqual(c.call()['未入索引'],[web['文件标识']])
        c.data.update(远端文件=[])
        c.call('upload','--run',args[1],'--key',packed['上传键'],error=True)

    def test_isolation_accepts_fresh_head_after_renewal_not_stale_head(self):
        c=self.c
        self.legacy()
        when=c.now+timedelta(seconds=1)
        old=c.events[-1]
        c.events.append(fixtures.b._board_event(**dict(old,动作='续期',记录号='',上一记录=old['记录号'],
                                时间=when.isoformat(),期限=(when+timedelta(hours=2)).isoformat())))
        c.call('isolate',*self.isolate,error=True)
        self.assertFalse(c.call('isolate',*self.isolate,home=c.home)['已登记原件'])

    def test_isolation_rejects_reassigned_round_on_same_machine(self):
        c=self.c
        self.legacy()
        old=c.events[-1]
        reset=fixtures.b._board_event(**dict(old,动作='改派',轮次='2',记录号='',上一记录=old['记录号'],
                                             状态='待领取',评语='模拟改派',期限=''))
        c.events.extend([reset,fixtures.b._board_event(**dict(old,轮次='2',记录号='',上一记录=reset['记录号']))])
        c.call('isolate',*self.isolate,home=c.home,error=True)

    def test_isolation_keeps_unknowns_blocked_and_allows_independent_pdf(self):
        c=self.c
        web,args=self.legacy()
        data=cli.load(self.f.results)
        raw=b'%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF'
        (c.folder/'evidence/second.pdf').write_bytes(raw)
        pdf={**data['文件版本'][0],'版本号':'V2','文件号':'F2','标题':'其他示例文件','应取附件数':0,
             '原文链接':'https://example.gov.cn/other.pdf','原件路径':'evidence/second.pdf','摘要值':sha(raw)}
        data['文件版本'].append(pdf)
        cli.save(self.f.results,data)
        staged=self.stage()
        pdf_item=next(x for x in staged if x['版本号']=='V2')
        c.candidate={k:pdf[k] for k in ('制发机关','发文地区','标题','原文链接')}
        pdf_args=['--key',pdf_item['上传键'],'--run',c.call()['运行号']]
        c.call('upload',*pdf_args,error=True)
        self.assertFalse(c.call('isolate',*self.isolate)['允许上传'])
        c.call('upload',*args,error=True)
        extra={**web,'文件标识':'unrelated','远端路径':web['远端路径']+'.other'}
        c.data.update(远端文件=[web,extra])
        self.assertEqual(c.call()['未入索引'],['unrelated'])
        c.call('upload',*pdf_args,error=True)
        c.data.update(远端文件=[web])
        view=c.call()
        self.assertEqual(view['未入索引'],[])
        area=next(g['栏目区键'] for g in view['栏目分工'] if g['本机负责'])
        self.assertEqual(c.call('take','--run',view['运行号'],'--key',area,'--kind','栏目')['状态'],'获准')
        self.assertTrue(c.call('upload',*pdf_args)['允许上传'])
        c.data.update(远端文件=[web,dict(已核=True,文件标识='pdf-2',远端路径=pdf_item['远端路径'],
                                           摘要值=sha(raw),大小=len(raw))])
        self.assertEqual(c.call('settle',*pdf_args)['回执']['文件标识'],'pdf-2')

    def test_converted_html_roundtrip_and_index_recognized_without_local_pin(self):
        c=self.c
        web,old=self.legacy()
        self.assertFalse(c.call('isolate',*self.isolate)['已登记原件'])
        packed=self.stage()[0]
        args=['--run',c.call()['运行号'],'--key',packed['上传键']]
        self.assertTrue(c.call('upload',*args)['允许上传'])
        self.assertFalse(c.call('upload',*args)['允许上传'])
        c.data.update(远端文件=[web,self.remote(packed)])
        c.call('settle',*old,error=True)
        rec=c.call('settle',*args)
        doc={**rec['回执'],**rec['索引草稿']}
        self.assertEqual(doc['摘要值'],c.key)
        self.assertEqual(doc['封装摘要'],packed['上传键'])
        self.assertNotIn('回读路径',doc)
        self.assertEqual(doc['网页派生']['文件标识'],web['文件标识'])
        for changes in (dict(文件标识=doc['文件标识']),dict(远端路径=web['远端路径']+'.near'),
                        dict(摘要值=doc['摘要值']),dict(凭据摘要=web['摘要值']),dict(忽略未知=True)):
            with self.assertRaises(ValueError):
                fixtures.b._check_archive_doc({**doc,'网页派生':{**doc['网页派生'],**changes}})
        for changes in (dict(封装摘要=doc['摘要值']),dict(封装大小=doc['大小']),
                        dict(远端路径=c.file['远端路径']),dict(源摘要='d'*64)):
            with self.assertRaises(ValueError):
                fixtures.b._check_archive_doc({**doc,**changes})
        c.data.update(索引=[doc])
        next(c.home.rglob('web-*.json')).unlink()
        c.candidate.update(本轮实测=True,源摘要=c.key,HTTP状态=200)
        view=c.call()
        self.assertEqual((view['未入索引'],view['上传恢复']),([],[]))
        self.assertEqual(view['判断'][0]['处置'],'复用')
        c.data['远端文件'][0]={**web,'文件标识':'replaced'}
        self.assertEqual(c.call()['未入索引'],['replaced'])


class BoundArchive(unittest.TestCase):
    def test_bound_client_indexes_independent_pdf_but_cannot_submit_with_pending_html(self):
        b=auto.batch
        c=auto.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        c.now=datetime.now(timezone.utc).replace(microsecond=0)
        work=c.claim()
        folder=Path(work['建议批次目录'])
        task=work['任务']
        common=['--task',c.task,'--head',task['记录号']]
        local=[*common,'--run',work['运行号']]
        scope=c.cli('plan','--region',task['地区'],'--group','Q-B02','--topic','演示',
                    '--start','2024-01-01','--as-of','2025-01-01','--out',folder)['范围号']
        logs=folder/'logs'
        logs.mkdir()
        (folder/'evidence').mkdir()
        results=b.read(folder/'results.json')
        candidates=[]
        for vid,ext,raw in [('V1','html',b'<p>sample policy</p>'),('V4','pdf',b'%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF')]:
            src='evidence/'+vid+'.'+ext
            (folder/src).write_bytes(raw)
            fields=dict(标题='示例'+vid,发文地区=task['地区'],制发机关='演示机关',
                        原文链接='https://example.gov.cn/'+vid+'.'+ext)
            candidates.append(fields)
            results['文件版本'].append(dict(**fields,版本号=vid,文件号=vid,发文层级='市级',正文='完整',
                                         公开归档=True,原件定位='首段',原件路径=src,摘要值=sha(raw)))
        cli.save(folder/'results.json',results)
        cli.save(folder/'found.json',dict(范围号=scope,候选=candidates))
        c.auto('checkpoint',*local,'--folder',folder)
        self.assertTrue(c.cli('team',folder,'--workspace',c.work)['HTML封装'])
        html,pdf=b.read(folder/'续查'/'团队归档.json')['待核上传']
        # Simulate a pre-upgrade raw HTML transfer using a genuine private sending lease.
        root,_=b._collab_home()
        team=b._fp([c.binding[k] for k in ('空间标识','根目录标识')])
        key=html['摘要值']
        run='d'*32
        slot=[Path.home(),team,'上传',key,run]
        ticket=b.local_slot(*slot,'claim')['令牌']
        b.write(root/('ticket-'+b._fp(slot[1:])+'.json'),dict(格式='policy-1.2',范围号=scope,任务号=c.task,凭证=ticket))
        b.local_slot(*slot,'sending',ticket)
        base=dict(格式='policy-1.2',范围号=scope,任务号=c.task,节点=c.binding['节点'],目标=c.binding['目标'])
        b.save_state(*b._upload_note(folder,base,team,key,run))
        raw=b'exported text'
        (logs/'export.txt').write_bytes(raw)
        receipt=b'{"id":"web-001"}'
        (logs/'receipt.json').write_bytes(receipt)
        web=dict(文件标识='web-001',节点类型='网页',远端路径=c.binding['目标']+'/'+html['旧相对目录']+'/'+html['文件名'][:-4],
                 摘要值=sha(raw),大小=len(raw),已核=True,回读路径='logs/export.txt')
        listing=[web]
        def call(action,*options,reject=False):
            (folder/'sheet.csv').write_bytes(c.sheet.read_bytes())
            meta={k:c.binding[k] for k in ('目标','空间标识','根目录标识','表标识')}
            cli.save(folder/'snap.json',dict(**meta,读取时间=c.now.isoformat(),目录完整=True,远端文件=listing,
                                           总表摘要=sha(c.sheet.read_bytes())))
            return c.cli('collab',folder,'--workspace',c.work,*common,'--table-id',c.table,
                         '--sheet','sheet.csv','--snapshot','snap.json','--candidates','found.json',
                         '--auto-run',work['运行号'],'--action',action,*options,reject=reject)
        cli.save(logs/'web.json',dict(**web,表标识=c.table,任务号=c.task,原运行号=run,原路径=web['远端路径'],
                                     原摘要=key,原大小=html['大小'],读取时间=c.now.isoformat(),上传者已核=True,
                                     原传输已结束=True,自动转换已核=True,原上传回执='logs/receipt.json',原上传回执摘要=sha(receipt)))
        submit=['queue',*local,'--event','submit','--result','模拟结果','--evidence','核验记录']
        self.assertEqual(call('plan')['未入索引'],['web-001'])
        c.auto(*submit,reject=True)
        call('isolate','--key',key,'--run',run,'--conversion','logs/web.json','--no-inflight')
        for item in (pdf,html):
            view=call('plan')
            self.assertEqual(view['未入索引'],[])
            c.auto(*submit,reject=True)
            args=['--key',item['上传键'],'--run',view['运行号']]
            self.assertTrue(call('upload',*args)['允许上传'])
            contents=(folder/item['暂存路径']).read_bytes()
            obj=dict(文件标识='remote-'+item['版本号'],远端路径=item['远端路径'],大小=len(contents),
                     摘要值=sha(contents),已核=True)
            if item==html:
                (logs/'fresh.zip').write_bytes(contents)
                obj['回读路径']='logs/fresh.zip'
            listing.append(obj)
            reply=call('settle',*args)
            self.assertEqual(call('plan')['未入索引'],[obj['文件标识']])
            c.auto(*submit,reject=True)
            data=logs/'index.json'
            cli.save(data,{**reply['回执'],**reply['索引草稿']})
            queued=c.auto('queue',*local,'--event','index','--data',data)
            c.append('--packet',c.packet(queued,'登记'))
            c.auto('resume','--run',work['运行号'])
        self.assertEqual(call('plan')['上传恢复'],[])
        c.packet(c.auto(*submit),'提交')
