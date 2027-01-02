"""Real CLI observations with synthetic local profiles. No live tables or network."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import test_automation
import test_checkup
import test_cycle
import test_shelf
import test_update

b=test_automation.batch


class Briefing(unittest.TestCase):
    def invoke(self,raw,*args,reject=False):
        out,err=io.StringIO(),io.StringIO()
        stdin=io.TextIOWrapper(io.BytesIO(raw),encoding='utf8')
        with stdin,patch.object(sys,'stdin',stdin),patch.object(sys,'argv',['batch.py','briefing',*map(str,args)]), \
                redirect_stdout(out),redirect_stderr(err),patch.object(b,'_capture_error',side_effect=AssertionError), \
                patch.object(b,'_collab_home',side_effect=AssertionError):
            if reject:
                with self.assertRaises(SystemExit) as stopped:b.main()
                self.assertEqual(stopped.exception.code,2)
                self.assertNotIn('private-canary',err.getvalue())
                self.assertEqual(out.getvalue(),'')
                return
            self.assertEqual(b.main(),0)
        text=out.getvalue().removesuffix('\n')
        self.assertNotIn('private-canary',text)
        result=json.loads(text)
        if '字符' in result:
            counts=result['字符']
            self.assertEqual(counts['输出'],len(text))
            self.assertEqual(counts['减少'],counts['输入']-len(text))
            self.assertIn('不代替原凭证',result['边界'])
            self.assertIn('上传或写表许可',result['边界'])
        return result

    def project(self,d,kind=None,shorter=False):
        raw=json.dumps(d,ensure_ascii=False,indent=2)
        result=self.invoke((raw+'\n').encode())
        self.assertEqual(result['字符']['输入'],len(raw))
        if kind:self.assertEqual(result['来源推断'],kind)
        if shorter:self.assertGreater(result['字符']['减少'],0)
        return result

    def example(self,case):
        obj=case()
        self.addCleanup(obj.doCleanups)
        obj.setUp()
        return obj

    def test_actual_cycle_and_auto(self):
        f=self.example(test_cycle.Cycle)
        view=f.start()
        auto=self.project(view,'auto tick/resume',True)
        self.assertIs(auto['原标志']['允许开工'],True)
        self.assertIs(auto['原标志']['允许提交'],False)
        self.assertEqual(auto['当前指令'],'连续采集')
        self.assertIn('异常包待核',auto['须核'])
        report=self.project(f.cmd('report'),'cycle report',True)
        self.assertEqual(report['下轮预览动作'],'归档')
        self.assertNotIn('原调度动作',report)
        nxt=self.project(f.cmd('next','--plan'),'cycle next',True)
        self.assertEqual(nxt['单件状态'],'待申请单件许可')
        self.assertFalse(nxt['原标志']['允许上传'])
        self.assertTrue(nxt['子项标志']['允许新增归档候选'])
        for value in (str(f.folder),f.f.run,f.c.task,f.c.actor,view['清单号'],'V002',f.f.head):
            self.assertNotIn(value,str((auto,report,nxt)))
        f.batch.send_one('V002')
        f.f.remote.pop()
        unsettled=self.project(f.cmd('next','--plan'),'cycle next')
        self.assertEqual(unsettled['原调度动作'],'暂停对账')
        self.assertIn('传输未决',unsettled['须核'])
        self.assertIn('有阻塞',unsettled['须核'])

    def test_actual_checkup_and_tick(self):
        fx=self.example(test_checkup.Checkup)
        args=fx.clocks(state='失败')
        case=fx.c
        data=b.read(args[-1])
        data['运行记录'][0]['errorCode']='automation-rate-limited'
        args[-1].write_text(json.dumps(data),encoding="utf8")
        result=self.project(fx.check(*args),'checkup',True)
        self.assertEqual(result['定时样本']['最近错误'],'automation-rate-limited')
        self.assertFalse(result['定时样本']['历史范围完整'])
        self.assertIn('样本有限流',result['须核'])
        case.publish()
        tick=case.tick()
        pending=self.project(tick,'auto tick/resume',True)
        self.assertIn('原业务包待核',pending['须核'])
        self.assertIs(pending['原标志']['允许开工'],False)
        stop=self.project(case.auto('finish','--run',tick['运行号'],'--pause-reason','用户暂停'),'auto finish',True)
        self.assertTrue(stop['已结束'])
        self.assertEqual(stop['暂停原因'],'用户暂停')
        again=self.project(case.auto('finish','--run',tick['运行号']),'auto finish')
        self.assertTrue(again['重复结束'])
        orders=self.project(case.cli('order','show','--sheet',case.sheet,'--table-id',case.table),'order show')
        self.assertEqual(orders['任务状态'],{'待领取':1})

    def test_actual_shelf(self):
        fx=self.example(test_shelf.ShelfTests)
        fx.fixture.register('private-canary',b'first')
        fx.fixture.capture()
        raw,_=fx.inspect()
        view=self.project(raw,'shelf inspect')
        self.assertEqual(view['分类'],{'旧目录已登记':1})
        self.assertIs(view['原标志']['允许直接移动'],False)
        self.assertNotIn(raw['目录快照'],str(view))

    def test_actual_preflight_offline(self):
        # The published archive is installed only under the fixture's temporary home.
        test_update.UpdateTests.setUpClass()
        fx=self.example(test_update.UpdateTests)
        fx.install()
        report=test_update.updater.execute('preflight',fx.home,offline=True)
        result=self.project(report,'preflight',True)
        self.assertIn('远端未核实',result['须核'])
        self.assertEqual(result['active_version'],report['active_version'])
        self.assertNotIn(str(fx.home),str(result))
        self.assertNotIn('instructions',str(result))
        fx.opener.open.assert_not_called()
        broken=self.project(dict(report,active_version='999.0.0',selftest='failed'))
        self.assertIn('预检状态与版本待核',broken['须核'])
        self.assertIn('自检未通过或不明',broken['须核'])

    def test_input_file_and_bad_inputs(self):
        with tempfile.TemporaryDirectory() as root:
            folder=Path(root)
            path=folder/'private-canary.json'
            text=' {"error":"private-canary"} '
            path.write_bytes(text.encode('utf-8-sig')+b'\r\n')
            before=test_checkup.files(folder)
            file=self.invoke(b'invalid','summarize','--input',path)
            self.assertEqual(file,self.invoke(path.read_bytes()))
            self.assertEqual(file['字符']['输入'],len(text))
            self.assertLess(file['字符']['减少'],0)
            self.assertEqual(before,test_checkup.files(folder))
            self.invoke(b'','--input',folder/'absent-private-canary',reject=True)
            self.invoke(b'','--input',folder,reject=True)
            self.invoke(b'','selftest','--input',path,reject=True)
            link=folder/'link'
            try:link.symlink_to(path)
            except OSError:pass
            else:self.invoke(b'','--input',link,reject=True)
        for raw in (b'',b'{}',b'{}{}',b'[]',b'{"x": NaN}',b'{"x":1e900}',b'{"a":{"k":2,"k":3}}',
                    b'{"x":"private-canary"',b'\xff',b' '*(8*1024*1024+1)):
            self.invoke(raw,reject=True)
        self.assertTrue(self.invoke(b'','selftest')['离线通过'])

    def test_conflict_in_last_item_and_no_leak(self):
        value='https://private-canary.invalid/secret?token=private-canary'
        doc=dict(状态=value,运行号=value,允许开工='false',允许上传=False,在途记录号=value,
                 试点启动=dict(第几小时=5,触发来源='补跑',模式='仅对账',用量判断='达到用量阈值'),
                 明细=[dict(路径=value)]*999+[dict(error=value,允许上传=True,阻塞原因=[value])])
        result=self.project(doc,'auto tick/resume',True)
        self.assertIsNone(result['原标志']['允许开工'])
        self.assertEqual(result['试点启动'],doc['试点启动'])
        self.assertTrue(result['写入在途'])
        self.assertTrue({'原输出含错误或异常','主项与子项标志冲突','有阻塞','仅核原票，禁止开启新业务'}<=set(result['须核']))
        skipped=self.project(dict(跳过试点=True,允许开工=False,状态='试点已到期',用量判断='用量待核'))
        self.assertIn('跳过试点，禁止开启新业务',skipped['须核'])
        self.assertFalse(skipped['含试点启动记录'])
        self.assertIn('禁止开启新业务',str(self.project(dict(状态=value,允许上传=True),'未识别')))

    def test_counter_includes_itself_at_decimal_boundaries(self):
        for size in range(1,1400):
            obj=b._briefing_measure({'error':'x'},size)
            n=len(json.dumps(obj,ensure_ascii=False,separators=(',',':')))
            self.assertEqual(obj['字符'],dict(输入=size,输出=n,减少=size-n))


if __name__=='__main__':unittest.main()
