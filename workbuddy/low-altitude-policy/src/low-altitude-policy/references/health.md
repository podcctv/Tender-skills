## 负责人运行健康看板（1.14.0）

```text
python -IB scripts/batch.py health selftest
python -IB scripts/batch.py health demo --out D
python -IB scripts/batch.py health show --workspace W --sheet S --facts F --schedule J --history H --cadence hourly --out N
```

D、N 分别为私有目录下尚不存在的新目录，放在正式批次及技能目录外。演练只含 12 项虚构任务、4 项需关注、6 份虚构收尾样本。真实查看限已绑定负责人，沿用 checkup 的实时 S/F 和历史前缀核验。J、H 可用 clientmap 转换，缺少运行回读时可省略 H，计划也缺失时同时省略 J 和 H。缺失信息显示为未核，不能反推成功或零异常。取数中途发生变更时另取新鲜输入，不把两个时点拼成一份结论。

本机打开 `负责人运行健康看板.html`。按地区、任务号、本次执行端代称、关注状态和优先级筛选，导出筛选结果。配套 `运行健康.json` 可用于复核数字。文件含任务号和地区，限本机查看。已到期、需续期、受阻、退回待补和待验收列为需关注。异常按历史出现频率展示前 12 组，队列单独计算。本机单轮产出取最近 24 份已收尾且有断点的记录，断电未正常收尾不补造数据。其他设备无同等观测，不能据此考核所有成员。此视图不提供派发、代审、改表或远程执行功能。Windows 自动核验见第六节“Windows 本机 HTML 离线核验”。
