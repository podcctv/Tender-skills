# 低空经济政策采集与核验 · WorkBuddy

`low-altitude-policy` 帮你从区县向上追查低空经济、无人机和政务航空政策。它会列出正式原文、附件、适用条件和仍缺的证据，把规划指标、资金下达与实际采购分开记录。批量调研可以分区协作、从断点续查，最后由负责人验收。

## 安装或从旧版迁移

### 1.4.0 单机试用与多人协作

- 在原初始化设备上保留同一负责人身份，只建一个每 30 分钟运行的本地计划。发给自己即可采集。采集权限止于提交，验收需要负责人明确决定。单机不创建收件目录或第二个账号。
- 多人启用后，其他成员只采集，回写请求由负责人原设备在同一张表逐条确认。负责人设备离线时请求等候。需要客户端支持可靠的投递来源、原始文件回读、在线 CSV 范围写入和本地调度。详见[自动协作第六节](src/low-altitude-policy/references/batch.md#六首次接入与每-30-分钟自动协作)。实际调度、联网与上传依赖 WorkBuddy 提供的工具和权限。
- 如国内发行源尚未同步，用本仓库同一可信提交中的 [ZIP](dist/low-altitude-policy-1.4.0.zip)、[安装器](dist/install-1.4.0.py) 和 [版本清单](release.json)。在安装目录外分别核对安装器和 ZIP 的 SHA-256 与清单的 updater_sha256、sha256 一致，再执行 `python -I -B install-1.4.0.py update --archive low-altitude-policy-1.4.0.zip --sha256 <清单中的完整包摘要>`。不得改写或复制个人状态库。清单及文件若不同版则停止。以下 Gitee 提示词仅在对应文件均已同步后适用。

### Gitee 分发

**从 1.3.1 起，自动版本检查只使用 Gitee。** 旧版更新器仍连接旧地址。首次安装、从 1.3.0 或更早版本迁移、回退至旧版后重新升级，都请用下面的新安装器。先结束正在运行的政策任务，避免切换版本时写入同一目录。

在 WorkBuddy 新建本地任务，选择技能目录以外的工作文件夹，复制下方整段提示词。电脑需有 Python 3.10 或更高版本，无需安装第三方依赖或登录 Gitee。

<!-- release:start -->
[下载 1.4.0 技能包](https://gitee.com/Flanker/low-altitude-policy/raw/main/dist/low-altitude-policy-1.4.0.zip) · [版本清单](https://gitee.com/Flanker/low-altitude-policy/raw/main/release.json) · [更新器源码](src/low-altitude-policy/scripts/update_skill.py)

```text
请为当前用户安装或升级 WorkBuddy 个人技能 low-altitude-policy 到 1.4.0。
只从 Gitee 获取安装器和技能包。不要运行旧版更新器，不要上传本地数据或索取凭据。

1. 在技能目录外新建临时目录，通过 HTTPS GET 读取
https://gitee.com/api/v5/repos/Flanker/low-altitude-policy/contents/dist/install-1.4.0.py?ref=main
确认响应是文件，path 为 dist/install-1.4.0.py，encoding 为 base64。
严格解码 content，核对字节数与 size 一致，按原始字节保存为 install-1.4.0.py。
仅在接口连接失败或服务不可用时，才改用同一文件的 Raw 地址
https://gitee.com/Flanker/low-altitude-policy/raw/main/dist/install-1.4.0.py
只允许 Raw 地址一次 HTTPS 302 跳转到 raw.giteeusercontent.com，路径不变且查询参数仅含 signature。
全程校验证书，不输出签名链接。

2. 计算安装器文件的 SHA-256，必须等于
bf132085d9d94abaad8a65352a4e8be558efb18040e04dfc88e0915be822a61b
校验通过后，在临时目录用 Python 3.10+ 执行以下命令，限定技能包的 SHA-256。
python -I -B install-1.4.0.py update --sha256 2a8b4f10aeab0d6b7df531816780e9f147815072cd4a1d86c63a4721844a5cef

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

## 维护发行版

请按[双平台发布](tools/PUBLISH.md)构建、测试、同步并回读公开文件。只发布经核查的源码和发行文件。两个平台上的同版安装器应逐字节一致，同版 ZIP 也应逐字节一致。公开版使用虚构测试样例，历史复验清单由使用者在本地提供。请勿分发个人安装目录、备份或工作资料。
