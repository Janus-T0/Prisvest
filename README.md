# Prisvest

**本地优先的个人财务与定投估值看板（Windows 桌面端）**

> 账单、持仓金额与份额仅保存在本地，不上传云端；刷新行情时会向东方财富、腾讯发送基金或指数代码以拉取公开行情；检查更新时会请求 GitHub Releases API（`Janus-T0/Prisvest`）。
>
> **免责声明与适用边界**：本项目是通用的本地财务记录与资产配置工具，**不构成任何投资建议**。
> - 默认配置采用中性 60/40 参考比例，不含任何个人持仓或地域社保/医保假设。
> - 内置的「风险偏好小测试」仅按期限、回撤承受力与现金流给出教科书式参考比例模板，不推荐具体标的。
> - `params.enable_l4`（A 股宽基估值止盈）默认关闭：实证仅适用于高波动均值回归的 A 股宽基，不适合美股宽基（如标普500）。
> - 有高息负债或 1–3 年内有大额刚性支出者，优先还债与留足现金。

## 功能

- **桌面看板（`pywebview` + Edge WebView2）**：无边框圆角窗口，支持任务栏最小化/还原与 DWM 动画。
- **记账与对账（`记账/`）**：
  - 导入微信账单（XLSX/CSV）、支付宝账单（CSV/ZIP）、银行卡活期流水（主流银行 CSV/XLSX 及建行/招行等 PDF/ZIP）。
  - **邮箱自动同步账单（`记账/mail_sync.py`）**：支持 QQ / 163 / 126 / Gmail 等多账号 IMAP 自动拉取账单附件，支持已绑定账号编辑，邮箱授权码与发件人加密账单密码均使用 Windows DPAPI 本机加密保存，下次拉取自动解密导入。
  - 自动去重、银行与平台流水交叉核对、退款冲减、差旅报销与代付回款对冲。
  - 自定义关键词/人物/商家分类规则（`记账/rules.json`），支持在记账页「分类规则」弹窗中直接增删改查商家覆盖规则并可选批量回溯历史账单。
  - **本地数据一键备份与恢复**：支持导出脱敏备份 ZIP（自动排除邮箱授权码与账单密码）及一键恢复备份（覆盖前自动备份现有文件到 `backups/`，保留本机邮箱凭据）。
- **投资估值与 FI 测算（`models/`）**：
  - 沪深300 PE 分位、中证红利股息率、L4 高估降半信号与 CAPE 护栏。
  - 组合回测脚本（`backtest*.py`）与 Bootstrap 退休存活率模拟。
  - 净资产/FI 进度曲线、月度定投记录与自选海外 QDII 雷达（可在看板内自由勾选开启标普500 / 纳指100 / 日经225 / 德国DAX 限购与溢价监控，默认全部关闭）。

## 运行环境

- Windows 10 / 11（需 Edge WebView2 Runtime）
- Python 3.10+

## 快速开始

### 方式一：免安装版（推荐，无需安装 Python）

1. 前往 GitHub Releases 下载 `Prisvest-win64.zip` 并解压到任意目录。
2. 直接双击 `Prisvest.exe` 启动（内置演示数据与行情刷新依赖，无需本机 Python）。
3. （可选）按需复制并修改解压目录下的 `data.json`、`models/config.json`、`记账/rules.json`（不复制时默认加载 `*.example.json`）。
4. **应用内更新（v1.0.0 起）**：侧边栏左下角点击版本号即可检查 GitHub Releases 新版；独立 exe 模式支持自动下载、校验 SHA256 并原地覆盖重启（保留全部个人数据）。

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
- `static/`：公共与页面样式（`css/common.css`、`css/dash.css`、`css/books.css`、`css/welcome.css`）及前端脚本（`js/common.js`、`js/dash_*.js`、`js/books_*.js`、`js/welcome.js`）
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
