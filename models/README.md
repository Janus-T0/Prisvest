# 估值模型工具

> 本地运行。**脚本与配置保存在项目根目录，不要放进打包目录。**
> 环境（venv）放各机本地 `%LOCALAPPDATA%\FinanceModel\venv`，体积大且跨机器不可复用。
> 行情/净值由 `market_data.py` 统一取数并缓存到各机本地 `%LOCALAPPDATA%\FinanceModel\cache`，供脚本共用。

---

## 新电脑第一次用

1. 克隆或下载仓库到本地
2. 双击 `setup.bat`（装 Python 环境，约 1–3 分钟；国内网络可先设 `PIP_INDEX_URL`）
3. （可选）复制 `config.example.json` → `config.json` 与 `../data.example.json` → `../data.json`；不复制时默认加载 `*.example.json`
4. （可选）双击 `install_startup.bat`（装月度自动提醒）

日常想看信号，随时双击 `run.bat`。

---

## 看板（桌面应用）

双击桌面 `Prisvest`。左侧书签栏切换「投资 / 记账」，记账的使用说明见 `../记账/README.md`。
**可选独立 exe**：运行 `build_exe.bat` 后生成 `..\app\Prisvest\Prisvest.exe`（轻量版；加 `--standalone` 为完整免 venv 版，输出到 `..\dist\Prisvest\Prisvest.exe`）；数据仍读写项目根目录。
源码入口 `app.py` 保留开发/启动，`launch_app.vbs`、`start_app.bat` 会优先启动 exe。
快捷方式由 `setup.bat` 自动创建；若杀软拦截未签名 exe，把它加入白名单即可。

> 页面模板优先读外部文件（改页面不用重打包），缺失时才用 exe 内置副本。**改完模板后建议跑一次 `build_exe.bat`**，保持内置副本同步。

打包后自检（确认账单解析依赖完整）：

```
app\Prisvest\Prisvest.exe --selftest
```

结果写到 `%LOCALAPPDATA%\FinanceModel\app.log`，会实际解析 `记账\原始账单` 里的 xlsx/pdf/csv 并记录行数。`_internal\记账\rules.json` 是记账规则的兜底副本（外部规则缺失时使用），看板规则仍在 `models\config.json`。

打开后前端通过本地 `/api/quotes` 代理从腾讯行情接口拉实时点位；右上角「刷新行情」会调用本机 venv 跑 `update_market.py`（行情 + 净值 + 在途/定投），完成后整页重载。

- **实时**：持仓表「指数」列——沪深300 / 中证红利的点位和涨跌幅（**非基金净值**）；「我的市值」盘中按指数估算并标「估」，权威值仍是 `shares × 最新净值`
- **每日**：PE、历史分位、股息率分位由 `update_market.py` 刷新（走 `market_data.py` 本地缓存）
- 离线或接口失效时，显示上次生成时的静态值，标题显示「离线 · 显示静态值」，不影响使用

`serve_dashboard.py` 是应用的本地渲染服务（由 `app.py` 调用），**不要删**。

---

## 开机自动更新（已配置，完全静默）

启动项 `FinanceMonthly.lnk` → `monthly_hidden.vbs`（无窗口）→ `monthly_run_if_due.bat`

**每次开机都会：**

1. 跑 `update_market.py` → 抓行情、更新市值
2. 自动确认到期的在途申购（按申购确认日净值转成 `shares`；`cost` 在买入时已计入）
3. 自动记账到期的定投（每月 27 日；遇非交易日顺延，等实际净值出来再加份额）
4. 每月 21 号后，额外生成估值报告并弹记事本

| 情况 | 动作 |
|---|---|
| 在途申购到期 | 查净值 → 算份额 → 并入 → 记录 |
| 定投到期（27 日或顺延日，本月未记） | 等实际净值 ≥ 计划日 → 加份额 → 记 `last_dca_month` |
| 本月估值报告未生成且过了 21 号 | 跑 `valuation.py` 并弹报告 |

**定投参数**存在 `data.json` 的 `dca` 字段（含扣款日 `day`、首次扣款日 `start` 与各基金 `items`；遇非交易日顺延至下一交易日）。

手动补跑：双击 `monthly_run.bat`。

> 如需盘后自动轮询净值，可自行配置 Windows 计划任务在交易日 21:00 运行 `daily_update.py`；关机状态不会执行。

---

## 文件说明

| 文件 | 作用 |
|---|---|
| `valuation.py` | 主脚本，估值信号 |
| `update_market.py` | 抓行情/净值、在途确认、定投记账、刷新 `data.json` |
| `market_data.py` | 共享行情/净值取数 + 本地缓存（6 个脚本共用） |
| `safeio.py` | JSON 原子写盘 |
| `daily_update.py` | 盘后轮询当天净值（计划任务 21:00） |
| `backtest.py` | 回测脚本（四起点交叉验证） |
| `config.json` | 目标配比、参数、阈值。**只存规则，不存仓位** |
| `../data.json` | 仓位、行情、信号。**唯一的数据源**，由 `update_market.py` 刷新 |
| `requirements.txt` | 依赖清单 |
| `setup.bat` | 一次性建环境 + 创建桌面快捷方式 |
| `app.py` / `launch_app.vbs` / `start_app.bat` | 看板源码入口（备用） |
| `../app/Prisvest/` | 轻量本地版打包目录（`build_exe.bat` 输出） |
| `build_exe.bat` | 重新打包 exe（改完页面/代码后双击，约 1 分钟） |
| `run.bat` | 日常运行 |

---

## 回测

```
%LOCALAPPDATA%\FinanceModel\venv\Scripts\python.exe -I backtest.py
```

四个起点（2008/2012/2015/2018）交叉验证，含数据下载约 1 分钟。

## 测试

```
%LOCALAPPDATA%\FinanceModel\venv\Scripts\python.exe -I tests/test_finance_core.py
```

覆盖在途确认、定投幂等、L4 滞回、决策日回退、市值/昨日收益重算和共享数学函数。

---

## 模型说明

**1. 估值监控（仅参考）** — 沪深300 PE 历史分位（定投已改为固定金额，不按估值加权）
- 数据：中证官方 `index_hist_csindex(H00300)`，**日度**，2011-06 起（与回测同口径）
- 分位窗口默认近 10 年（2430 个交易日），可在 `config.json` 的 `pe_window_label` 改
- **L4 估值止盈**（默认关闭，需在 `config.json` 将 `params.enable_l4` 设为 `true`）：PE 分位 >80%（经 `cape_guardrail` 确认）仅沪深300 降半，生效期沪深300 停买转债/货基；年度再平衡服从 L4 目标

**2. 偏离监控与对账** — 权益占比偏离目标时的回补路径 + 支付宝投资流水月度金额对账告警（季度手动校准份额）
- 阈值再平衡（±5pp 触发）在回测中无额外贡献，已停用，改用年度再平衡
- 保留用途：计算当前偏离，以及从新增资金一侧回补需要几个月

**3. ERP 股债性价比** — 盈利收益率 − 10Y国债 的历史分位
- ⚠ 当前已判定不可信：低利率环境下 ERP 偏高几乎全来自国债下行，不是股票便宜
- 脚本会自动拆解来源并否决不可信的建议

---

## 数据限制

| 项目 | 情况 |
|---|---|
| 沪深300 PE | 中证官方 H00300 **日度**，2011-06 起（更早无数据）；与回测同口径 |
| 中证红利股息率 | 由 H00922 / 000922 比值反推（`全收益/价格`），2006 至今；验证误差 0.02pp。出信号但**不用于决策** |
| 10Y 国债 | akshare `bond_zh_us_yield_em`，日度→取月末 |
| akshare 列名 | 返回的是乱码，脚本全部按列位置索引 |

---

## config.json 怎么更新

`config.json` 只存规则/参数（目标配比、月度金额、阈值、post_fi、情景利率）。
仓位在 `../data.json` 的 `assets`（含在途），大额变动后改那里并跑一次 `update_market.py`；
`valuation.py` 每次运行都从 `data.json` 读取最新仓位，并使用 `market.updated` 做陈旧检查。
`update_market.py` 还会回写 `signal.exit_on` / `signal.target_pct`（L4 滞回）、`signal.l4_as_of` / `signal.l4_pct`（定投前决策日基准）、`market.l4_decision`（决策日 PE/分位）和 `market.l4`（近 10 年 PE 80% 分位对应点位，假设盈利不变的估算值）。
L4 决策日 = 每月 20 日或之前最后一个交易日（27 日定投前，留 7 天缓冲）；只在决策日推进时改状态，月中不因日频分位变化——与 `backtest_exit.py` 同口径。

---

## 输出怎么读

- **摘要**在最后，三行以内
- 所有信号都标注了来源和数据日期
- 脚本不会自动交易，只输出建议
