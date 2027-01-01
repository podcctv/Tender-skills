"""Trusted local HTML checks. Stub all launches, including failure cases."""
import os
import json
import tempfile
import unittest
import subprocess
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from unittest.mock import patch

from test_automation import batch as b


class LocalUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name).resolve()
        cls.source=Path(b._collect_demo(cls.root/'demo')['目录'])/'采集复盘.html'
        cls.doc=cls.source.read_text(encoding='utf8')

    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=self.root,prefix='中文 目录 ')
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        self.ext='.exe' if os.name=='nt' else ''
        self.args=SimpleNamespace(html=self.home/self.source.name,core=self.home/'playwright-core',
            node=self.home/('node'+self.ext),chromium=self.home/'chrome-win'/('chrome'+self.ext))
        self.args.html.write_bytes(self.doc.encode())
        for binary in (self.args.node,self.args.chromium):
            self.exe(binary)
        self.args.core.mkdir()
        (self.args.core/'index.js').write_bytes(b'')
        (self.args.core/'package.json').write_text('{"name":"playwright-core","version":"1.50.0"}')

    def exe(self,p):
        p.parent.mkdir(parents=True,exist_ok=True)
        p.touch()
        p.chmod(0o700)
        return p

    def test_missing_dependencies_never_launch(self):
        for k in ('node','chromium','core'):
            with patch.object(self.args,k,None),patch('subprocess.run') as launch:
                result=b._offline_ui(self.args)
                self.assertEqual((result['状态'],result['静态检查']),('未实测','模板符合'))
                launch.assert_not_called()

    def test_absent_chromium_reports_the_dependency_without_search_or_launch(self):
        with patch.object(self.args,'chromium',self.home/'missing'/('chrome'+self.ext)),patch('subprocess.run') as launch:
            result=b._offline_ui(self.args)
            self.assertEqual(result['状态'],'未实测')
            self.assertIn('Chromium路径不存在',result['原因'])
            launch.assert_not_called()

    def test_local_windows_paths(self):
        for name in [r'\\server\share\a',r'C:\WindowsApps\chrome.exe',r'C:relative',
                     r'C:\a\..\chrome.exe',r'chrome://inspect',r'C:\temp\file:stream']:
            self.assertFalse(b._offline_local(PureWindowsPath(name)))
        self.assertTrue(b._offline_local(PureWindowsPath(r'D:\工具 目录\chrome-win\chrome.exe')))

    def test_system_browser_or_bad_package_never_launch(self):
        for f in ('Program Files/Google/Chrome/Application/chrome','WindowsApps/chrome','chrome-win/msedge'):
            with patch.object(self.args,'chromium',self.exe(self.home/(f+self.ext))),patch('subprocess.run') as launch:
                self.assertFalse(b._offline_ui(self.args)['界面已实测'])
                launch.assert_not_called()
        (self.args.core/'package.json').write_text('{"name":"playwright","version":"1.50.0"}')
        with patch('subprocess.run') as launch:
            self.assertFalse(b._offline_ui(self.args)['界面已实测'])
            launch.assert_not_called()

    def test_download_or_altered_script_never_launch(self):
        for doc in ('<h1>local</h1>',self.doc.replace('<script>','<script>location.reload();'),
                    self.doc.replace('</head>','<meta http-equiv="refresh" content="1"></head>'),
                    self.doc.replace('<main>','<main><svg></svg>')):
            self.args.html.write_bytes(doc.encode())
            with patch('subprocess.run') as launch:
                self.assertEqual(b._offline_ui(self.args)['静态检查'],'未通过')
                launch.assert_not_called()

    def test_explicit_launch_only(self):
        payload=dict(状态='未通过',界面已实测=True,失败步骤='重置',实测项={},页面错误=1,拦截请求=0)
        with patch.dict(os.environ,NODE_OPTIONS='--inspect',PWDEBUG='1',DEBUG='*'),patch('subprocess.run') as launch:
            launch.return_value=SimpleNamespace(returncode=0,stdout=json.dumps(payload).encode())
            result=b._offline_ui(self.args)
        self.assertEqual((result['状态'],result['失败步骤']),('未通过','重置'))
        launch.assert_called_once()
        argv,kw=launch.call_args.args[0],launch.call_args.kwargs
        self.assertEqual(argv[:2],[str(self.args.node),'-e'])
        self.assertEqual(argv[3:],[str(self.args.core),str(self.args.chromium),'collect'])
        self.assertFalse(kw['shell'])
        self.assertFalse({'NODE_OPTIONS','PWDEBUG','DEBUG'} & kw['env'].keys())
        self.assertIn(b'default-src',kw['input'])
        self.assertNotIn(str(self.home).encode(),kw['input'])
        for word in ['headless:true','offline:true',"serviceWorkers:'block'","context.route('**/*'",
                     'executablePath:exe','await browser.close()','await clear()']:
            self.assertIn(word,argv[2])
        for word in ['browser-use','chrome://','connectOverCDP','remote-debugging-port',
                     'start chrome','child_process','launchPersistentContext','page.goto']:
            self.assertNotIn(word,argv[2])
        self.assertLess(argv[2].index("step='卡片数据'"),argv[2].index('check(rows.every'))
        self.assertEqual(self.args.html.read_bytes(),self.doc.encode())

    def test_timeout_and_invalid_result_no_retry(self):
        for error in [subprocess.TimeoutExpired('node',45),OSError('private'),
                      SimpleNamespace(returncode=1),SimpleNamespace(returncode=0,stdout=b'{}'),
                      SimpleNamespace(returncode=0,stdout=json.dumps(dict(状态='通过',界面已实测=True,
                          失败步骤='',实测项={},页面错误=0,拦截请求=0)).encode())]:
            with patch('subprocess.run',side_effect=[error]) as launch:
                result=b._offline_ui(self.args)
                self.assertFalse(result['界面已实测'])
                self.assertNotIn('private',str(result))
                launch.assert_called_once()

    def test_templates_are_isolated(self):
        for path,html in [('商机增量工作台.html',b._pulse_html({})),
                          ('负责人运行健康看板.html',b._health_html({})),
                          ('采集复盘.html',self.doc)]:
            output=b._offline_template(path,html)
            self.assertEqual(output.count('Content-Security-Policy'),2)
            self.assertIsNone(b._offline_template('网页原件.html',html))
