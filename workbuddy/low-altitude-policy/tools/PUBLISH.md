# 同时发布到 Gitee 和 GitHub

维护者只在 `podcctv/Tender-skills` 的 `workbuddy-low-altitude-policy` 分支修改 `workbuddy/low-altitude-policy/`。Gitee 的 `Flanker/low-altitude-policy` 使用独立的 `main` 历史，根目录内容与前述子目录完全一致。Gitee 端不应单独编辑文件。用户安装、检查与更新只访问 Gitee，仓库首页有可复制的 WorkBuddy 安装提示词。

## 发布一次

使用 Python 3.10 以上版本和 Git。两个 HTTPS 仓库均需推送权限。使用系统的 Git 凭据管理器登录，不要把密码或令牌写入脚本、远程地址或版本库。源仓库的 origin 应为 `https://github.com/podcctv/Tender-skills.git`。

在上述 GitHub 分支的 `workbuddy/low-altitude-policy` 目录运行以下命令。Windows 可以使用 `py -3` 替代 `python`。

```console
python -I -B -X utf8 tools/publish.py --auto-patch --publish
```

- 去掉 `--publish` 只在本机生成发行文件、更新 README 并执行测试，不创建提交或推送。
- 修改已跟踪的 `src/` 文件后，`--auto-patch` 会在版本号尚未调整时递增最后一位。要发布更大的版本，请先手动修改 `src/low-altitude-policy/SKILL.md` 的三段版本号。仅变更说明、测试或发布工具时无需递增技能版本。不要改写已发布的同名文件。
- 开始时请保持暂存区为空。新增测试文件等需先核查、单独提交到本地。只自动加入新版 ZIP、安装器和已跟踪文件的变更。不要放入个人案例、备份、工作台账、凭据或原始政策资料。变更包内文件名或更新协议时，先评估旧安装器能否升级。
- 脚本构建一次，自动替换首页发行区的版本号和两项摘要，运行离线测试，检查待提交文件，然后在本地创建提交。不会推送其他项目或分支，不会向 Gitee 传入整个投标仓库的历史。

## 校验与重试

脚本会对两边需要更新的分支试推，随后先推送国内分发仓库，再推送上游分支。两边依次提交，无法跨平台原子提交。分支回读必须对应预期提交，Gitee 根目录必须对应同一份源码树。最后通过公开接口验证 Gitee 的版本清单、安装脚本和 ZIP 摘要。

若发布中断，保留当前本地分支和提交，原样重新执行即可补齐未完成的一侧。两端内容相同时不会再创建重复提交。若 Gitee 出现独立改动或上游已有新提交，先检查差异，保留双方已有工作再整合。不要强推。若仅公开下载检查失败，先检查平台审核、网络或缓存，再复查同一版本，无需重新发版。
