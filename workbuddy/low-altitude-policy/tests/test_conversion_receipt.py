"""Only invented local records. Verify binding to one staged object without disclosing record data."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import test_automation as auto
b=auto.batch


class Receipt(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/'样例批次'
        self.rel='logs/receipt.json'
        self.path=self.root/self.rel
        self.path.parent.mkdir(parents=True)
        self.stage='续查/待上传/市级/示例省/示例市/示例文件/正文_示例文件_123.html'
        self.source=self.root/self.stage
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(b'original test HTML')
        self.size=self.source.stat().st_size
        self.record=dict(nodeId='sample-node',requestId='private-test-id',status='uploaded',size=self.size)
        self.valid=dict(self.record,path=self.stage)

    def verify(self,data,**kw):
        raw=data if type(data) is bytes else json.dumps(data,ensure_ascii=False).encode('utf-8-sig')
        self.path.write_bytes(raw)
        params=dict(folder=self.root,rel=self.rel,uid='sample-node',stage=self.stage,
                    size=self.size,expected_sha=hashlib.sha256(raw).hexdigest())
        result=b._gap_receipt(**{**params,**kw})
        self.assertEqual(self.path.read_bytes(),raw)
        return result

    def bad(self,data,**kw):
        with self.assertRaises(ValueError) as ctx:self.verify(data,**kw)
        for value in ('private-test-id','sample-node','示例文件',str(self.root)):
            self.assertNotIn(value,str(ctx.exception))

    def test_paths(self):
        for key in ('path','filePath','localPath','sourcePath','artifactPath','localFilePath','fullPath','absolutePath'):
            for s in (self.stage,str(self.source),self.stage.replace('/','\\'),str(self.source).replace('/','\\')):
                self.assertIs(self.verify({'artifacts':[{**self.record,key:s}]}),True)

    def test_mapping(self):
        self.assertIs(self.verify({'library':{self.stage:[self.record]},'version':2}),True)
        self.assertIs(self.verify({str(self.source).replace('/','\\'):self.record}),True)
        self.assertIs(self.verify({self.stage:self.valid}),True)
        self.bad({'another/'+self.stage:self.valid})
        self.bad({self.stage:{**self.record,'filePath':'elsewhere'}})

    def test_no_splicing_or_ambiguous_records(self):
        fields=self.valid.copy()
        fields.pop('nodeId')
        self.bad([self.valid,self.valid])
        self.bad([self.valid,{'nodeId':'other'}])
        self.bad({'a':self.valid,'b':{**self.record,'nodeId':'other'}})
        self.bad({'path':self.stage,'info':self.record})
        self.bad({'fields':fields,'node':{'nodeId':'sample-node'}})
        self.bad([{},self.valid])
        self.bad({'data':{'payload':json.dumps(self.valid)}})

    def test_fields(self):
        for name in self.valid:
            wrong=self.valid.copy()
            del wrong[name]
            self.bad(wrong)
        for key,values in {'status':['success','UPLOADED','uploading','failed',True],
                           'requestId':['  ','',None,False,{}],
                           'nodeId':['sample','sample-node-more','sample-node ',None],
                           'size':[self.size+1,self.size-1,float(self.size),str(self.size),True]}.items():
            for val in values:self.bad({**self.valid,key:val})

    def test_paths_must_be_exact(self):
        for p in ('other/'+self.stage,str(self.source.parent.parent/self.source.name),self.source.name,
                  self.stage.replace('市级/','市级/../市级/'),self.stage.replace('市级/','市级\\..\\市级\\'),
                  './'+self.stage,self.stage+' ',self.stage+'/..',self.stage.replace('/','//'),
                  'file:///'+self.stage,self.stage+'.zip'):
            self.bad(dict(self.record,path=p))
        self.bad({**self.valid,'sourcePath':'wrong'})
        self.bad(self.valid,stage='../'+self.stage)
        self.bad(self.valid,rel='../logs/receipt.json')
        self.bad(self.valid,rel='outside/receipt.json')
        self.source.unlink()
        self.bad(self.valid)

    def test_bytes(self):
        self.bad(self.valid,expected_sha='0'*64)
        self.bad(self.valid,size=self.size+1)
        self.bad(b'{"nodeId":"sample-node","nodeId":"private-test-id"}')
        self.bad(b'{"private-test-id":true,"private-test-id":false,'+json.dumps(self.valid).encode()[1:])
        self.bad(b'{"value":NaN,'+json.dumps(self.valid).encode()[1:])
        self.bad(b'\xffbroken')
        self.bad(b' '*(4*1024*1024)+json.dumps(self.valid).encode())
