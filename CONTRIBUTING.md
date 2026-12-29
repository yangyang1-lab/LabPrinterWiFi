# 参与开发

请使用示例设备和模拟文档重现问题。提交前请检查暂存区，不要上传凭据、设备标识、个人目录、扫描件、打印任务或厂商驱动。

## 代码结构

- `HP_Printer_WiFi_V1_5_2.py` 是程序入口，负责 Windows WLAN、设备核对和网络恢复。`printer_setup.py` 管理本机设备配置。
- `printer_ui.py`、`ui_art.py` 提供主界面和矢量图形。
- `file_print.py`、`print_ui.py`、`page_preview.py` 和 `PrintWorker.cs` 提供文件转换、预览和打印。
- `scan_ui.py`、`scan_pdf.py` 和 `ScanWorker.cs` 处理采集、扫描预览和 PDF 输出。
- `device_status.py` 和 `device_ui.py` 查询队列及耗材。请在访问耗材接口前验证目标设备身份。

## 离线检查

按 README 安装依赖，在 Windows 桌面会话下运行下列命令。测试使用模拟设备，首次运行先编译工作组件。

```powershell
.\.venv\Scripts\python.exe build_print.py
.\.venv\Scripts\python.exe -m unittest -q
.\.venv\Scripts\python.exe HP_Printer_WiFi_V1_5_2.py --check-ui
.\.venv\Scripts\python.exe build_versioned.py HP_Printer_WiFi_V1_5_2.py --check
git diff --cached --check
```

扩展机型时请分别验证打印驱动能力、扫描来源、耗材响应和直连接口。请保留设备身份检查，并为网络失败和用户取消补充测试。只在获授权的硬件上做实机验证。

发起 Pull Request 时请写明用途、改动和测试环境。请确认有权提交代码，并同意按本项目 [AGPL-3.0-only](LICENSE) 许可提供贡献。

## 维护者发布流程

普通克隆和 ZIP 构建只生成本地 EXE。自动发布只对官方仓库中已明确启用的维护者工作副本生效。本地开关是 Git 目录下的 `labprinter-auto-publish` 文件，内容为仓库所有者和项目名。移除该文件即可关闭。开关不提交到 Git。

在维护者副本中，先检查所有改动和演示截图，单独暂存新增源码。构建脚本会纳入已跟踪文件的修改及新版入口和帮助文件。版本号高于上次同步的 main 时，脚本会核对远端、公开版配置和文件清单，测试待提交的源码快照并执行 EXE 自检，再提交和推送。检查失败、网络异常或分支冲突时会停止，排查后可重新构建。不会强推或上传 EXE。
