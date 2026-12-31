## 浏览器单件取证

适用于已获准、公开、无需登录且可在正常浏览器内打开的政府正文页及其同源附件。先按原批次和团队索引查重。历史发送票、归档冲突和负责人审批继续走原流程。不得借此重传或绕过限制。附件获取、栏目覆盖、公开归档、效力核查分别判断。

### 离线演练

在独立私有目录中使用生效版 batch.py 的绝对路径，下文简写为 batch.py。每个输出目录须是新路径。

```text
python -B batch.py browser selftest
python -B batch.py browser demo --out 演练
python -B batch.py browser review 演练/清单.json --out 演练复核
python -B batch.py browser kit --out 单件工具
```

演练使用虚构页面和格式标记样本，禁止导入正式批次。预期 4 个候选、3 次回读、1 个通过字节核对、2 个异常链接、1 个未尝试，另有 1 项待现场核。自检及工具生成均不联网，不会自动启动或登录浏览器。

### 现场选择与回读

1. 在授权浏览器打开正式正文页并等待渲染稳定。至少确认发文机关、标题、附件角色、来源及读取权限。若出现明确访问限制、验证码、登录、付费、禁止采集或浏览器也返回拒绝，停止该件并记录。仅当公开页面允许正常访问、直接请求因缺少普通浏览器上下文失败时，才可按下述方式在正常会话单件核实。禁止复制 Cookie、凭据、请求头、访问令牌、网络日志或绕过网站限制。
2. `单件工具/browser.js` 是一个异步函数，交给获授权的页面执行工具。无参数只查看当前已加载的可见 DOM，不点链接。可识别普通下载链接、iframe、embed、object，以及 viewer.html 和 pdfviewer.html 单一 file 或 url 参数指向的实际文件。仅递归已加载、同源且未跳转的 iframe。最多 4 层、32 个文档、4096 个元素、250 个候选。跨域、受限或未加载的入口须另核。页面无候选不能认定无附件。
3. 核对具体候选后，原样带回来源页、链接、入口，另给页面、类型、确认单件。每次只处理 1 件，重新扫描并匹配。仅发出 1 次正常同源 GET，禁跟随重定向、禁提交表单、禁遍历下载。不猜参数、不接收任意目标地址。范围为标准端口的 HTTPS 政务子域（gov.cn），少量公开文件名或标识参数。来源与链接必须已有公开依据。链接含个人信息或私有参数时不运行，不保存原始 URL。
4. 以下是 Python Playwright 适配示例。page 代表已获授权的正常页面，private 代表全新私有目录，chosen 代表依据实际附件标识选出的候选字典，不能默认选第一条。现有 WorkBuddy 浏览器工具支持相同操作时直接用现有工具，无需额外安装。没有可用接口时保留待核，禁止自行开启调试端口或连接其他会话。

```python
from pathlib import Path
import json

js = Path("单件工具/browser.js").read_text(encoding="utf-8")
listing = page.evaluate(js)
# 先查看 listing["候选"] 并核实 chosen，确认是本次授权范围内的那一件。
assert chosen in listing["候选"]
choice = dict(chosen, 页面=listing["页面"], 类型="pdf", 确认单件=True, 直连HTTP=None)
downloads = []
receive = downloads.append
page.on("download", receive)
try:
    capture = page.evaluate(js, choice)
    if capture["回读"][0]["结果"] == "待本地回读" and not downloads:
        # 创建下载后，等待实际浏览器事件。下载被阻止时仍保留清单。
        for _ in range(100):
            page.wait_for_timeout(100)
            if downloads:
                break
finally:
    page.remove_listener("download", receive)
private = Path(private)
private.mkdir(exist_ok=False)
with (private / "清单.json").open("x", encoding="utf-8") as f:
    json.dump(capture, f, ensure_ascii=False, indent=2)
row = capture["回读"][0]
if row["结果"] == "待本地回读":
    name = row["摘要值"] + "." + row["类型"]
    assert row["路径"] == "evidence/" + name and len(row["摘要值"]) == 64
    assert all(c in "0123456789abcdef" for c in row["摘要值"]) and row["类型"] == choice["类型"]
    assert len(downloads) == 1 and downloads[0].suggested_filename == name
    (private / "evidence").mkdir()
    downloads[0].save_as(private / "evidence" / name)
```

仅在有同一公开目标的独立直连记录时，用实测整数 403 或 200 填写直连HTTP，缺证填 null。单独保留脱敏的直连时间、方式与结果。浏览器响应由脚本实测。即使直连 403、浏览器 200，也不能据此认定同一版本或附件完整。浏览器下载目录或工具不能回读文件时，保存失败事实，禁止直接补写通过。不得把下载文件自动打开或执行。

5. 在清单所在私有目录执行 `python -B batch.py browser review 清单.json --out 本次核对`。清单为脚本返回的完整对象。单份清单不超过 4 MiB。对同一页、同一候选快照，可把各次回读原样追加到副本的回读数组，保留每次原始记录，最多 500 次。文件按 `evidence/<小写SHA-256>.<类型>` 放在清单旁，不允许外部地址、链接文件或覆盖。不同时间、不同页面分别保存。
6. 阅读 `本次核对/浏览器核对.json` 的逐次记录、待核链接、未取候选和汇总。命令成功只代表生成核对结果。失败记录按现有异常流程登记脱敏原因、当前动作、入口和下一步，异常原件及敏感信息只留私有目录。同一清单中同址异版、同址异常并存时该链接暂不出件，重复成功按来源与链接去重，相同摘要只计一份实物。
7. 通过项在附件数组。路径相对原清单目录。确需转入正式批次时只复用已核字节，复制后复算摘要。另核真实机关、文号、附件序号、来源版本、定位、可读性、完整性与隐私，再按原规则登记。网页合页不拆成多个独立原件。含联系人等个人信息的材料留在本机，不上传。栏目核验还需其独立边界、处置与回读证据。

### 判断边界

- 单件上限 256 MiB，请求超时 120 秒。按流累计大小，约每 4 MiB 合成 Blob，避免保留所有小块或转为 Base64。WebCrypto 计算完整 SHA-256 仍需整件连续缓冲，浏览器和下载副本还会占用额外内存与磁盘。大文件须逐件执行，资源不足停取。只接受 HTTP 200、无 Content-Range、允许的 MIME 及非空完整读取。分块、声明长度、格式标记和下载文件摘要分别检查。超限、超时、网络错误、登录页、HTML 伪装 PDF 和 206 均不计成功，无自动重试。
- 支持 pdf、docx、xlsx、pptx、ofd、zip。PDF 检查文件头、对象和末尾标记。压缩容器只核对目录、必要入口及典型异常，不展开文件。不能由格式标记证明内容真实完整、无恶意或逐页可读。浏览器返回 SHA-256 与本地回读相符仅支持字节一致性。浏览器记录需另与现场核对。
- 不自动写总表、改批次、认定栏目完成、确认商机或归档。若需要持久记录多个版本，分批保留原始清单与时间，分开回读。发布包内本节随 batch.md 合并。
