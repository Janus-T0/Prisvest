# Prisvest

[![Latest Release](https://img.shields.io/github/v/release/Janus-T0/Prisvest)](https://github.com/Janus-T0/Prisvest/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg)](#requirements)

**English** | [简体中文](README.zh-CN.md)

**Local-first personal finance, ledger, and investment dashboard for Windows**

> All bills, holdings, shares, and credentials stay on your machine — nothing is uploaded to any cloud server. IMAP tokens and encrypted-bill passwords are protected with Windows DPAPI.
> Network requests are strictly limited to:
> - Public fund/index/ETF quotes (Eastmoney / Tencent / Yahoo Finance `query1.finance.yahoo.com`) when you refresh market data
> - Public FX rates (jsDelivr `currency-api`, with `open.er-api.com` fallback) when updating exchange rates
> - GitHub Releases API (`Janus-T0/Prisvest`) when checking for updates
> - User-configured IMAP servers when running optional mail sync
>
> **Disclaimer**: Prisvest is a general-purpose local personal finance and asset allocation tool and **does not constitute investment advice**.
> - Default target allocation is a generic 5-class template (Equity 60% / Bond 20% / Gold 10% / Cash 10% / Other 0%) with no personal holdings or region-specific social-security assumptions.
> - `params.enable_l4` (A-share broad-index valuation take-profit) is CLI-only in `models/valuation.py` and disabled by default; it is suited only for high-volatility mean-reverting A-share indices, not US broad indices such as the S&P 500.
> - Prioritize paying down high-interest debt and keeping an emergency cash buffer for near-term obligations.

## Screenshots

> Note: Prisvest supports a **bilingual English / Simplified Chinese UI** (defaulting to English for new installs; existing v1.0 configs without a `language` key stay in Simplified Chinese), multi-currency display, FX conversion, and Chinese/English bank CSV/XLSX import.

| Investment Overview & Holdings | Ledger, Budgets & Recurring Expenses |
| :---: | :---: |
| ![Investment Overview](docs/screenshots/invest-en.png) | ![Ledger Dashboard](docs/screenshots/books-en.png) |

<details>
<summary>First-Run Welcome Page & Setup Wizard</summary>

![Welcome Page](docs/screenshots/welcome.png)

</details>

## Features

- **Desktop Experience & Onboarding**:
  - Frameless rounded desktop window powered by `pywebview` + Edge WebView2, with native taskbar minimize/restore, DWM animations, and high-DPI scaling.
  - Isolated first-run welcome page and step-by-step setup wizard: initialize your profile, restore from a backup ZIP, or skip directly into a clean blank workspace.
  - Toggle between **Ledger-only** and **Invest + Ledger** modes in Settings, customize sidebar navigation order, switch light/dark themes (`D`), and enable shoulder-surfing privacy blur (`P`).
  - **10 built-in display currencies** (`CNY, USD, HKD, EUR, GBP, JPY, SGD, AUD, CAD, TWD`) with auto-fetched public FX rates, offline fallback cache, and manual rate overrides.
- **Ledger & Reconciliation (`记账/`)**:
  - Drag-and-drop import for **WeChat Pay** (XLSX/CSV), **Alipay** (CSV/ZIP), **Chinese & English/overseas bank statements** (CSV/XLSX and bank PDFs/ZIPs), with interactive password prompts and retry for encrypted archives and PDFs.
  - **Automatic currency detection & isolation**: Detects currencies from dedicated columns, amount symbols (`$`, `€`, `£`, `HK$`, `NT$`, `S$`, `CA$`, `円`, etc.), column headers, and statement preambles; handles overseas date formats (`MM/DD/YYYY`, `DD/MM/YYYY`, ISO `T...Z`, named months). Bank-vs-platform deduplication matches currencies so `$100` never collides with `¥100`.
  - **Optional read-only IMAP mail sync (`记账/mail_sync.py`)**: Pulls bill attachments from Gmail, Outlook/Hotmail, iCloud Mail, QQ, 163, 126, or custom IMAP servers in read-only mode; credentials are encrypted locally with Windows DPAPI.
  - Automatic deduplication, bank-vs-platform cross-matching, refund netting, reimbursement/repayment offsetting, and recurring-expense detection.
  - Custom spending categories, monthly budget caps, merchant classification rules, internal transfer keywords (with optional historical backfill), bulk recategorization, and filtered CSV export.
  - **One-click sanitized backup & restore**: Export a backup ZIP that strips IMAP tokens and bill passwords, and restore safely with automatic pre-restore backups to `%LOCALAPPDATA%\FinanceModel\backups\pre_restore_*` while preserving local mail credentials.
- **Portfolio, Valuation & Planning (`models/`)**:
  - 5-class target allocation (Equity / Bond / Gold / Cash / Other) with rebalancing drift alerts.
  - Mixed-currency holdings with lossless base-currency revaluation (original currencies and cost basis are preserved).
  - Global stock/ETF (`VOO`, `QQQ`, `2800.HK`, `CSPX.L`, etc.) and China mutual fund quote/NAV tracking, P&L breakdown, and scheduled monthly DCA logging.
  - Unified two-column **Investment Settings** modal supporting goal modes (None / Savings Goal / FIRE projection) and per-module visibility toggles.
  - Optional QDII subscription-quota & premium radar (S&P 500 / Nasdaq-100 / Nikkei 225 / DAX, all off by default).
  - CLI valuation and Monte Carlo backtest scripts (`models/valuation.py`, `models/backtest*.py`) with CSI 300 PE percentile, CSI Dividend yield, bootstrap retirement survival simulations, and optional L4 / CAPE guardrails.

## Requirements

- Windows 10 / 11 (with Edge WebView2 Runtime)
- Python 3.10+ (only required when running from source)

## Quick Start

### Option 1: Portable Release (Recommended, no Python required)

1. Download `Prisvest-win64.zip` from [GitHub Releases](https://github.com/Janus-T0/Prisvest/releases/latest) and extract it to any folder.
2. Double-click `Prisvest.exe`. On first launch, the welcome wizard lets you configure your setup, restore a backup ZIP, or skip into a clean empty profile (no sample holdings).
3. **In-app updater (v1.0.0+)**: Click the version number in the bottom-left sidebar to check for new GitHub Releases. Standalone builds download, verify SHA256, update in place, and restart while keeping all personal data.

### Option 2: Run from Source (Python 3.10+)

1. Clone or download the repository, then double-click `start.bat` at the repo root (first run creates `%LOCALAPPDATA%\FinanceModel\venv`, installs dependencies, and launches the app).
2. *(Optional)* Copy and customize the gitignored local config files:
   - `data.example.json` → `data.json` (holdings and targets)
   - `models/config.example.json` → `models/config.json` (rules and preferences)
   - `记账/rules.example.json` → `记账/rules.json` (auto-classification and `reimb_merchants` keywords)
3. *(Optional)* Build executables:
   - Standalone (no venv required): `models\build_exe.bat --standalone` (outputs `dist\Prisvest\Prisvest.exe`; pushing a `v*` tag triggers GitHub Actions to build and publish a release).
   - Lightweight local build: `models\build_exe.bat` (outputs `app\Prisvest\Prisvest.exe`, uses the local venv for daily refreshes).
   - Regenerating icons requires `Pillow` (`pip install pillow`, then `python icon_gen.py`).

## Project Structure

- `models/`: Desktop launcher `app.py`, local HTTP server `serve_dashboard.py`, route modules (`routes_invest.py`, `routes_books.py`, `routes_mail.py`), atomic I/O & FX helpers `safeio.py`, self-check `health_check.py`, market refresh and backtest scripts
- `记账/`: Statement parser `importers.py`, ledger core `ledger.py` (`ledger_classify.py`, `ledger_analytics.py`), IMAP sync `mail_sync.py`, and classification rules
- `static/`: Shared and page stylesheets (`css/common.css`, `css/dash.css`, `css/books.css`, `css/welcome.css`) and frontend scripts (`js/i18n.js`, `js/common.js`, `js/dash_*.js`, `js/books_*.js`, `js/mail_sync.js`, `js/welcome.js`)
- `dashboard.template.html` / `books.template.html` / `welcome.template.html`: HTML templates for the Investment, Ledger, and Welcome views
- `icon_gen.py` / `icon.ico`: App icon generator and icon asset

## Testing

```powershell
# Static invariant checks + full unit test suite (recommended)
python models\health_check.py

# Or run unit test suites individually
& "$env:LOCALAPPDATA\FinanceModel\venv\Scripts\python.exe" -m unittest discover -s models/tests
& "$env:LOCALAPPDATA\FinanceModel\venv\Scripts\python.exe" -m unittest discover -s 记账/tests
```

## Maintenance

This is a personal open-source project; PRs and issues are reviewed on a best-effort basis. Changes to `akshare` or bank/platform statement formats may break parsers — fixes are welcome.

## License

MIT
