# PoW 新币监控雷达 (PoW Coin Radar)

> A zero-dependency local dashboard that watches mining pools, Bitcointalk announcements and GitHub for newly launched Proof-of-Work coins. Python 3 standard library + SQLite only.

一款**零外部依赖**、纯 Python + 本地 SQLite + 暗黑风格图形化界面的 **PoW 头矿新币监控工具**。所有数据都保存在本机，不需要 API Key，也不需要安装任何第三方 Python 包。

## 核心功能

1. **多源协同监控**
   - **RPlant 矿池**：实时获取早期 CPU/GPU 新币的算法、区块高度、矿工数、池算力与全网算力。
   - **Zpool 矿池**：追踪 200+ PoW 币种的区块高度、算力及官网 / Bitcointalk / 源码 / 区块浏览器链接。
   - **WhatToMine**：跟踪主流及新兴 GPU/ASIC 币种难度与区块奖励。
   - **Bitcointalk 创世帖 (`board=159`)**：按发帖时间倒序抓取 `[ANN]` 公告，自动识别 PoW 关键词、代币代码与硬件类型。
   - **GitHub PoW 新建仓库**：自动检索近 30 天内新建的 RandomX / KawPow / Yespower / CryptoNote 等 PoW 代码仓库。

2. **智能头矿识别与过滤**
   - 自动记录每个币种/公告的**首次发现时间**，后续周期发现的新币自动标记 `NEW` 并写入告警日志。
   - 低区块高度币种（默认 `高度 ≤ 50,000`，可在设置中调整）自动标记 `🔥头矿`。
   - 支持按 `CPU` / `GPU` / `ASIC` 算法类型筛选、全文搜索、表头点击排序以及一键导出 UTF-8 CSV 表格。

3. **实时声音与桌面弹窗提醒**
   - 支持自定义自动扫描周期（60 秒 ~ 10 分钟或手动）。
   - 支持自定义关注关键词（如 `RandomX,KawPow,Yespower,ZK`），命中后标星高亮并触发提示音 / 浏览器桌面通知。

## 环境要求

- Python **3.9 或更高版本**（仅使用标准库）
- 能访问上述数据源网站的网络环境
- Windows / macOS / Linux 均可运行（Windows 下可直接双击启动脚本）

## 安装与启动

下载或克隆本仓库后进入项目目录：

- **Windows（推荐）**：双击目录中的 `启动PoW新币监控.bat`
- **Linux / macOS**：
  ```bash
  ./start.sh
  # 或者
  python3 app.py
  ```
- **命令行（Windows）**：
  ```powershell
  python app.py
  ```

启动后会自动打开浏览器进入图形化控制台（默认地址 `http://127.0.0.1:8765/`）。按 `Ctrl+C` 停止服务。

## 启动参数

| 参数 | 说明 |
| --- | --- |
| `--port 8899` | 指定监听端口；若被占用会自动尝试后面的 19 个端口 |
| `--host 127.0.0.1` | 监听地址，默认仅本机可访问 |
| `--no-browser` | 仅启动后台与 Web 服务，不自动弹出浏览器 |

也可以通过环境变量 `POW_MONITOR_PORT` 设置默认端口。

## 配置说明

扫描周期、头矿高度阈值、关注关键词、启用的数据源、提示音和桌面通知都可以在网页右上角的 **⚙️ 设置** 中修改，设置会保存到本地数据库 `data/monitor.db`（首次运行时自动创建）。

可选环境变量：

| 变量 | 说明 |
| --- | --- |
| `POW_MONITOR_PORT` | 默认监听端口（默认 `8765`） |
| `POW_MONITOR_GITHUB_TOKEN` | GitHub 个人访问令牌（只读即可）。GitHub 对未认证请求有频率限制，遇到 `HTTP 403` 时可配置此项 |

## 数据与隐私

- 程序只向公开的数据源发起只读请求，不会上传任何本地数据。
- 默认只监听 `127.0.0.1`。如果使用 `--host 0.0.0.0` 对外开放，请注意面板**没有登录验证**。
- 删除 `data/` 目录即可清空所有历史记录和设置。

## 常见问题

- **某个数据源显示“失败”**：通常是网络无法访问该网站，或对方接口/页面结构发生变化。鼠标悬停在数据源状态上可以看到错误原因，其他数据源不受影响。
- **端口被占用**：程序会自动尝试后续端口，也可以用 `--port` 指定。

## 免责声明

本工具仅汇总公开信息，方便关注 PoW 挖矿动态，不构成任何投资建议。新币风险极高，请自行判断。

## 许可证

本项目基于 [MIT License](LICENSE) 开源。
