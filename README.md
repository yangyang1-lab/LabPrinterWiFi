# LabPrinterWiFi · 实验室打印机助手

**Windows 10 / 11 x64 · HP Color LaserJet Pro MFP M477fdw · V1.5.3 · [AGPL-3.0-only](LICENSE)**

在电脑上选择文件、预览打印效果，或把一叠原稿扫描成一个 PDF。需要管理共享打印机时，还可以查看耗材、检查打印队列和切换打印机连接的 Wi-Fi。

**[下载 Windows x64 版 · LabPrinterWiFi_V1.5.3.exe](https://github.com/yangyang1-lab/LabPrinterWiFi/releases/download/V1.5.3/LabPrinterWiFi_V1.5.3.exe)**　[最新发布](https://github.com/yangyang1-lab/LabPrinterWiFi/releases/latest) · [历史版本](https://github.com/yangyang1-lab/LabPrinterWiFi/releases)

下载 EXE 后直接运行，无需安装 Python。请先安装适用的打印或扫描驱动。文件未签名，可在发布页核对 SHA-256。仅打印或扫描可跳过设备直连配置。

**新版提醒**　从 V1.5.3 起，发现新的正式版时，主窗口右下角「GitHub地址」旁会出现小红点。悬停查看版本号，点击红点打开最新发布页，点击文字仍可访问源码首页。更新由你手动下载和安装。

[打印机驱动分享信息](Printer_Driver.txt) · [使用说明](README_ZYY.txt) · [本地 HTML 帮助](LabPrinterWiFi_V1.5.3_Help.html) · [参与开发](CONTRIBUTING.md)

## 开发初衷

在我们实验室，有时只为打印一页纸，就得往打印机那边跑两趟。第一趟去换 Wi-Fi，第二趟才是去取打印好的文件。

实验室里有三个 Wi-Fi 网络。不同区域的同学连着不同的网络，却共用一台打印机。如果上一位同学用的是另一个网络，我们就得先走到打印机旁，在面板上把打印机切换到自己电脑所在的网络，再回到座位上发送打印任务。

那时，扫描文件也离不开 U 盘。明明只是想把几页纸质资料存到电脑上，却得先找个 U 盘插到打印机上，等扫描完成，再把 U 盘带回座位，将文件拷到电脑里。

实验室还建议大家尽量用黑白模式打印日常资料。可惜，上一份文件的打印设置没法保留下来。哪怕连续打印几份要求完全相同的文档，每打开一份，我们都得重新选择打印机、把颜色调成黑白，再设置单面或双面。

这些操作并不复杂，却总会打断手头的工作。于是，我们开发了 **LabPrinterWiFi**，让大家可以在电脑上切换打印机的 Wi-Fi，放好原稿后也能从电脑发起扫描，直接将 PDF 保存到本地。常用的打印设置只需保存一次，下次打印要求相同的文档，选好文件就能打印。

![主窗口的打印机网络、Wi-Fi 列表和连接设置示例](docs/images/full.png)

截图中的红点、网络和设备读数均为演示。仓库不提供任何实验室的 Wi-Fi 或设备登录信息。

## 日常使用

| 功能 | 操作 |
| --- | --- |
| 文件打印 | 选择 PDF、图片、Word、Excel 或 PowerPoint 文件。滚轮连续预览，切换颜色、方向和双面模式，按需保存打印偏好。 |
| 文件扫描 | 从自动进纸器或玻璃板采集原稿，根据示意图放纸。支持多页合并为本地 PDF。双面扫描取决于设备和驱动。 |
| 设备状态 | 查看当前 Windows 队列，配置并验证 M477 后查询碳粉、纸盒和告警。 |
| 网络管理 | 经 Wi-Fi Direct 查询或修改打印机连接的无线网络。提供关联诊断、临时 DHCP 和恢复流程。 |

| 打印预览 | 自动进纸器 | 设备状态 |
| --- | --- | --- |
| [![打印预览](docs/images/print.png)](docs/images/print.png) | [![扫描放纸方向](docs/images/adf.png)](docs/images/adf.png) | [![耗材和队列示例](docs/images/status.png)](docs/images/status.png) |

## 从源码运行

在 Windows 中先安装对应的打印或扫描驱动。驱动分享信息见 [Printer_Driver.txt](Printer_Driver.txt)，驱动安装包未包含在本仓库。请核对型号和安装包发布者。Office 转换依赖本机安装并激活的 Microsoft Office 桌面应用。

开发环境需要 x64 Python 和 Tk 9、.NET Framework 4.8 及 Windows 自带的 WinRT 元数据。此版本在 Windows 11、Python 3.15.2 上构建。若从 GitHub 下载 ZIP，请先解压，在项目根目录打开 PowerShell。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install "reportlab>=4.4,<5" "pillow>=12,<13"
.\.venv\Scripts\python.exe build_print.py
.\.venv\Scripts\python.exe HP_Printer_WiFi_V1_5_3.py
```

**生成单文件 EXE**，双击 [Build_EXE.bat](Build_EXE.bat)。脚本会建立独立构建环境、安装依赖并生成 `dist\LabPrinterWiFi_V1.5.3.exe`。按 F1 查看本地帮助及第三方许可。Windows 驱动、Office 及其他第三方组件按各自条款使用。

## 首次配置

仅使用 Windows 文件打印和扫描时可以跳过直连配置。打印前请核对选中的队列，扫描前请确认 Windows 已识别扫描仪。

1. 需要网络管理或耗材查询时，打开 **连接设置 → 配置打印机**，参照[配置窗口](docs/images/setup.png)填写信息。
2. 从打印机网络配置页核对 Wi-Fi Direct 名称、直连接口的 MAC 地址及直连 IPv4 地址。填写 Windows 本机打印队列的完整名称，并输入打印机的直连密码。
3. 点击 **保存并启用**，再点击 **仅查询状态**。设备的直连名称和 MAC 地址均须匹配。其他机型的管理接口、驱动及放纸方向可能不同。
4. 切换打印机 Wi-Fi 前确认没有人在打印。目标网络密码与直连密码用途不同，只有目标网络密码才填在主窗口右侧。

**网络和数据** · 仅在可信、已获授权的网络中操作。打印机管理接口使用 HTTP。单无线网卡可能短暂断网。临时 DHCP 可能请求管理员权限，恢复失败时请保留恢复记录并核对原配置。

- 当前用户的设备参数、打印和扫描偏好位于 `%LOCALAPPDATA%\LabPrinterWiFi_OSS\`。直连密码保存在 Windows 凭据管理器中，自动直连可创建当前用户的 WLAN 配置。
- 启动后和持续运行期间每 6 小时，软件会在后台向本项目的 GitHub 最新发布页发出匿名 HEAD 请求，仅检查版本号。请求不附带文档、设备信息或 Wi-Fi 配置。检查失败时静默等待 30 分钟后重试，不影响打印和扫描。
- 更新设备信息时请重新输入密码。更换设备后，可在 Windows 凭据管理器中清理不再使用的 `LabPrinterWiFi-OSS/Direct/` 记录，并按需管理旧 WLAN 配置。
- 不要在 Issue、提交或截图中附上实际文档、网络名称、MAC 地址、口令、原始日志或用户配置文件。

## 许可与衍生开发

Copyright © 2026 ZYY。项目源码采用 [GNU AGPL 第 3 版](LICENSE)（`AGPL-3.0-only`）。本软件不提供担保。

可以修改、再分发或商用。分发基于本项目且受本协议覆盖的衍生作品时，须依协议保留相关声明，对整体采用相同许可，并按协议向接收者提供对应源码，包括所需构建脚本。若修改版支持通过网络与用户远程交互，还须按照第 13 条向这些用户显著提供免费获取该版本对应源码的途径。仅自行修改使用，无须把代码公开到 GitHub。具体以 [LICENSE](LICENSE) 正文为准。

[驱动分享信息](Printer_Driver.txt)仅用于定位第三方文件，硬件厂商的驱动及商标不在本项目授权范围内。
