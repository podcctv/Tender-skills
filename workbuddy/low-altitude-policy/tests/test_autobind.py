"""Synthetic WorkBuddy observations only. No client, network or real profile."""
import hashlib
import importlib.util
import json
import os
import tempfile
import unittest
from argparse import Namespace
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

SCRIPT=Path(__file__).resolve().parents[1]/'src/low-altitude-policy/scripts/batch.py'
SPEC=importlib.util.spec_from_file_location('batch_autobind', SCRIPT)
batch=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(batch)


class AutoBindTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        home=self.root/'profile'
        home.mkdir()
        env=patch.dict(os.environ,{'HOME':str(home),'USERPROFILE':str(home)})
        env.start()
        self.addCleanup(env.stop)
        self.assertEqual(Path.home(),home)
        self.local,self.node=batch._collab_home()
        self.work=self.root/'sample work'
        self.work.mkdir()
        self.target=self.work/'政策归档目标.json'
        self.a=Namespace(action='bind',workspace=self.work,sheet=self.root/'board.csv',
                         facts=self.root/'facts.json',schedule=self.root/'schedule.json',
                         space_id='space-demo',table_id='table-demo',tab_id='tab-demo',folder_id='folder-demo')
        self.now=batch._board_time()
        self.data=dict(读取时间=self.now.isoformat(),空间标识=self.a.space_id,根目录标识=self.a.folder_id,
                       表标识=self.a.table_id,子表标识=self.a.tab_id,目标='资料库/团队资料/样例团队/示例归档',
                       收件目录='资料库/团队资料/样例团队/示例归档/协作收件',收件目录标识='inbox-demo',收件目录唯一=True,
                       工作空间=str(self.work),用户UID='fictional-user-404',类型='在线CSV',
                       完整=True,可读=True,可归档=True,可投递=True,可追加=False)
        self.init('b'*32)

    def init(self,boss):
        cfg={k:self.data[k] for k in ('目标','表标识','空间标识','根目录标识')}
        self.initial=batch._board_event(类型='配置',动作='初始化',状态='生效',操作端='示例负责人',
                                        时间=self.now.isoformat(),数据={**cfg,'节点':boss})
        self.a.initial_id=self.initial['记录号']
        self.export([self.initial])

    def export(self,rows):
        self.a.sheet.unlink(missing_ok=True)
        batch.board_write(self.a.sheet,rows)
        self.data['总表摘要']=hashlib.sha256(self.a.sheet.read_bytes()).hexdigest()
        self.facts()

    def facts(self,**changes):
        self.a.facts.write_text(json.dumps({**self.data,**changes}),encoding='utf-8')

    def test_new_member_repeat_and_registration(self):
        with self.assertRaises(ValueError):
            batch.auto_verified(self.a)
        result=batch.auto_binding(self.a)
        self.assertEqual(result,batch.auto_binding(self.a))
        name='成员'+batch._fp([self.a.table_id,batch._fp(self.data['用户UID'])])[:16]
        self.assertEqual((result['成员名'],result['角色'],result['已登记']),(name,'成员',False))
        self.assertEqual(batch.read(self.target),{k:self.data[k] for k in ('目标','工作空间','根目录标识','空间标识')})
        for path in self.local.glob('*.json'):
            self.assertNotIn(self.data['用户UID'],path.read_text(encoding='utf-8'))
        joined=batch._board_event(类型='成员',动作='登记',状态='待分配',操作端=name,
                                  时间=self.now.isoformat(),数据={'节点':self.node,'用户摘要':result['用户摘要']})
        self.export([self.initial,joined])
        args=Namespace(workspace=self.work,sheet=self.a.sheet,facts=self.a.facts)
        self.assertTrue(batch.auto_verified(args)['已登记'])
        self.export([self.initial])
        with self.assertRaises(ValueError):
            batch.auto_verified(args)

    def test_legacy_or_foreign_registration(self):
        for info in ({'节点':self.node},{'节点':'e'*32,'用户摘要':batch._fp(self.data['用户UID'])}):
            entry=batch._board_event(类型='成员',操作端='示例旧名',动作='登记',状态='待分配',
                                     时间=self.now.isoformat(),数据=info)
            self.export([self.initial,entry])
            with self.assertRaises(ValueError):
                batch.auto_binding(self.a)
        self.assertFalse(self.target.exists())

    def test_manager_can_only_use_original_device_and_append_permission(self):
        self.init(self.node)
        with self.assertRaises(ValueError):
            batch.auto_binding(self.a)
        self.facts(可追加=True)
        result=batch.auto_binding(self.a)
        self.assertEqual((result['角色'],result['成员名']),('负责人','示例负责人'))
        (self.local/'node.json').write_text(json.dumps({'节点':'c'*32}),encoding='utf-8')
        with self.assertRaises(ValueError):
            batch.auto_verified(self.a)

    def test_solo_manager_one_schedule_and_one_way_upgrade(self):
        self.init(self.node)
        multi=dict(self.data,可追加=True,收件目录唯一=True)
        for key in ('收件目录','收件目录标识','可投递'):
            self.data.pop(key)
        self.data.update(可追加=True)
        for key in ('可追加','可读','可归档'):
            with self.subTest(key=key),self.assertRaises(ValueError):
                self.facts(**{key:False})
                batch.auto_binding(self.a)
        self.facts()
        solo=batch.auto_binding(self.a)
        self.assertEqual((solo['成员名'],solo['角色'],solo['职责']),('示例负责人','负责人',['管理','采集']))
        self.assertEqual(solo['收件目录标识'],'')
        self.assertFalse(solo['多人协作'])
        self.facts(可投递=False)
        self.assertEqual(solo,batch.auto_binding(self.a))
        self.a.action='plan'
        plan=batch.auto_binding(self.a)
        self.assertIn('先管理再采集',plan['提示词'])
        self.a.action='bind'
        self.facts(**dict(multi,收件目录唯一=False))
        with self.assertRaises(ValueError):
            batch.auto_binding(self.a)
        self.facts(**multi)
        with self.assertRaises(ValueError):
            batch.auto_verified(self.a)
        ready=batch.auto_binding(self.a)
        self.assertTrue(ready['多人协作'])
        self.assertEqual(ready['收件目录标识'],multi['收件目录标识'])
        self.a.action='plan'
        self.assertEqual(batch.auto_binding(self.a),plan)
        self.a.action='bind'
        for changes in ({},dict(multi,收件目录标识='replacement'),dict(multi,用户UID='wrong-owner')):
            self.facts(**changes)
            with self.assertRaises(ValueError):
                batch.auto_binding(self.a)
            with self.assertRaises(ValueError):
                batch.auto_verified(self.a)
        self.facts(**multi)
        self.assertEqual(batch.auto_binding(self.a),ready)

    def test_collector_only_and_account_pinned_across_workspaces(self):
        self.facts(收件目录='',收件目录标识='',可投递=False)
        with self.assertRaises(ValueError):
            batch.auto_binding(self.a)
        self.facts(可追加=True)
        self.assertEqual(batch.auto_binding(self.a)['职责'],['采集'])
        self.a.action='plan'
        self.assertIn('仅采集',batch.auto_binding(self.a)['提示词'])
        self.a.action='bind'
        self.a.workspace=self.root/'second'
        self.a.workspace.mkdir()
        self.a.table_id='second-board'
        self.data.update(表标识=self.a.table_id,工作空间=str(self.a.workspace))
        self.init('c'*32)
        self.facts(用户UID='another-account')
        with self.assertRaises(ValueError):
            batch.auto_binding(self.a)
        self.assertFalse((self.a.workspace/'政策归档目标.json').exists())
        self.facts()
        self.assertEqual(batch.auto_binding(self.a)['角色'],'成员')

    def test_invalid_first_read(self):
        first=self.a.initial_id
        for id_value in ('', 'E'+'0'*32):
            self.a.initial_id=id_value
            with self.assertRaises(ValueError):
                batch.auto_binding(self.a)
        self.a.initial_id=first
        invalid=dict(用户UID='',节点='0'*32,完整=False,可投递=False,可读=1,可归档=False,
                     读取时间=(self.now-timedelta(minutes=4)).isoformat(),目标='other',类型='CSV',
                     表标识='wrong',子表标识='other',根目录标识='other',空间标识='other',
                     工作空间=str(self.root),总表摘要='0'*64,收件目录标识='',收件目录='其他')
        for key,value in invalid.items():
            with self.subTest(field=key),self.assertRaises(ValueError):
                self.facts(**{key:value})
                batch.auto_binding(self.a)
        self.assertFalse(self.target.exists())
        self.export([self.initial,batch._board_event(**{**self.initial,'状态':'重复','记录号':''})])
        with self.assertRaises(ValueError):
            batch.auto_binding(self.a)

    def test_no_overwrite_or_account_switch(self):
        self.target.write_text('{}',encoding='utf-8')
        with self.assertRaises(ValueError):
            batch.auto_binding(self.a)
        self.assertEqual(self.target.read_text(encoding='utf-8'),'{}')
        self.target.unlink()
        batch.auto_binding(self.a)
        for change in (dict(用户UID='different-user'),dict(收件目录标识='new-inbox')):
            self.facts(**change)
            with self.assertRaises(ValueError):
                batch.auto_binding(self.a)
        self.a.workspace=self.root
        self.facts(工作空间=str(self.root))
        with self.assertRaises(ValueError):
            batch.auto_binding(self.a)

    def test_schedule_verification(self):
        batch.auto_binding(self.a)
        self.a.action='plan'
        plan=batch.auto_binding(self.a)
        self.assertEqual(plan,batch.auto_binding(self.a))
        self.assertIn('batch.py auto tick',plan['提示词'])
        self.assertFalse(self.a.schedule.exists())
        self.a.action='scheduled'
        job={**plan,'任务标识':'demo-schedule'}
        del job['状态']
        def verify(jobs,**changes):
            readback={'清单完整':True,'任务':jobs,'读取时间':self.now.isoformat(),**changes}
            self.a.schedule.write_text(json.dumps(readback),encoding='utf-8')
            return batch.auto_binding(self.a)
        self.assertEqual(verify([job])['周期分钟'],30)
        for jobs in ([],[job,job],[job,dict(job,名称='重复',任务标识='other')]):
            with self.assertRaises(ValueError):
                verify(jobs)
        for key,value in dict(名称='other',启用=False,周期分钟=60,工作空间='other',提示词='other',类型='云端').items():
            with self.subTest(field=key),self.assertRaises(ValueError):
                verify([{**job,key:value}])
        with self.assertRaises(ValueError):
            verify([job],清单完整=False)
        self.facts(用户UID='switched-user')
        with self.assertRaises(ValueError):
            verify([job])


if __name__=='__main__':
    unittest.main()
