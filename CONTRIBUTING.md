# 参与开发

请使用示例设备和模拟文档重现问题。提交前请检查暂存区，不要上传凭据、设备标识、个人目录、扫描件、打印任务或厂商驱动。

## 代码结构

- `HP_Printer_WiFi_V1_6_0.py` 是程序入口，负责 Windows WLAN、设备核对和网络恢复。`printer_setup.py` 管理本机设备配置。
- `printer_ui.py`、`ui_art.py` 提供主界面和矢量图形。
- `file_print.py`、`print_ui.py`、`page_preview.py` 和 `PrintWorker.cs` 提供文件转换、预览和打印。
- `scan_ui.py`、`scan_pdf.py` 和 `ScanWorker.cs` 处理采集、扫描预览和 PDF 输出。
- `toolbox.py`、`documents.py` 负责复印、证件排版、文档处理界面和 PDF 输出。`preferences.py` 管理打印预设与可选的本地记录。
- `device_status.py` 和 `device_ui.py` 查询队列及耗材。请在访问耗材接口前验证目标设备身份。

## 离线检查

按 README 安装依赖，在 Windows 桌面会话下运行下列命令。测试使用模拟设备，首次运行先编译工作组件。

```powershell
.\.venv\Scripts\python.exe build_print.py
.\.venv\Scripts\python.exe -m unittest -q
.\.venv\Scripts\python.exe HP_Printer_WiFi_V1_6_0.py --check-ui
.\.venv\Scripts\python.exe build_versioned.py HP_Printer_WiFi_V1_6_0.py --check
git diff --cached --check
```

扩展机型时请分别验证打印驱动能力、扫描来源、耗材响应和直连接口。请保留设备身份检查，并为网络失败和用户取消补充测试。只在获授权的硬件上做实机验证。

发起 Pull Request 时请写明用途、改动和测试环境。请确认有权提交代码，并同意按本项目 [AGPL-3.0-only](LICENSE) 许可提供贡献。

## 维护者发布流程

普通克隆和 ZIP 构建只生成本地 EXE。自动发布只对官方仓库中已明确启用的维护者工作副本生效。本地开关是 Git 目录下的 `labprinter-auto-publish` 文件，内容为仓库所有者和项目名。移除该文件即可关闭。开关不提交到 Git。

在维护者副本中，先检查所有改动和演示截图，单独暂存新增源码。同步入口、帮助、版本信息和 README 下载链接的版本号。构建脚本会纳入已跟踪文件的修改及新版入口和帮助文件。版本号高于上次同步的 main 时，脚本会核对远端、公开版配置、文件清单、打包内容和源码，测试源码快照并执行 EXE 自检，再提交和推送。

源码推送后，脚本使用本机 Git 的 GitHub 登录身份，在同一提交上创建版本草稿，只上传开源目录 `dist` 中该版本的 EXE。GitHub 返回的文件名、大小和 SHA-256 全部吻合后，脚本才会公开 Release 并设为最新版。不会把 EXE 提交到 Git 历史。

发布中断时会保留本地待发布标记。检查网络、发布权限和同名草稿后，在干净且已同步的维护者目录中重新构建即可重试。遇到不同提交的同名标签、内容不一致的附件或非自动创建的草稿，先人工核对。脚本不会删除已有附件或强制覆盖标签。
