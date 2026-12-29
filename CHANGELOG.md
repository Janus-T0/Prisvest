# Changelog

## [v1.1.0] - 2026-12-29

### English
- **Improvements**: Fixed known issues and improved stability.
- **Multi-Currency & Live FX**: Switch display currency across `CNY`, `USD`, `HKD`, `EUR`, `GBP`, `JPY`, `SGD`, `AUD`, `CAD`, and `TWD` with live exchange rates and custom rate overrides.
- **Global Holdings**: Track US/HK stocks, ETFs, and CN funds together with automatic currency, category, and benchmark detection.
- **English & Chinese UI**: Full bilingual interface with language switching in Welcome and Settings (existing v1.0 users stay in Chinese; new installs start in English).
- **Overseas Bill Import**: Supports European comma-decimal formats and international bank/card CSV statements.

### 中文
- **体验优化**：优化了部分已知问题。
- **多币种与实时汇率**：支持 `CNY`、`USD`、`HKD`、`EUR`、`GBP`、`JPY`、`SGD`、`AUD`、`CAD`、`TWD` 主币种切换，自动拉取汇率并支持自定义汇率。
- **全球标的跟踪**：支持美/港股、ETF 与国内基金同屏管理，输入代码自动识别币种、类别与跟踪指数。
- **中英双语界面**：欢迎页与设置内支持中英文一键切换（v1.0 老用户升级默认保留中文，新安装默认英文）。
- **海外账单导入**：新增兼容欧洲小数格式与海外银行/信用卡账单。

## [v1.0.0] - 2026-12-21

### English
- **Initial Public Release**: Local-first Windows desktop personal finance app combining ledger bookkeeping and investment/goal tracking (`pywebview` + local Python HTTP server, zero cloud telemetry).
- **Onboarding & Modes**: Isolated `/welcome` cold-start setup wizard supporting ledger-only or full ledger + investing workflows.
- **Bill Import & Mail Sync**: Multi-platform CSV/XLSX/PDF/encrypted ZIP import with deduplication, cross-bank reconciliation, and IMAP SSL email auto-sync (credentials isolated via Windows DPAPI).
- **Backup & Self-Updater**: One-click credential-stripped ZIP backup/restore and SHA256-verified in-app updates from GitHub Releases.

### 中文
- **首个正式公开版**：本地优先的 Windows 桌面个人财务工具，融合记账与投资/目标追踪（无云端上传、无遥测）。
- **冷启动引导与双模式**：独立的 `/welcome` 欢迎页与分步初始化向导，支持「仅记账」与「记账 + 投资理财」两种模式。
- **多平台账单导入与邮箱同步**：支持 CSV/XLSX/PDF/加密 ZIP 账单导入、去重、银行卡跨平台核对，以及 IMAP SSL 邮箱自动同步（授权码经 Windows DPAPI 加密隔离）。
- **备份恢复与自动更新**：支持一键脱敏 ZIP 备份/恢复与基于 GitHub Releases 的 SHA256 校验原地更新。
