## 巡检摘要与模型输入控制

24 小时试点的每次调用都先在本机执行原命令。客户端把标准输出原样保存在本轮私有目录，单独检查退出码及标准错误。成功且输出为单个 JSON 对象时，才运行 `briefing`，只把摘要送进模型。先把全文贴进对话再压缩，已经消耗的输入不会减少。不要为生成摘要重跑 `tick`、`next`、`finish` 或其他带操作的命令。原命令失败时保留现场，核实原因，不重发、不自动补建计划。

在技能根目录运行以下命令。第二行假设已在本轮私有目录留存原输出，第三行是等价的标准输入示例（支持输入重定向的 shell）。

```sh
python -B scripts/batch.py briefing selftest
python -B scripts/batch.py briefing --input private/round-01/cycle-report.json
python -B scripts/batch.py briefing summarize < private/round-01/cycle-report.json
```

也可在本机用 Python 调用，以下示例只生成离线检查虚构输入，不读取团队资料。它会单独留存原输出，在退出码为零后打印摘要。私有留档目录由调用方保管，正式使用时每个命令与轮次分别新建文件。

```python
from pathlib import Path
import subprocess, sys, tempfile

batch = [sys.executable, "-B", "scripts/batch.py"]
with tempfile.TemporaryDirectory() as folder:
    original = Path(folder) / "offline.json"
    with original.open("xb") as output:
        subprocess.run([*batch, "checkup", "--offline"], stdout=output, check=True)
    subprocess.run([*batch, "briefing", "--input", original], check=True)
```

### 判读与边界

- `来源推断` 依据字段组合判断，不能证明原命令身份。只认可私有留档中与本轮对应的原始凭证。未知格式、标志冲突、失败、阻塞或在途时先回查原件，禁止据摘要开新业务。未列出的字段仍须按原流程核实。
- `原标志` 和 `子项标志` 分别展示原输出及下层条件。布尔值按原文保留，类型不明或子项互相冲突用 `null`，不把缺失推定为否。子项相同标志去重。摘要始终不能作为许可、审批、原票、回执、指令、实时快照或恢复参数，不能据此开工、上传、写表、验收、移动或重发。
- `cycle report` 只看下轮空额度预览。`cycle next` 的采集或归档只表示轮到该动作，仍需核实实时窗口和对应原始许可。核票、复验、暂停对账或过期时保留原票。下一件、子任务、原始标识和参数仅在本机按原输出读取。
- `auto tick` 和 `resume` 共享部分输出结构，统一标注。未见启动记录不能推定未启动。跳过试点、仅对账、用量待核、达到阈值或指令失效均不得开启新业务。试点小时从 1 计，定时与补跑分开。即使允许开工，也先核对在途写入和原业务包。`auto finish` 分开显示已结束、重复结束和报告状态，报告缺失不得重新结束。
- `checkup` 的历史不完整时只看样本。运行成功不能证明有业务增量或任务已提交。`shelf inspect` 只反映实物快照。`order show` 按任务及指令汇总，指令后记录不证明交付。`preflight` 隐去任务长文，仅保留自报版本和状态。仍须按原流程读取当前生效任务正文，校验时使用完整预检原件，不能用摘要替换。
- 仅读取一个 UTF-8 对象，接受 BOM，上限 8 MiB，文件须为本机普通文件。重复键、非有限数字、拼接对象、空对象、链接或不可读文件会报错。只输出固定字段、已知状态、版本号和计数，不回显未知键、路径、网址、令牌、完整标识及自由文本。
- `字符.输入` 按原 JSON 文本 Unicode 字符数统计，保留缩进，排除可选 BOM 和末尾一个换行。`字符.输出` 按紧凑摘要计算，包括统计字段本身，不含终端换行。`字符.减少` 为两者相减，短输入可能为负。字符差不能折算为实际 Token 或费用，真实用量另查客户端记录。

反例可直接在支持管道的 shell 运行。第一行应显示跳过试点、禁止开启新业务，第二行必须报错，不能取最后一个字段继续执行。

```sh
printf '%s\n' '{"状态":"试点已到期","跳过试点":true,"允许开工":false}' | python -B scripts/batch.py briefing
printf '%s\n' '{"error":true,"error":false}' | python -B scripts/batch.py briefing
```
