"""Offline only. Simulate different profiles, incomplete listings and ambiguous writes."""
from datetime import datetime, timezone
from unittest.mock import patch
import os
import hashlib
from datetime import timedelta
import test_board as tools
b=tools.batch
import unittest
import test_team_cli as cli


class Collaboration(unittest.TestCase):
    def setUp(self):
        self.fixture=cli.TeamCliTests(methodName='test_actual_staging_and_conflicts')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.folder=self.fixture.folder
        self.home=self.fixture.work/'home'
        self.home.mkdir()
        self.doc=self.fixture.staged()
        self.master=self.call('init')['节点']
        self.now=datetime.now(timezone.utc).replace(microsecond=0)
        self.extra=[]
        self.obj=self.doc['待核上传'][0]
        self.key=self.obj['摘要值']
        self.file={k:self.obj[k] for k in ('远端路径','大小','摘要值')}
        self.file.update(已核=True,文件标识='fake-one')
        self.candidate={'发文地区':'示例省/示例市','标题':'示例办法','制发机关':'示例机关','原文链接':self.obj['原文链接']}
        self.record={**self.file,**self.candidate,'文件标识':'fake-one','摘要值':self.key,'ETag':'"a"'}
        self.data={k:self.doc[k] for k in ('目标','空间标识','根目录标识')}
        self.data.update(读取时间=self.now.isoformat(),目录完整=True,表标识='T-1',索引=[],远端文件=[])
        setup=dict(节点=self.master,表标识='T-1',**{k:self.data[k] for k in ('目标','空间标识','根目录标识')})
        self.events=[b._board_event(类型='配置',动作='初始化',操作端='甲',时间=self.now.isoformat(),数据=setup)]
        self.claim('甲','示例省/示例市','one')
    def claim(self,name,region,tid):
        base=dict(任务号=tid,轮次='1',地区=region,优先级='P0',类型='任务',执行端=name,任务内容='测试',时间=self.now.isoformat())
        event=b._board_event(**base,动作='发布',状态='待领取',操作端='甲')
        self.events.extend([event,b._board_event(**base,动作='领取',状态='执行中',操作端=name,上一记录=event['记录号'],
                          期限=(self.now+timedelta(hours=2)).isoformat())])

    def call(self,action='plan',*args,home=None,error=False):
        where=str(home or self.home)
        work=self.fixture.work
        options=['--workspace',work,'--action',action]
        if action!='init':
            sheet=self.folder/'live.csv'
            sheet.unlink(missing_ok=True)
            raw=self.data.copy()
            records=raw.pop('索引')
            events=list(self.events)
            current=events[2] if home is None else events[-1]
            for record in records:
                events.append(b._board_event(类型='原件',动作='登记',任务号='one',操作端='甲',轮次='1',时间=self.now.isoformat(),
                              地区='示例省/示例市',结果=b.policy_key(record),
                              数据=dict(文件=record,领取记录=current['记录号'])))
            b.board_write(sheet,events)
            raw['总表摘要']=hashlib.sha256(sheet.read_bytes()).hexdigest()
            cli.save(self.folder/'snap.json',raw)
            options+=['--sheet','live.csv','--table-id','T-1','--task',current['任务号'],'--head',current['记录号']]
            cli.save(self.folder/'found.json',{'范围号':self.fixture.scope,'候选':[self.candidate]*2})
            options+=['--snapshot','snap.json','--candidates','found.json']
        with patch.dict(os.environ,HOME=where,USERPROFILE=where):
            return self.fixture.invoke('collab',self.folder,*options,*args,error=error)

    def test_member_routes_requests(self):
        peer=self.home.parent/'other'
        peer.mkdir()
        node=self.call('init',home=peer)['节点']
        self.assertNotEqual(self.master,node)
        self.events.append(b._board_event(类型='成员',动作='登记',操作端='乙',数据=dict(节点=node)))
        self.claim('乙','示例省','two')
        member=self.call(home=peer)
        self.assertEqual(len(member['申请']),1)
        self.assertFalse(member['本机归档地区']=='示例省/示例市')
        self.assertEqual(member['判断'][0]['处置'],'转对应地区')
        run=['--run',member['运行号']]
        self.call('take',*run,'--key',member['申请'][0]['政策键'],home=peer,error=True)
        self.call('upload',*run,'--key',self.key,home=peer,error=True)
        area=next(t for t in member['栏目分工'] if t['本机负责'])
        params=run+['--key',area['栏目区键'],'--kind','栏目']
        self.call('take',*params,error=True)
        self.assertEqual(self.call('take',*params,home=peer)['状态'],'获准')
        self.assertEqual(self.call('release',*params,home=peer)['状态'],'已释放')
        self.assertEqual(self.call()['判断'][0]['处置'],'补抓缺失')

    def test_fetch_and_local_reuse(self):
        detail=self.call()
        p=['--run',detail['运行号'],'--key',detail['判断'][0]['政策键']]
        self.assertEqual(self.call('take',*p)['状态'],'获准')
        self.assertEqual(self.call('take',*p)['状态'],'占用')
        self.assertEqual(self.call('confirm',*p)['状态'],'获准')
        self.assertEqual(self.call('done',*p,'--file','evidence/main.html')['状态'],'已释放')
        self.assertEqual(self.call()['判断'][0]['处置'],'本机已取待归档')
        self.call('take',*p,error=True)
        self.data.update(远端文件=[self.file],索引=[self.record])
        self.assertEqual(self.call()['判断'][0]['处置'],'待核变更')
        self.candidate.update(本轮实测=True,HTTP状态=200,ETag='"a"')
        self.assertEqual(self.call()['判断'][0]['处置'],'复用')
        self.call('take',*p,error=True)
        self.candidate.update(ETag='"b"')
        self.assertEqual(self.call()['判断'][0]['处置'],'补抓更新')
        self.assertEqual(self.call('take',*p)['状态'],'获准')

    def test_confirmation_rechecks_latest(self):
        d=self.call()
        args=['--run',d['运行号'],'--key',d['判断'][0]['政策键']]
        self.call('take',*args)
        self.data.update(远端文件=[self.file],索引=[self.record])
        self.call('confirm',*args,error=True)
        self.assertEqual(self.call('upload','--run',d['运行号'],'--key',self.key)['状态'],'复用')
        self.data.update(索引=[])
        self.call(error=True)
        self.call('take',*args,error=True)

    def test_ambiguous_upload(self):
        d=self.call()
        args=['--run',d['运行号'],'--key',self.key]
        auth=self.call('upload',*args)
        self.assertTrue(auth['允许上传'])
        self.assertNotIn('令牌',auth)
        self.assertEqual(self.call('upload',*args)['状态'],'待核')
        self.call('settle',*args,error=True)
        self.call('reopen',*args,error=True)
        self.data.update(远端文件=[self.file])
        self.assertEqual(self.call('settle',*args)['状态'],'已核')
        self.data.update(索引=[self.record])
        self.assertFalse(self.call('upload',*args)['允许上传'])
        self.data.update(远端文件=[],索引=[])
        self.call(error=True)

    def test_verified_missing_without_prior_receipt(self):
        d=self.call()
        args=['--run',d['运行号'],'--key',self.key]
        self.assertTrue(self.call('upload',*args)['允许上传'])
        self.assertFalse(self.call('upload',*args)['允许上传'])
        self.assertEqual(self.call('reopen',*args,'--no-inflight')['状态'],'已释放')

    def test_ambiguity_epoch_and_staleness(self):
        s=self.data.copy()
        for bad in [dict(目录完整=False),dict(表标识='wrong'),dict(空间标识='other'),
                    dict(分工表数=2),dict(读取时间='2021-01-01T00:00:00+08:00'),
                    dict(远端文件=[self.file,self.file])]:
            self.data={**s,**bad}
            self.call(error=True)
        self.data=s
        self.call()
        self.events.pop()
        self.events.pop()
        self.events.append(b._board_event(类型='成员',操作端='乙',数据=dict(节点='c'*32)))
        self.claim('乙','示例省/示例市','new')
        self.call(error=True)
