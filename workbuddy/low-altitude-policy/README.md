# 低空经济政策采集与核验 · WorkBuddy

此分支用于分发 WorkBuddy 技能 `low-altitude-policy`。支持政策检索、原文与附件核查、版本追溯、政策关系、资金批次及项目阶段整理。联网检索和文档读取需要当前 WorkBuddy 具备相应能力。更新器只下载技能，日常政策查询不触发软件更新。

[版本清单](release.json) · [下载 1.0.1 技能包](dist/low-altitude-policy-1.0.1.zip) · [查看更新器源码](src/low-altitude-policy/scripts/update_skill.py)

## 首次安装或从 1.0.0 升级

在 WorkBuddy 新建本地任务，切换到技能目录以外的工作文件夹，复制以下文字。电脑需要 Python 3.10 或以上版本，可使用 Windows 的 py -3 或 macOS 的 python3。无需 Git、GitHub 账号或第三方 Python 依赖。

```text
请帮我安装或更新 WorkBuddy 个人技能 low-altitude-policy。
将下方公开的安装脚本按原始字节下载到独立临时目录。
https://raw.githubusercontent.com/podcctv/Tender-skills/workbuddy-low-altitude-policy/workbuddy/low-altitude-policy/dist/install-1.0.1.py
独立计算文件的 SHA-256，必须等于
d9e7ff33f251f5d536eea4820b51d49c52b09f40bcdf30a00466a9d80ba46499
校验成功后用 Python 3.10+ 执行 python -I -B "<安装脚本绝对路径>" update。
然后用安装目录中 scripts/update_skill.py 执行 status。报告新旧版本、备份位置和自检结果。
如下载、权限、校验或自检失败，请保留原版并报告原因。
不要上传任何本地数据，不要索要凭据，不要跳过证书校验，不要另行覆盖目录。
```

安装目录为 `~/.workbuddy/skills/low-altitude-policy`。完成后新建任务，检查技能已启用。若界面未刷新，重新打开 WorkBuddy。纯新装也可将发行 ZIP 导入“技能 → 添加技能 → 上传技能”。从旧版升级优先使用上面的指令，避免手动替换时丢失本地资料。

## 后续更新

> 请更新 low-altitude-policy 技能本身。使用已安装的 scripts/update_skill.py 执行 update，再执行 status。只更新技能，保留本地案例与工作资料。报告版本、备份和离线自检结果。

- 只看是否有新版本用 `check`。更新按需触发，不在后台常驻。
- 仅检查本机安装用 `status`。本地资料位于技能目录外时保持原位，目录内的额外文件会在切换时保留。自改的受管文件会阻止覆盖。
- 确认需要回退用 `rollback`。备份保存在 `~/.workbuddy/skill-backups/low-altitude-policy/`。中断恢复用 `recover`。完整用法见[版本管理说明](src/low-altitude-policy/references/updates.md)。
- 公共版包含虚构测试和公开网站入口。历史复验清单由使用者在本地提供。请勿对外分发本地安装目录或备份。
- 安装器通过 HTTPS 获取公开发行清单，核对包大小、SHA-256、文件集合、逐文件摘要及版本，安装前后执行离线自检。默认信任本仓库发布者。需要限定目标时加 `--sha256` 并指定从可信渠道取得的包摘要。校验摘要不等同于第三方发布签名。

## 维护发行版

仅从此分支的公开源码构建。不得把本地已安装的目录复制进仓库。按发布清单逐项检查可公开性，并在同一次提交更新源码、发行清单和版本化文件。

1. 在 `src/low-altitude-policy/SKILL.md` 递增三段版本号。保持技能名及已有文件清单兼容。变更发行文件集合或更新器协议时先规划兼容迁移，旧更新器会拒绝范围外文件。
2. 在本 README 所在目录执行 `python -I -B tools/release.py`，再运行 `python -I -B tests/test_update.py -v`。同名发行包禁止变更内容。
3. 检查公开差异及包内目录，核对版本、脚本摘要和 ZIP 摘要。保留旧版发行文件。向 `workbuddy-low-altitude-policy` 分支提交。更新公开说明中的当前链接和安装脚本校验值。
4. 从公开端点回读 release.json、安装器和 ZIP，确认与本地摘要一致。通知使用者执行后续更新指令。客户端更新不要求访问其他分支。
