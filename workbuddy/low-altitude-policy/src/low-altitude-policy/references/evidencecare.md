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

## 尝试原字节保全（1.17.0）

每次使用 `next --record` 登记新尝试时，先按原始字节核对，然后保存在本机批次的 `续查/尝试留存/<范围号>/<完整 SHA-256>/原件.bin`。两版使用同一路径时分别保全。同范围同摘要共用一个文件，不合并尝试记录。已有留存件损坏或无法安全写入时停止本次登记，禁止覆盖。工作目录须为本机私有，不能上传整个批次。采集新响应仍须另取文件名，禁止覆盖旧路径。

历史尝试缺少留存时，先确定原批次静止、具备本机维护授权。B 是原批次，C 是已授权的历史候选单件。D4、D5 分别为批次外的全新私有输出目录。没有候选时省略对应参数。每轮最多指定 64 个候选，不搜索磁盘。

```text
python -IB scripts/batch.py evidencecare archive --folder B --candidate C --preview --out D4
python -IB scripts/batch.py evidencecare archive --folder B --candidate C --out D5
python -IB scripts/batch.py evidencecare archive --folder B --preview
```

第一步只预览可匹配的尝试。第二步只增加按原摘要独立核对的本机留存副本，不改原件、原尝试、栏目任务、results.json 或续查三表。第三步不传候选，单独复验落盘结果。指定输出目录时另存 `尝试保全.json`。命令成功代表处理完成，须再核对“缺口数”和“全部匹配”。“新增保全数”按新增文件计，“已保全数”按可重放尝试计。预览的“全部匹配”包括可匹配候选，不表示已落盘。

同版的合格原字节只用于重放尝试。受阻响应即使留存，仍属受阻记录。旧版与新版原字节分别匹配后，`inspect` 仍会按原路径报告多摘要冲突，应与历史尝试可否重放分开。对原件和附件，仍须按原路径、版本及现有归档规则独立核验。缺少原摘要对应字节的尝试保留缺口，禁止用新取材料、文件名、相同大小、修改时间或人工改写摘要消除历史缺口。保全不会签发上传或验收许可。

### 核对历史尝试与现存副本（1.17.1）

先在安装目录外使用生效版脚本的绝对路径执行 evidencecare selftest。它在独立临时目录做单件隔离恢复和尝试留存实写、重复使用同一件，三个指标离线通过、尝试留存实写、同件复用均须为真。预检自带的案例通过不等于这项检查完成。Windows 通过路径和已打开的文件分别核对身份、大小、修改时间，创建或元数据时间只与同一接口的前后值比较。任何实际变化、损坏、链接或完整摘要不符仍须处理。

```text
python -IB scripts/batch.py evidencecare selftest
python -IB scripts/batch.py evidencecare archive --folder B --preview --trace J1 --trace J2
python -IB scripts/batch.py evidencecare archive --folder B --candidate C --preview --trace J1 --trace J2
python -IB scripts/batch.py evidencecare archive --folder B --candidate C
python -IB scripts/batch.py evidencecare archive --folder B --preview --trace J1 --trace J2
```

B 为已确认的原批次，C 为明确准许的历史副本。J1、J2 是完整的尝试记录号，不是异常行号、任务头或摘要前缀。--trace 仅用于 --preview，可指定至多 64 条。在本机保留核验输出，对外仅报脱敏结果。有人手工放过副本时，先核对登记摘要、当前原路径和留存副本的完整字节数与摘要。不得追认写入来源，记录已知人工操作，不得再手工复制到留存位置。损坏、同名异件、超出范围或台账不一致先停止，禁止覆盖、清空或强行刷新。

- 已可回放数与当前不可回放数按尝试记录数计，反映当前实际可读状态。原路径相符和已保全可能重叠，禁止相加。已有合格原路径但尚无留存副本，仍可以回放。
- 带候选预览时，缺口数表示采用全部已核候选后的预计剩余数。预览不会增加实际可回放数。可新增件数和新增保全数按唯一字节副本计，一件可证明多次尝试。
- 仅在静止且获准时实跑。实跑后去掉所有候选只读复核。若历史版本与当前版本同路径，旧记录的原路径相符可为假，但该记录必须留存相符且可回放。不能以补查新增成功倒推旧记录已恢复。
- next --record 失败时，只有本机活动授权、工作空间、已登记批次、任务头、执行时段和最近已见总表一致才能自动归属该任务。无法核实时保留未归属原包，不猜填。原表的错误记录不动。按任务统计异常数时，同时报告同一时段的未归属记录数。
