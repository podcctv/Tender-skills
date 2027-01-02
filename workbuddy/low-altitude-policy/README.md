# 低空经济政策采集与核验 · WorkBuddy

`low-altitude-policy` 帮你从区县向上追查低空经济、无人机和政务航空政策。它会列出正式原文、附件、适用条件和仍缺的证据，把规划指标、资金下达与实际采购分开记录。批量调研可以分区协作、从断点续查，最后由负责人验收。

## 项目简介

本项目是 WorkBuddy 的个人技能，用于系统性地采集和核验中国各地区的低空经济相关政策文件。核心功能包括：

- **政策检索**：从区县级别向上追溯低空经济、无人机、政务航空政策
- **证据核验**：验证政策原文、附件、适用条件和时效性
- **批量调研**：支持分区协作、任务断点续查
- **团队协作**：负责人统筹审核、成员分工采集、人工验收

## 功能特性

### 1.24.0 绍兴交通局新件发现与入库

复用已核的单栏目取样，按本机台账和团队索引过滤重复件。持有效采集票，选择唯一公开文件，查验详情、原件红头、效力和逐页内容。公报补件单列，独立回读和索引复验通过后才计新增。详见[本级新件指南](src/low-altitude-policy/references/cityfiling.md)。

### 1.23.1 绍兴交通局栏目与单件回源

区分通用记录、本栏文章和渲染后的可见条目，按类别汇总被阻止的请求。固定的应急预案可凭已封签的官方详情与独立团队副本做一次同站附件对照。诊断不申请上传、不写总表、不启动计划。详见[取数与复核指南](src/low-altitude-policy/references/acquire.md)。

### 1.23.0 绍兴本级新政策入库

在负责人单机模式下，先用 cycle screen 对照本机版本和团队索引，确认有待查线索再签发。cycle scout 在批准的 Q-B02 栏目内选出一条线索，必要时渲染动态页面，核对正式详情、查重后下载独立 PDF。cycle qualify 将逐页文本和来源绑定到同一张采集票。WorkBuddy 逐项核实、取得公开许可后，沿用单件上传、独立下载、总表单行追加和复验。cycle closure 只计算本指令下已复验的新件。升级不启用定时计划。

### 1.22.0 真实取数与失败补查

已保存的政府采购公告、详情和动态列表可先用 `acquire inspect` 离线复核。按清单取样时，技能先直取，必要时用内置 Chromium 渲染，再按审批范围查备用入口。受阻即停该站，原文与补查记录可独立复核。正式主件沿用原任务的查重与回读流程，重复请求和内容差异会被拦截。详见[真实取数指南](src/low-altitude-policy/references/acquire.md)。

### 1.21.0 原小时计划 24 小时试点

负责人可以在原任务上单独批准一次 24 小时试点。每小时只准一个真实定时或补跑轮次，重复启动不占新额度，过期只处理原票。原计划保持原样，是否启停由负责人决定。用 `cycle day` 区分实际触发、本机开轮、有效采集和已复验入库，分母为零或用量不可核时不报百分比或估算费用。用 `briefing` 在本机先保留原凭据，再输出脱敏短摘要。全体读表端先升级才可签发 C3。

### 1.20.0 新发现政策核验与归档

原负责人可在总表限定检索组、政府网站和新件数量。WorkBuddy 查到正式政策后，先查团队索引和本机存量，再审查详情页与独立 PDF。只有完成授权、独立下载、索引回写和实物复验才计入库。原有只查不传的指令继续有效。详情不全、疑似汇编、附件和复杂 PDF 进入复核，发送结果不明先对账。

所有读表端先升级，再签发 C2。运行 `cycle newtest` 核对参数限制，参见安装包中“从新发现到总表回读”。同一轮次可导出已复验新件合并副本。负责人单机按剩余动作和时间决定是否续期，重复容量提醒保留合并次数。升级不会自动启用暂停的计划。

### 1.19.0 负责人单机连续采集

在原任务总表下达一次“连续采集”指令，锁定本地区检索组、已核准的独立 PDF 清单、逐轮限额和截止时间。WorkBuddy 每次巡检优先处理未决票和索引，再交替归档和检索。审批后新发现的材料留待复核。遇到限流时，先处理其他组，到期重新核查。任务授权只对原负责人、原设备、原任务轮次有效。小时计划若已暂停，需另行启用。

升级所有读表端后先运行 `cycle selftest` 和 `reconcile selftest`。安装包的 `references/batch.md` 给出了连续采集和总表单行失联恢复的完整步骤。已写入的尾行可以核验原凭据后补记本机确认。未查明写入结果时禁止重发。

### 1.18.0 负责人单机批量归档

一个任务一次批准一份独立 PDF 主件清单。默认最多 5 件，可设 1 至 20 件。WorkBuddy 先核对团队实物与索引，逐件申请授权、发送、独立下载核对并登记。发送前孤立的材料问题单独反馈，发送后结果不明时先核原票，禁止重传。每件均须通过总表和实物复验，才处理下一件。清单完成后保留原范围，整批验收仍由负责人决定。

首次签发前应先升级全部读表端。使用 `python -IB scripts/batch.py intake selftest` 离线核验预筛，再查阅安装包中 `references/batch.md` 的批量归档章节。所有团队读写由 WorkBuddy 完成。

### 1.17.1 Windows 证据留存修复

[历史证据核验](src/low-altitude-policy/references/evidencecare.md)修复了 Windows 下不同时间戳来源造成的替换误报。新增按尝试记录号核对原件和留存件、区分预览和实际可回放数。新登记失败在本机任务归属可证时自动关联原任务，不能修改历史记录。

### 1.17.0 负责人单机试运行

负责人在 WorkBuddy 用[总表指令](src/low-altitude-policy/references/order.md)暂停、恢复常规、安排单件归档或指定补查。先升级所有读表端。按[尝试保全](src/low-altitude-policy/references/evidencecare.md)保存可回放原件，缺证继续留账。[单机归档](src/low-altitude-policy/references/solo.md)逐件查重、许可、回读和登记。需要 WorkBuddy 执行实际资料库操作。多人联机和现场无人值守须另行验证。

### 1.16.1 Windows 本地报告离线核验

[本地核验说明](src/low-altitude-policy/references/batch.md)新增 `offline-ui`。只通过已核实的 `playwright-core` 和内置 Chromium 进行无头核验。采集复盘会检查搜索、状态筛选和重置，其他五类报告核对首屏。缺少依赖时保留静态检查并标明未实测，禁止尝试系统浏览器、远程调试或自动安装。

### 1.16.0 总表调度、采购预警与跨区经验

[总表与归档](src/low-altitude-policy/references/depot.md)分开核对发布、续期、异常和原件新增。原计划暂停时保留历史和暂停状态。[政府采购](src/low-altitude-policy/references/govproc.md)支持中央、地方和五省指定入口的公开详情。[跨区参考](src/low-altitude-policy/references/transfer.md)只调整本级候选顺序。[预警页](src/low-altitude-policy/references/radar.md)分开列出投标窗口、补查和[合同履约时点](src/low-altitude-policy/references/renewal.md)。可在本机执行 python -IB scripts/batch.py radar selftest 及 transfer selftest。仅本地提醒，不代替业主审核或原文核验。

### 1.15.0 真实采集与自动复盘

[从响应到断点](src/low-altitude-policy/references/collect.md)保留原件与时点，将[公开取数](src/low-altitude-policy/references/fetchpublic.md)、[入口反馈](src/low-altitude-policy/references/feedback.md)接入原有巡检。首个[采购模板](src/low-altitude-policy/references/notice.md)支持绍兴城发单一来源公示与单标段结果。[增量分析](src/low-altitude-policy/references/tracking.md)保留变更和未见记录，可在[复盘页](src/low-altitude-policy/references/collectview.md)核对来源与建议。用 python -IB scripts/batch.py collect selftest 离线验证。复盘不会自动派单、验收或覆盖团队资料。

### 1.14.0 无人值守采集与运行健康

沿用既有计划、唯一总表及审批规则。[客户端回读](src/low-altitude-policy/references/clientmap.md)分开统计定时、补跑和限流。[自动巡检](src/low-altitude-policy/references/operations.md)核对多个截止时间，对受阻入口给出退避和续查建议，收尾异常可独立对账。[证据诊断](src/low-altitude-policy/references/evidencecare.md)只把摘要及大小均匹配的候选单独隔离保存。[采集效率](src/low-altitude-policy/references/efficiency.md)分列重复检索、有效推进和闭合。[负责人运行健康看板](src/low-altitude-policy/references/health.md)可离线筛选任务和本机收尾样本。在安装目录执行 `python -IB scripts/batch.py health demo --out 演练看板`，输出目录须为新目录。

### 1.13.1 巡检稳定性与单行回写

- [运行报告与限流诊断](src/low-altitude-policy/references/stability.md)记录本轮实际版本、总表新增行和剩余队列。定时、补跑、手动分开统计。成功收尾可按原运行号查同一回执，不影响下一轮。
- [写表复核](src/low-altitude-policy/references/rowcheck.md)核对表头、行号、18 列与许可。原请求可直接复验，负责人确认本人异常后同步核销。短时同类报错合包，保留逐次记录。
- 离线试跑 `python -IB scripts/batch.py stability selftest`。演练加用 `stability demo --out 新目录`，不读取团队总表。

### 1.13.0 栏目核对与持续商机分析

- [浏览器单件取证](src/low-altitude-policy/references/browserproof.md)核对授权公开页面的同源附件，从响应到本地字节逐件比对。[栏目树核验](src/low-altitude-policy/references/columns.md)区分目录边界与文件完整性，支持无分页列表、子栏目、时间边界和补查队列。
- [场景清单](src/low-altitude-policy/references/scenes.md)区分供给和需求。[商机增量](src/low-altitude-policy/references/pulse.md)对照多期静止批次，保留阶段、金额、证据及评级变化，单列临期跟进与未归档日报。离线试跑用 `python -IB scripts/batch.py pulse demo --out 本地演练`。
- 负责人只读核对增加含表头行数、快照摘要、补跑次数和异常待回读包数。原定时计划、团队账本格式和网页撤下后的审批规则不变。

### 1.12.2 已隔离网页撤下后的续办与写表校验

仅在原负责人确认自行删除已隔离的共享网页后，通过 `collab --action verify-retired` 对照历史导出、原上传日志、已登记 PDF 和本轮目录。核实后仅续办一份无损 ZIP。保留原票和各附件定位，历史网页不进入移动清单。所有读表端先升级。每次 `auto prepare` 获准后生成独立的无表头单行文件。请按[第六节](src/low-altitude-policy/references/batch.md)核对摘要和写入区域，重复表头须停写。

### 1.12.1 多附件共享网页归档

历史正文 HTML 同时承载多个内嵌附件时，支持逐条核实附件并保留一份合页 ZIP。完整上传日志可以包含其他文件，须唯一匹配原始传输。用 `collab --action verify-web` 先核证，按[操作说明](src/low-altitude-policy/references/batch.md)执行单件维护。活跃读表端先升级。

### 1.12.0 全国商机全景工作台

从已授权的政策与采购批次重核证据，按项目、标包和轮次生成离线工作台。按实施地区逐级查看，区分本级与下辖，可筛选优先级、需求方向、阶段，导出跟进清单并查证据。使用 `python -IB scripts/batch.py market demo --since 2026-12-20 --out 演练` 体验虚构示例。实际批次按[操作说明](src/low-altitude-policy/references/market.md)运行。地区底册不代表已完成全国检索，P0 仅提示当日优先核查。

### 1.11.1 历史网页和当前附件分开核对

当旧版发送的 HTML 正文已改列为同一版本 PDF 的附件，按发送时正文路径独立核验上传回执、旧暂存件和平台导出，再以当前附件角色无损归档。支持核对未保存原路径的早期票据。原回执缺失、当前附件归属不明或有多个候选时保留现场。团队目录体检另列全部旧标题目录和未登记实物所在目录。涉及此类登记时所有参与端先更新。

### 1.11.0 政策与资金穿透

- 按国家、省、市、区县条款追到资金下达、财政预算和采购意向，再按标包核对招标、结果和合同。支持从结果反查。缺少明示依据时列出待查编号。
- 预算调整保留历史版本。采购更正、终止、重招分轮处理，各阶段金额单列。可用离线页面浏览依据、查差异、导出九张分表。
- 安装后运行 `python -I -B scripts/batch.py trace demo --out 虚构演练`，查看政策资金穿透.html。演练不会写入团队空间。正式使用见 [核证说明](src/low-altitude-policy/references/trace.md)。

### 1.10.0 全国排程、补查、导航反馈和旧目录体检

- `territory split` 按代码、历史行政路径、检索组与时窗拆分。可对比两版计划或仅增排新时间段，区划变化先核边界。
- `gapscan review` 核对原批次的缺件、分页与冲突。`supply preview` 按成员区域、容量和原任务状态给出建议，保留原端恢复、负责人单写与人工验收。
- `learn observe`、`merge`、`rank` 将实测归并后排序，不自动启停正式入口。`shelf inspect` 只读检查已登记和未登记实物，网页转换须核对原始凭据。
- 离线演练可分别运行 `python -IB scripts/batch.py supply demo --out D1` 和 `python -IB scripts/batch.py learn demo --out D2`，只在新目录生成虚构演练数据。

### 1.9.0 只读联调、页面核验与采购关联

已安装的技能从原更新源检查版本。运行 `python -IB scripts/batch.py checkup --offline` 可一次复算区域、页面、附件、商机与采购链示例。已绑定负责人、采集成员和未登记设备均可单独核对接入条件，不领取、不写表、不修改原调度。只有真实客户端运行历史可用于区分手动和定时。

- [只读联调](src/low-altitude-policy/references/batch.md)核对绑定、总表、在途写入、任务轮次、断点和计划。运行回读与计划配置分别报告。
- [页面与附件](src/low-altitude-policy/references/pagecheck.md)核对浏览器保存的渲染结果，生成缺件及分页复核队列。采集端负责正常浏览和取证。
- [项目与合同](src/low-altitude-policy/references/opportunity.md)按证据关联意向、标包、结果和履约，另列存量与复查线索。

### 1.8.0 全国底册、浙江导航与商机研判

- 区划按 2023 至 2025 年末快照和 2026 年新疆已核增量查询，支持同名消歧、差异预览、真实隶属归档、跨年度提醒和分片排程。
- 浙江 102 个省市县级节点均列出候选门户，按来源类别生成缺口，保留团队停用决定。导航维护与历史线索只影响排查顺序。
- 商机按项目、标包和轮次核验时点、附件、预算与成交，生成证据链和待补清单。内置演练使用虚构数据。
- [区划和排程](src/low-altitude-policy/references/batch.md) · [商机研判](src/low-altitude-policy/references/opportunity.md)。离线执行 python -IB scripts/batch.py catalog verify 或 python -IB scripts/batch.py opportunity --selftest。升级沿用现有总表、原有计划、绑定和断点。

### 1.7.1 归档目录修正

- 新件按“国家/省名/市名/区县名/政策标题”落位。国家、省、市本级文件直接归至对应层次。总表与收件位置不变。
- 兼容旧分类目录的索引和未决上传，不为改路径重复下载或上传。确需整理历史目录时，全部参与者先升级，负责人按[归档说明](src/low-altitude-policy/references/batch.md)第四节核对迁移前后实物和索引。定时巡检不移动旧文件。

### 1.7.0 版本更新

- 先按负责人和成员的在办数预览分发，再按明确批准的任务逐项追加。受阻任务可以退回，已验收项目可补查。
- 维护地区、检索组和官方入口清单，根据已核原件与近期失败调整查询顺序。用本地页面发现政务栏目、文号和附件。
- 网页原始字节单独封装，回读时核对封装及内件。旧版转换件取得真实回执后可隔离，独立文件继续归档。

## 安装或从旧版迁移

### 本地定时巡检与多人协作

- 在原初始化设备上保留同一负责人身份，使用一套巡检。支持原生半小时、经确认的整点半点错峰，或经授权的每小时一次。用 `auto reconcile` 复用已有触发项，按真实下次运行时间核验。发给自己即可采集。采集权限止于提交，验收需要负责人明确决定。单机不创建收件目录或第二个账号。
- 自 1.5.0 起支持跨关机或休眠续查。原设备下次巡检核对任务、回执和断点，原执行中任务超过两小时后按同一轮次追加“恢复”，回读通过才继续。已有计划沿用。多人启用前所有参与端先升级，旧端无法读取新动作。任务改派、历史不一致或传输未核清时禁止抢做和重传。
- 自 1.6.0 起，负责人和成员均可经授权按小时巡检。成员只投递本人异常和业务请求。负责人复核后把异常追加至原表，按类别、环节和代码导出复盘报告。全员先升级再写首条异常。首次接续缺少查重日志的旧批次可用已保存的范围号和快照号交叉核验。
- 自 1.7.0 起，负责人可用 `board dispatch` 预览负载，用 `board followup` 退回或发起关联补查。检索导航由负责人审核，成员读取同一总表自动排序。网页原件用单文件 ZIP 并校验双摘要。旧转换节点须凭原上传记录单件核实。先升级所有参与端再启用导航和网页封装。
- 多人启用后，其他成员只采集，回写请求由负责人原设备在同一张表逐条确认。负责人设备离线时请求等候。需要客户端支持可靠的投递来源、原始文件回读、在线 CSV 范围写入和本地调度。详见[自动协作第六节](src/low-altitude-policy/references/batch.md#六首次接入与本地自动协作)。实际调度、联网与上传依赖 WorkBuddy 提供的工具和权限。
- 国内分发源如尚未同步，请使用同一可信提交中的 [发行文件目录](dist/) 和 [版本清单](release.json)。按清单的 version 取 `install-版本.py` 和 `low-altitude-policy-版本.zip`，分别核实 updater_sha256 和 sha256，在技能目录外运行 `python -I -B install-版本.py update --archive low-altitude-policy-版本.zip --sha256 完整包摘要`。以下 Gitee 提示词在对应发行版已同步后使用。

### Gitee 分发

**从 1.3.1 起，自动版本检查只使用 Gitee。** 旧版更新器仍连接旧地址。首次安装、从 1.3.0 或更早版本迁移、回退至旧版后重新升级，都请用下面的新安装器。先结束正在运行的政策任务，避免切换版本时写入同一目录。

在 WorkBuddy 新建本地任务，选择技能目录以外的工作文件夹，复制下方整段提示词。电脑需有 Python 3.10 或更高版本，无需安装第三方依赖或登录 Gitee。

<!-- release:start -->
[下载 1.24.0 技能包](https://gitee.com/Flanker/low-altitude-policy/raw/main/dist/low-altitude-policy-1.24.0.zip) · [版本清单](https://gitee.com/Flanker/low-altitude-policy/raw/main/release.json) · [更新器源码](src/low-altitude-policy/scripts/update_skill.py)

```text
请为当前用户安装或升级 WorkBuddy 个人技能 low-altitude-policy 到 1.24.0。
只从 Gitee 获取安装器和技能包。不要运行旧版更新器，不要上传本地数据或索取凭据。

1. 在技能目录外新建临时目录，通过 HTTPS GET 读取
https://gitee.com/api/v5/repos/Flanker/low-altitude-policy/contents/dist/install-1.24.0.py?ref=main
确认响应是文件，path 为 dist/install-1.24.0.py，encoding 为 base64。
严格解码 content，核对字节数与 size 一致，按原始字节保存为 install-1.24.0.py。
仅在接口连接失败或服务不可用时，才改用同一文件的 Raw 地址
https://gitee.com/Flanker/low-altitude-policy/raw/main/dist/install-1.24.0.py
只允许 Raw 地址一次 HTTPS 302 跳转到 raw.giteeusercontent.com，路径不变且查询参数仅含 signature。
全程校验证书，不输出签名链接。

2. 计算安装器文件的 SHA-256，必须等于
bf132085d9d94abaad8a65352a4e8be558efb18040e04dfc88e0915be822a61b
校验通过后，在临时目录用 Python 3.10+ 执行以下命令，限定技能包的 SHA-256。
python -I -B install-1.24.0.py update --sha256 e0ff5e447f2d062ec0c9f709cac7d4eb4aa3e0195701bcca264d1a1baf395b92

3. 安装成功后，将下列路径展开为当前用户的绝对路径，再执行
python -I -B "~/.workbuddy/skills/low-altitude-policy/scripts/update_skill.py" status
确认版本和离线自检结果，报告原版本、生效版本和备份位置。已有更高版本时保留它。
任一步骤失败都要停止，说明原因并保留已有资料，不要手动覆盖或删除技能目录。
```
<!-- release:end -->

Windows 可将命令中的 `python` 替换为 `py -3`，macOS 可用 `python3`。首次安装也可下载上方技能包，在 **技能 → 添加技能 → 上传技能** 中直接选择 ZIP。安装后新建任务，确认已启用“低空经济政策采集与核验”。从旧版升级请用提示词，以便保留本机资料。

## 首次试用

> 查询桐乡市近三年的低空经济政策。按当前日期核对效力、申报条件和截止日期，列明正式原文、附件及尚待核实的事项。附上本次技能检查的 status、active_version 和 selftest。

联网检索和文档读取取决于 WorkBuddy 当前可用的工具与权限。自检通过仅说明脚本能运行。引用政策前仍需核对发文机关、适用日期、正文和附件。

### 任务流程

1. **选择任务**：指定目标地区、日期范围和交付标准
2. **查找与核实**：联网检索政策原文、核对效力、申报条件和截止日期
3. **保存与交付**：记录正式原文、附件及尚待核实的事项
4. **本地操作**：执行批次命令、归档等操作
5. **复核**：负责人审核采集结果

### 协作模式

- **负责人**：统筹审核、管理任务总表、复核成员提交
- **成员**：领取任务、采集政策、提交原件事项

## 版本检查和恢复

- 启用技能后，每个独立政策任务开始时由 WorkBuddy 执行一次 `preflight`。更新器先从 Gitee 公开 API 读取发行清单，仅在有新版时下载 ZIP。网络不可用时尝试同仓库 Raw 地址。两处均不可用时，`unavailable` 表示已改用通过本机核验的版本。若任务要求必须使用最新版，无法确认时应暂停。
- 安装器核验包大小、SHA-256、文件清单、逐文件摘要和版本，切换前后分别自检。更新时备份旧版，保留额外的本地资料。发现摘要异常、受管文件被改动、权限不足或自检失败时停止。校验依赖对 Gitee 发布者的信任。
- 想跳过本次升级，可说“本次不更新技能”。明确要求离线时使用 `preflight --offline`，全程不联网。只查版本用 `check`，手动升级用 `update`，核查本机安装用 `status`。上述联网操作均使用新版更新器。
- 需要回退时用 `rollback`，更新中断且有记录时用 `recover`。备份保存在 `~/.workbuddy/skill-backups/low-altitude-policy/`。回退至旧版后请重新按本页提示词迁移。详见[版本管理说明](src/low-altitude-policy/references/updates.md)。

## 1.3.0 单表统筹、分区采集与人工验收

- 在已授权的 WorkBuddy 团队根目录使用一份在线 CSV 表格“低空经济政策任务总表.csv”。通过 `board` 在同一文件中登记成员、提议和发布、分派、领取、更新进度、登记原件、提交、评判和退回。全部保留前序记录。负责人明确评判，成员不得自验。任务发文地区唯一，统筹审校可并行。
- 每次先复用团队原件，按稳定身份、来源信号和字节摘要判断是否补取。分区成员仅处理本人领取的地区。发现跨区缺件只转交线索。同一系统用户跨工作目录互斥，上传异常时先回查。
- WorkBuddy 客户端需具备所需权限及在线表追加、完整读取和原始文件操作能力。脚本只检查本地输入、生成差量。没有服务端分布式锁。不能安全追加时保留待办，不覆盖共享文件。无需其他共享台账或外部数据库。
- legacy 只读对账，pool 共享适用的列表遍历，next 分别记录栏目断点，collab 复核任务和目录。详见[批次与协作说明](src/low-altitude-policy/references/batch.md)第五节。
- 负责人可以说“初始化本团队唯一政策任务总表，以本机为负责人，保留所有草稿，先列待分配项”。成员可以说“读取政策任务总表，首次登记本机，然后续做我已领取的任务，按优先级领取分给我的任务，复用原件、补取缺失和更新、归档并在总表提交，等负责人评判”。预先说明实际位置和唯一成员代号。

## 1.2.0 批量调研与团队归档

- 新的批量任务先检查现有范围，持续补查栏目和附件。旧任务结束后用新任务接续，保留原目录。进行中的任务不要并行改写同一份结果或切换本机安装。
- 在 WorkBuddy 本地任务选用目标模式，给出地区、日期和交付标准。执行者必须核对任务归属、实际分页、候选去向和原件，不得用总数代替证据。疑似错配直接回到待办，受限项单列。软件只校验可计算的记录，内容及效力需要独立判断。
- 需要团队归档时在请求中指定团队空间及其下的文件夹。资料库实际读写依赖当前 WorkBuddy 客户端及成员权限。仅归档经确认的公开政策原件与附件，按发文层级及地区分目录，先查重、后上传、再核实。无法读取远端原件时保留待核状态。团队名称、绑定及业务资料不进入发布包。
- [批次命令、续查和团队回执规范](src/low-altitude-policy/references/batch.md)涵盖 plan、fork、replay、next、hash、team 和 audit --strict。回归测试全部采用虚构样例。

## 目录结构

```
low-altitude-policy/
├── dist/                    # 发行文件目录
│   ├── install-*.py         # 各版本安装器
│   └── low-altitude-policy-*.zip  # 技能包
├── src/low-altitude-policy/
│   ├── SKILL.md             # 技能入口说明
│   ├── references/          # 参考文档
│   │   ├── batch.md         # 批次与协作说明
│   │   ├── evidence.md      # 核验要点
│   │   ├── metrics.md       # 政策检索质量指标
│   │   ├── qa.md            # 质量测试
│   │   ├── recheck.md       # 政策复验与离线自检
│   │   ├── regions-zj.md    # 浙江省分地区检索
│   │   ├── rules.md         # 政策检索过程检查
│   │   ├── search.md        # 按主题选词
│   │   ├── sources.md       # 候选入口
│   │   └── updates.md       # 版本管理说明
│   ├── scripts/             # 核心脚本
│   │   ├── air_policy_extract.py  # 政策提取
│   │   ├── batch.py         # 批次处理
│   │   ├── legacy_audit.py  # 旧批次审计
│   │   ├── update_skill.py  # 技能更新
│   │   └── zj_cases.py      # 浙江案例
│   └── templates/           # 模板
│       └── brief.md         # 政策简报模板
├── tests/                   # 测试用例
└── tools/                   # 发布工具
    ├── PUBLISH.md           # 双平台发布说明
    ├── publish.py           # 发布脚本
    └── release.py           # 发布构建
```

## 参考文档

- [批次与协作说明](src/low-altitude-policy/references/batch.md)
- [核验要点](src/low-altitude-policy/references/evidence.md)
- [政策检索质量指标](src/low-altitude-policy/references/metrics.md)
- [质量测试](src/low-altitude-policy/references/qa.md)
- [政策复验与离线自检](src/low-altitude-policy/references/recheck.md)

## 测试

项目包含完整的测试套件，覆盖：

- 自动化协作
- 批次命令行
- 团队管理
- 断点续查
- 证据验证
- 身份识别
- 异常处理
- 发布流程

运行测试：

```bash
python -I -B -m unittest discover -s tests
```

## 维护发行版

请按[双平台发布](tools/PUBLISH.md)构建、测试、同步并回读公开文件。只发布经核查的源码和发行文件。两个平台上的同版安装器应逐字节一致，同版 ZIP 也应逐字节一致。公开版使用虚构测试样例，历史复验清单由使用者在本地提供。请勿分发个人安装目录、备份或工作资料。

## 许可证

本项目仅供学习和研究使用。请参阅仓库中的 [LICENSE](LICENSE)。
