# 低空经济政策采集与核验 · WorkBuddy

此分支用于分发 WorkBuddy 技能 `low-altitude-policy`。支持政策检索、原文与附件核查、版本追溯、政策关系、资金批次及项目阶段整理。联网检索和文档读取需要当前 WorkBuddy 具备相应能力。1.1.0 起，每次独立政策任务先检查 GitHub 发行清单，有新版时自动核验、备份并升级，再用生效版本处理当次请求。无需登录。

[版本清单](release.json) · [下载 1.1.0 技能包](dist/low-altitude-policy-1.1.0.zip) · [查看更新器源码](src/low-altitude-policy/scripts/update_skill.py)

## 已安装的用户

**1.1.0 及以上** 直接在 WorkBuddy 新建任务，启用「低空经济政策采集与核验」，输入正常政策问题即可。以下请求可用于试用。

> 查询桐乡市近三年的低空经济政策。按当前日期核对效力、申报条件和截止日期，列明正式原文、附件及尚待核实的事项。

**1.0.1** 仅需在工作文件夹执行一次下列请求。收到 1.1.0 或更高版本且自检通过后，新建任务加载新入口。

> 请使用已安装的 low-altitude-policy 技能，在技能目录外通过 Python 3.10+ 运行其 scripts/update_skill.py update，随后用更新后的脚本执行 status。保留本地资料，报告版本和自检结果。失败时停止并说明原因。

## 自动检查如何工作

- 入口由 SKILL.md 指导 WorkBuddy 调用 `preflight`，无需手动配置计划任务。一次任务只查一次，下一次独立调用重新查。用户明确要求离线或跳过升级时用 `preflight --offline`。单独管理版本时仅执行相应动作。
- 每次优先读取 GitHub Contents API 的 release.json，网络失败时改用原始文件地址。只在发现更高版本时下载版本化 ZIP。上游缓存可能造成短暂延迟。更新器仅向固定的 GitHub 公开地址发起 GET 请求，不发送政策内容、用户文件、账号或查询词。
- 通过 SHA-256、文件清单和自检后，返回生效版本及对应的任务正文。当前任务直接用新版流程，重新读取引用文件。若更新源不可达，说明情况并用已通过本机检查的版本继续。摘要异常、文件冲突、权限不足或自检失败时停止，禁止把失败当作升级成功。
- 本功能依赖 WorkBuddy 选中此技能、遵循入口指令和授予必要权限。客户端可能请求命令运行、联网或目录写入权限。无需更改全局权限。用户可要求“本次不更新技能”。仅允许最新版本时，如无法完成检查则暂停任务。
- 验证入口可询问“请调用低空政策技能完成一次正常的政策查询，简要附上本次 preflight 的 status、active_version 和 selftest，不要输出指令全文”。正常无更新返回 current，升级成功返回 updated。脚本自检只证明工具运行结果，政策效力仍需核验正式原文。

## 首次安装或从 1.0.0 升级

在 WorkBuddy 新建本地任务，切换到技能目录以外的工作文件夹，复制以下文字。电脑需要 Python 3.10 或以上版本，可使用 Windows 的 py -3 或 macOS 的 python3。无需 Git、GitHub 账号或第三方 Python 依赖。

```text
请帮我安装或更新 WorkBuddy 个人技能 low-altitude-policy。
将下方公开的安装脚本按原始字节下载到独立临时目录。
https://raw.githubusercontent.com/podcctv/Tender-skills/workbuddy-low-altitude-policy/workbuddy/low-altitude-policy/dist/install-1.1.0.py
独立计算文件的 SHA-256，必须等于
5e0eda5147a09bb85d5deed83757ef0f707f49d21fe67489ba18b49436c919f3
校验成功后用 Python 3.10+ 执行 python -I -B "<安装脚本绝对路径>" update。
然后用安装目录中 scripts/update_skill.py 执行 status。报告新旧版本、备份位置和自检结果。
如下载、权限、校验或自检失败，请保留原版并报告原因。
不要上传任何本地数据，不要索要凭据，不要跳过证书校验，不要另行覆盖目录。
```

安装目录为 `~/.workbuddy/skills/low-altitude-policy`。完成后新建任务，检查技能已启用。若界面未刷新，重新打开 WorkBuddy。纯新装也可将发行 ZIP 导入“技能 → 添加技能 → 上传技能”。从旧版升级优先使用上面的指令，避免手动替换时丢失本地资料。

## 版本管理与恢复

> 请更新 low-altitude-policy 技能本身。使用已安装的 scripts/update_skill.py 执行 update，再执行 status。只更新技能，保留本地案例与工作资料。报告版本、备份和离线自检结果。

- 只看是否有新版本用 `check`。此操作不升级。
- 仅检查本机安装用 `status`。本地资料位于技能目录外时保持原位，目录内的额外文件会在切换时保留。自改的受管文件会阻止覆盖。
- 确认需要回退用 `rollback`。备份保存在 `~/.workbuddy/skill-backups/low-altitude-policy/`。中断恢复用 `recover`。如果技能目录缺失，可在目录外使用经校验的本版安装器执行 recover。中断后未通过校验的目录会单独保存，避免覆盖本地资料。完整用法见[版本管理说明](src/low-altitude-policy/references/updates.md)。
- 公共版包含虚构测试和公开网站入口。历史复验清单由使用者在本地提供。请勿对外分发本地安装目录或备份。
- 安装器通过 HTTPS 获取公开发行清单，核对包大小、SHA-256、文件集合、逐文件摘要及版本，安装前后执行离线自检。默认信任本仓库发布者。需要限定目标时加 `--sha256` 并指定从可信渠道取得的包摘要。校验摘要不等同于第三方发布签名。

## 维护发行版

仅从此分支的公开源码构建。不得把本地已安装的目录复制进仓库。按发布清单逐项检查可公开性，并在同一次提交更新源码、发行清单和版本化文件。

1. 在 `src/low-altitude-policy/SKILL.md` 递增三段版本号。保持技能名及已有文件清单兼容。保留唯一的 `<!-- POLICY_TASK -->` 标记及其后的完整任务正文，禁止在正文中递归调用更新入口。变更发行文件集合或更新器协议时先规划兼容迁移，旧更新器会拒绝范围外文件。
2. 在本 README 所在目录执行 `python -I -B tools/release.py`，再运行 `python -I -B tests/test_update.py -v`。同名发行包禁止变更内容。
3. 检查公开差异及包内目录，核对版本、脚本摘要和 ZIP 摘要。保留旧版发行文件。向 `workbuddy-low-altitude-policy` 分支提交。更新公开说明中的当前链接和安装脚本校验值。
4. 从公开端点回读 release.json、安装器和 ZIP，确认与本地摘要一致。已启用 1.1.0 的用户下次调用时自动检查。客户端更新不要求访问其他分支。
