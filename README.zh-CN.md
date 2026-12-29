# Prisvest

[English](README.md) | **简体中文**

**本地优先的个人财务与定投估值看板（Windows 桌面端）**

> 账单、持仓金额与份额仅保存在本地，不上传云端；刷新行情时会向东方财富、腾讯或 Yahoo Finance（`query1.finance.yahoo.com`）发送基金/股票/ETF 代码以拉取公开行情；同步汇率时会请求公开汇率接口（jsDelivr `currency-api`，备用 `open.er-api.com`）；检查更新时会请求 GitHub Releases API（`Janus-T0/Prisvest`）；开启邮箱同步时仅连接你配置的 IMAP 服务器。
>
> **免责声明与适用边界**：本项目是通用的本地财务记录与资产配置工具，**不构成任何投资建议**。
> - 默认采用 5 类资产参考配比（权益 60% / 债券 20% / 黄金 10% / 现金 10% / 其他 0%），不含任何个人持仓或地域社保/医保假设。
> - `params.enable_l4`（A 股宽基估值止盈）仅用于命令行脚本 `models/valuation.py`，默认关闭：实证仅适用于高波动均值回归的 A 股宽基，不适合美股宽基（如标普500）。
> - 有高息负债或 1–3 年内有大额刚性支出者，优先还债与留足现金。

## 界面预览

| 投资总览与持仓行情 | 记账收支、预算与固定支出 |
| :---: | :---: |
| ![投资总览](docs/screenshots/invest.png) | ![记账看板](docs/screenshots/books.png) |

<details>
<summary>首次冷启动欢迎页与分步引导</summary>

![欢迎页](docs/screenshots/welcome.png)

</details>

## 功能

- **桌面体验与首次引导**：
  - 基于 `pywebview` + Edge WebView2 的无边框圆角窗口，支持任务栏最小化/还原、DWM 动画与高 DPI 自适应。
  - 首次启动进入独立欢迎页与分步配置向导，支持初始化个人配置、从备份 ZIP 恢复或跳过直接进入。
  - 支持 **中英双语界面**（新用户默认英文，可在欢迎页右下角或「应用设置」中随时切换；v1.0 老配置未设 `language` 时自动保持简体中文）。
  - 支持在「设置」中切换「仅记账 / 投资 + 记账」使用模式、调整侧边栏导航顺序、暗/亮双主题（`D`）及隐私防肩窥模糊（`P`）。
  - 支持 10 种内置主显示币种切换（`CNY / USD / HKD / EUR / GBP / JPY / SGD / AUD / CAD / TWD`），支持自动拉取公开汇率、离线缓存及手动覆盖汇率。
- **记账与对账（`记账/`）**：
  - 支持拖拽或选择导入微信账单（XLSX/CSV）、支付宝账单（CSV/ZIP）、中英文及海外银行流水（CSV/XLSX 及建行/招行等 PDF/ZIP）；加密压缩包与 PDF 支持弹窗输入密码重试。
  - **多币种自动识别与隔离**：支持从币种列、金额符号（如 `$ / € / £ / HK$ / NT$ / S$ / CA$ / 円`）、表头及文件前言自动推断原币并按汇率折算；银行与平台流水交叉去重按币种隔离（避免 `$100` 与 `¥100` 误判重复）。
  - **邮箱自动同步账单（`记账/mail_sync.py`）**：支持 QQ / 163 / 126 / Gmail / Outlook & Hotmail / iCloud Mail 等多账号 IMAP 自动拉取账单附件，邮箱授权码与发件人加密账单密码均使用 Windows DPAPI 本机加密保存。
  - 自动去重、银行与平台流水交叉核对、退款冲减、差旅报销与代付回款对冲，以及周期固定支出识别。
  - 自定义消费分类与月度预算上限、商家分类规则与内部划转关键词管理（支持可选批量回溯历史账单）、批量改分类与当前筛选 CSV 导出。
  - **本地数据一键备份与恢复**：支持导出脱敏备份 ZIP（自动排除邮箱授权码与账单密码）及一键恢复备份（覆盖前自动备份现有文件到 `%LOCALAPPDATA%\FinanceModel\backups\pre_restore_*`，保留本机邮箱凭据）。
- **投资估值与目标规划（`models/`）**：
  - 支持 5 类资产目标配比（权益 / 债券 / 黄金 / 现金 / 其他）与再平衡偏离提醒。
  - 支持多币种混币持仓与无损主显示币种切换折算（保留原始币种金额与成本）。
  - 全球股票/ETF（如 `VOO`、`QQQ`、`2800.HK`、`CSPX.L`）及公募基金行情刷新、持仓盈亏追踪与月度定投记录。
  - 统一两栏「投资设置」弹窗，支持目标模式切换（无目标 / 储蓄目标 / FI 测算）与首页模块按需开关。
  - 自选海外 QDII 限购与溢价雷达（标普500 / 纳指100 / 日经225 / 德国DAX，默认全部关闭）。
  - 命令行估值与组合回测脚本（`models/valuation.py`、`models/backtest*.py`），提供沪深300 PE 分位、中证红利股息率、Bootstrap 退休存活率模拟与可选 L4 / CAPE 护栏信号。

## 运行环境

- Windows 10 / 11（需 Edge WebView2 Runtime）
- Python 3.10+（仅源码运行需要）

## 快速开始

### 方式一：免安装版（推荐，无需安装 Python）

1. 前往 GitHub Releases 下载 `Prisvest-win64.zip` 并解压到任意目录。
2. 直接双击 `Prisvest.exe` 启动，首次运行会进入欢迎页与分步配置向导（可新建配置、从备份 ZIP 恢复或跳过配置直接进入并生成空白初始档，不含演示假持仓）。
3. **应用内更新（v1.0.0 起）**：侧边栏左下角点击版本号即可检查 GitHub Releases 新版；独立 exe 模式支持自动下载、校验 SHA256 并原地覆盖重启（保留全部个人数据）。

### 方式二：源码运行（需 Python 3.10+）

1. 克隆或下载仓库后，直接双击根目录 `start.bat`（首次会自动创建 `%LOCALAPPDATA%\FinanceModel\venv`、安装依赖并启动；国内网络可先设置环境变量 `PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple`）。
2. （可选）按需复制并修改以下本地文件（已加入 `.gitignore`，不会被提交）：
   - `data.example.json` → `data.json`（仓位与目标）
   - `models/config.example.json` → `models/config.json`（配置规则参数）
   - `记账/rules.example.json` → `记账/rules.json`（配置自动分类与报销公司关键词 `reimb_merchants`）
3. （可选）打包 exe：
   - 完整免 venv 版：`models\build_exe.bat --standalone`（输出到 `dist\Prisvest\Prisvest.exe`；推送 `v*` 标签也会由 GitHub Actions 自动打包发布到 Releases）。
   - 轻量本地版：`models\build_exe.bat`（输出到 `app\Prisvest\Prisvest.exe`，依赖本机 venv 跨天刷新）。
   - 重新生成图标需额外安装 `Pillow`（`pip install pillow` 后运行 `python icon_gen.py`）。

## 目录结构

- `models/`：桌面入口 `app.py`、本地服务 `serve_dashboard.py`、路由模块（`routes_invest.py` / `routes_books.py` / `routes_mail.py`）、并发文件锁 `safeio.py`、自检脚本 `health_check.py`、行情更新与回测脚本
- `记账/`：账单解析器 `importers.py`、账本核心 `ledger.py`（分类引擎 `ledger_classify.py`、统计分析 `ledger_analytics.py`）、邮箱同步 `mail_sync.py` 与分类规则
- `static/`：公共与页面样式（`css/common.css`、`css/dash.css`、`css/books.css`、`css/welcome.css`）及前端脚本（`js/i18n.js`、`js/common.js`、`js/dash_*.js`、`js/books_*.js`、`js/mail_sync.js`、`js/welcome.js`）
- `dashboard.template.html` / `books.template.html` / `welcome.template.html`：投资页、记账页与首次启动欢迎页模板
- `icon_gen.py` / `icon.ico`：应用图标生成脚本与图标文件

## 测试

```powershell
# 一键静态不变量检查 + 全部单元测试（推荐）
python models\health_check.py

# 或分别运行单元测试
& "$env:LOCALAPPDATA\FinanceModel\venv\Scripts\python.exe" -m unittest discover -s models/tests
& "$env:LOCALAPPDATA\FinanceModel\venv\Scripts\python.exe" -m unittest discover -s 记账/tests
```

## 维护说明

个人项目开源共享，PR/Issue 随缘处理。`akshare` 与各平台账单格式变动可能导致解析失效，欢迎提交修复。

## License

MIT
