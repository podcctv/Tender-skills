# GitHub 版本管理

只在用户要求管理本技能版本时操作。默认个人技能目录为 `~/.workbuddy/skills/low-altitude-policy`。只处理此目录。若存在多个安装位置，先确定哪一份正在使用。项目级目录、软件分身或非标准路径不可当成默认目录覆盖。

## 操作

使用 Python 3.10 或更高版本。脚本仅依赖标准库。把下列命令中的脚本路径换为本机的绝对路径，工作目录选择技能目录以外的用户工作文件夹。Windows 已有 python 可正常运行时也可直接使用 python。

```text
python -I -B "<技能目录>/scripts/update_skill.py" check
python -I -B "<技能目录>/scripts/update_skill.py" update
python -I -B "<技能目录>/scripts/update_skill.py" status
python -I -B "<技能目录>/scripts/update_skill.py" rollback
python -I -B "<技能目录>/scripts/update_skill.py" recover
```

- 查询可用版本用 check。仅比较本机版本和远端清单，不安装。
- 用户要求更新时用 update。无需账户，不提交资料，仅向固定 GitHub 公开地址发起 GET 请求。工具从 `podcctv/Tender-skills` 的 `workbuddy-low-altitude-policy` 分支读取 `workbuddy/low-altitude-policy/release.json` 和指定版本 ZIP。不要从搜索引擎或第三方加速站下载。用户提供独立可信的包摘要时，增加 `--sha256 <64位摘要>` 以限定目标。
- 回报当前版本用 status。这个命令不联网，核对本地受管文件及离线自检。首次安装或升级成功后重新运行 status，报告新旧版本、自检结果和备份路径。提醒新建任务加载新版，未显示时重启 WorkBuddy 并检查已安装列表。
- 只有明确要求回退时才用 rollback。从最近一次本机备份恢复受管文件，同时保留当前私人资料。回退到早期不带更新器的版本后，后续升级需再次使用首次安装指令。
- 确认更新发生中断且提示有中断记录时执行 recover。若安装目录仍在，先验证现有目录。若原目录尚未换回，从中断记录恢复旧目录。文件占用时退出相关占用进程后再由用户重试，禁止强制结束无关进程。

## 保护措施与边界

备份放在 `~/.workbuddy/skill-backups/low-altitude-policy/`。清单一致性和 SHA-256 用于发现下载损坏或错版，默认信任指定 GitHub 发布者。仅采用 HTTPS，不关闭证书检查。禁止索要密码、令牌或 SSH 密钥。联网受限时保留旧版，使用可信离线包可运行 `update --archive "<包路径>" --sha256 "<独立核实的摘要>"`。

脚本拒绝路径链接、未知发布文件、受管文件本地改动及无意降级。本地资料保留在原用户电脑。工作目录、抓取记录、私有清单、联系人、凭据和用户备注不属于发布内容。不要把已安装的目录重新打包分发或同步到公开仓库。对于冲突与失败，原样报告原因，不声称安装成功。
