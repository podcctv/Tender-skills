# Gitee 版本管理

每次独立的政策任务先运行一次 preflight。单独的版本管理请求仅执行指定动作。默认个人技能目录为 `~/.workbuddy/skills/low-altitude-policy`。只处理此目录。若存在多个安装位置，先确定哪一份正在使用。项目级目录、软件分身或非标准路径不可当成默认目录覆盖。

从 1.3.1 起，技能只从 [Gitee 发布仓库](https://gitee.com/Flanker/low-altitude-policy) 检查版本和下载更新。首次安装、从 1.3.0 或更早版本迁移，或回退到这些旧版本后重新升级时，请按该仓库首页的安装说明，在技能目录外使用经校验的新版安装器。旧版更新器仍使用旧地址，请勿调用它联网升级。

## 操作

使用 Python 3.10 或更高版本。脚本仅依赖标准库。把下列命令中的脚本路径换为本机的绝对路径，工作目录选择技能目录以外的用户工作文件夹。Windows 已有 python 可正常运行时也可直接使用 python。

```text
python -I -B "<技能目录>/scripts/update_skill.py" preflight
python -I -B "<技能目录>/scripts/update_skill.py" preflight --offline
python -I -B "<技能目录>/scripts/update_skill.py" check
python -I -B "<技能目录>/scripts/update_skill.py" update
python -I -B "<技能目录>/scripts/update_skill.py" status
python -I -B "<技能目录>/scripts/update_skill.py" rollback
python -I -B "<技能目录>/scripts/update_skill.py" recover
```

- 联网任务用 preflight。向 Gitee 查询发行清单，只有更高版本才下载 ZIP。先检查包、文件与版本，在临时目录自检，备份切换并再次自检。输出的 instructions 是安装目录中已核验的业务正文，不含更新入口。同一次任务按照该正文继续，按需重读引用资料。更新器不在后台常驻。
- 明确离线、仅用本地或跳过本次更新时用 preflight --offline。命令不联网。只做离线自检时不得创建采集批次。
- 状态 current 表示与远端一致，local_newer 表示保留较高的本机版本，updated 表示自动升级完成，offline 表示本次跳过联网，unavailable 表示两处下载入口均不可用，held 表示尊重回退选择。仅在成功返回业务正文时继续。摘要、目录、文件、自检或中断记录异常须停止并报告。
- 查询可用版本用 check。仅比较本机版本和远端清单，不安装。
- 用户要求更新时用 update。更新器先通过 `gitee.com` 的公开 Contents API 读取文件，网络故障时改用同仓库的 Raw 地址。Raw 只接受一次到 `raw.giteeusercontent.com` 同路径的官方签名跳转。两种方式均使用 HTTPS GET，只读取 `Flanker/low-altitude-policy` 仓库 `main` 分支根目录的 `release.json` 和 `dist/low-altitude-policy-<版本号>.zip`。无需账户，不提交资料，不使用第三方代理或其他下载源。用户提供独立可信的包摘要时，增加 `--sha256 <64位摘要>` 以限定目标。
- 回报当前版本用 status。这个命令不联网，核对本地受管文件及离线自检。首次安装或手动升级成功后重新运行 status，报告新旧版本、自检结果和备份路径。首次启用自动检查需新建任务加载入口，未显示时重启 WorkBuddy 并检查已安装列表。
- 只有明确要求回退时才用 rollback。从最近一次本机备份恢复受管文件，同时保留当前私人资料。回退后自动检查跳过刚撤下的版本及更早版本，直到发布更高版本或主动执行 update。回退至 1.0.1 后恢复手动更新，回退至 1.0.0 后需再次使用首次安装指令。
- 确认更新发生中断且提示有中断记录时执行 recover。若安装目录仍在，先验证现有目录。若原目录尚未换回，从中断记录恢复旧目录。文件占用时退出相关占用进程后再由用户重试，禁止强制结束无关进程。

## 保护措施与边界

备份放在 `~/.workbuddy/skill-backups/low-altitude-policy/`。清单一致性和 SHA-256 用于发现下载损坏或错版，默认信任指定 Gitee 发布者。仅采用 HTTPS，不关闭证书检查。禁止索要密码、令牌或 SSH 密钥。联网受限时保留旧版，使用已从该 Gitee 仓库取得的离线包可运行 `update --archive "<包路径>" --sha256 "<独立核实的摘要>"`。

脚本拒绝路径链接、未知发布文件、受管文件本地改动及无意降级。本地资料保留在原用户电脑。工作目录、抓取记录、私有清单、联系人、凭据和用户备注不属于发布内容。不要把已安装的目录重新打包分发或同步到公开仓库。对于冲突与失败，原样报告原因，不声称安装成功。
