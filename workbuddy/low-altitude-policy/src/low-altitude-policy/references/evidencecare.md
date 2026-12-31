# 本机证据诊断与隔离恢复

同一文件被多个附件引用时，只读一遍实物，按各条登记分别验算。文件有效、角色归属、政策效力和归档许可分别核查。本工具仅做本机字节核对，不访问网络、团队库或总表。

## 离线演练

```text
python -IB scripts/batch.py evidencecare selftest
python -IB scripts/batch.py evidencecare demo --out D0
```

虚构样例有 5 条引用。3 条内嵌附件共用同页、复用读取 2 次，另有 1 个缺件和 1 个越界路径。1 个缺件匹配历史候选，演练只在临时目录中隔离核对，D0 留存证据诊断.json。

## 只读排查

在已经授权的本机静止批次 B 或保留原相对路径的完整副本上运行。输出目录必须是批次和安装、状态目录之外的全新私有目录，父目录须已存在。下列参数都是占位示例。

```text
python -IB scripts/batch.py evidencecare inspect --folder B --out D1
python -IB scripts/batch.py evidencecare inspect --folder B --candidate C/backup.pdf --relative evidence/example.pdf --out D2
```

核对 plan.json 与 results.json 范围，检查文件版本、附件、检索日志及已有的续查尝试、栏目记录、分页快照。正在处理的证据若尚未登记，可重复指定 --relative，仅检查安全的批次相对路径。每一个 --candidate 必须指向获准读取的单个本机文件，最多 64 件。不会递归查找、下载或从旧路径猜测关联。

查看证据诊断.json 的明细。对象号用于单件定位，路径摘要用于比对重复引用，候选序号从 1 开始。已核字节数按摘要与大小均通过的引用条数统计。诊断成功退出仅说明完成检查。若读到并发改动，放弃本次结果，待静止后重读。现场残缺时仅记录已证实的当前状态，禁止倒推历史报错成因。

| 结果 | 无人值守处理 |
|---|---|
| EVIDENCE_MISSING | 核实旧路径或已授权本机候选。仅有完整登记摘要、大小和唯一匹配时可隔离 |
| EVIDENCE_BUSY、EVIDENCE_UNSTABLE | 等文件关闭或下次空闲再查，禁止反复占用窗口 |
| EVIDENCE_DENIED、EVIDENCE_LONG_PATH、EVIDENCE_PARENT、EVIDENCE_IO | 核对权限、路径长度、父目录和设备状态。保留原件，不变更系统权限 |
| EVIDENCE_BLOCKED、EVIDENCE_UNSAFE_PATH、EVIDENCE_MANIFEST | 拒绝链接、特殊文件、越界和不可靠的分页关联 |
| EVIDENCE_HASH、EVIDENCE_SIZE、EVIDENCE_CONFLICT、EVIDENCE_CONTENT、EVIDENCE_EMPTY | 单件待核，禁止覆盖、合并角色或修改历史登记 |
| EVIDENCE_NO_HASH、HASH_ONLY | 缺少登记摘要或仅核到摘要，保留待补依据，不以本次实测替代原登记 |

## 单件隔离

```text
python -IB scripts/batch.py evidencecare recover --folder B --item R对象号其余部分 --candidate C/backup.pdf --out D3
```

用 D2 明细中的完整对象号替换示例值。只处理 evidence 目录下确实缺失、登记完整 SHA-256 和正整数字节数的单件版本或附件。候选按原件格式再次核对，回读隔离件并复核输入未变化。仅在全新 D3 中生成隔离件.bin 与隔离核对.json。只有隔离件没有核对记录时视为未完成。不得直接执行隔离件。

原批次仍缺件。后续由获授权人员核对来源、版本、定位与角色，再依原流程补证。禁止自动改 results.json、补造历史记录、覆盖原路径、代替独立附件、直接上传或自动结案。诊断和隔离结果只保留在本机，异常回报仅带必要的脱敏定位与错误码。
