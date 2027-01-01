# 客户端只读适配（1.14.0）

用于把已授权的客户端导出一次性变成 checkup 所需输入。仅在本机私有目录运行，不连接数据库、不改计划、队列或总表。所有时间以实际读取为准。原始导出、F/J/H 含身份、其他计划提示词或运行标识，均不得公开、上传团队或粘贴聊天。只汇报脱敏数字。

## 离线演练

```text
python -IB scripts/batch.py clientmap selftest
python -IB scripts/batch.py clientmap demo --out D
```

D 为私有父目录下不存在的新子目录。演练只写虚构的适配核对.json。9 次运行中定时 7、补跑 2，限流失败分别 2、1，另有定时重启中断标记 2。无客户端取数或业务结论。

## 真实导出

在本机空闲窗口通过已授权的客户端读取方式导出实际数据，不调整原文。用三个 UTF-8 JSON 对象，各不超过 4 MiB。可用原中文字段或以下别名。时间使用有时区的 ISO 秒时间或 Unix 十位秒、十三位毫秒整数。每份均有自己的 read_at，超过 180 秒重新导出，禁止刷新时间戳冒充新证据。标志位只用布尔或数值 0/1。

- W 为已绑定工作空间，S 为同次完整导出的在线总表 CSV。F0 沿用 batch.md 第六节 F 的实时回读对象。也可用 workspace、user_uid、space_id、folder_id、table_id、tab_id、sheet_type（在线CSV）、target、node、complete、can_read、can_append、can_deliver、can_archive 及实际 inbox、inbox_id、unique_inbox。S 原字节计算总表摘要，若已带 sheet_sha256 必须一致。不可依靠本机预期值补齐缺失身份、权限或目标。
- J0 用 read_at、complete、automations，若有总条数或分页事实一并提供 total、has_more、pages_complete。须读全含暂停项。每项原字段 id、name、prompt、status（ACTIVE 或 PAUSED），已删除标志 is_deleted、deleted_at 或 DELETED 单列计数。巡检项还需 type（如 LOCAL）、cwds（唯一目录的数组或 JSON 数组字符串）、rrule（如 FREQ=HOURLY;INTERVAL=1）及 next_run_at。仅统一 Windows 路径分隔符。保留提示词空格、换行及标点。
- H0 用 read_at、runs，仅取该组巡检计划。覆盖范围有据时提供 since、until、complete、total（去重后）、has_more 或 pages_complete。每条用 id、automation_id、started_at、finished_at、success、metadata_json、reason_code，保留原始空值。触发来源读 metadata_json.runKind，scheduled、missed、manual 分列。失败原因不推断触发来源，缺终态不算成功。同号同内容仅计一次，同号异文停止。历史范围缺证时不推断全量或连续限流。

```text
python -IB scripts/batch.py clientmap convert --workspace W --sheet S --facts F0 --schedule J0 --history H0 --cadence hourly --out D
python -IB scripts/batch.py checkup --workspace W --sheet S --facts D/F.json --schedule D/J.json --history D/H.json --cadence hourly
```

将代号替换为实际路径，按实测计划选 hourly、native 或 staggered。可省略历史，或同时省略计划与历史，两条命令对应省略参数。每次使用新 D。先看适配核对.json 的生成文件与核对结论。计划不匹配时通常只产出 F/J 和差异摘要。自 1.16.0 起，唯一单项计划只有启用状态不同且确为暂停时，允许保留同一计划核实过的历史 H。仍标记暂停，不重建或恢复。退出码 0 仅表示转换完成。适配不提供写入许可。遇并发或导出变化，停用本次输出，待自然收尾后重新取数。
