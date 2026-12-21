# -*- coding: utf-8 -*-
"""
数据核对清单
============
打印模型用到的每一个数据点：来源接口、最新日期、当前值、样本范围。
用户可据此去官方网站逐项核对。
"""
import sys
from pathlib import Path
import akshare as ak

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import market_data  # noqa: E402

print("=" * 72)
print("  数据核对清单")
print("=" * 72)

# ---------------------------------------------------------------- 1
print("\n[1] 沪深300 滚动市盈率 — 估值信号用（主源：中证官方日度）")
try:
    h = market_data.index_history("H00300")
    pe_s = h["pe"].dropna()
    print(f"    主源    market_data.index_history('H00300')  -> 中证官方（共享缓存）")
    print(f"    最新    {pe_s.index[-1].date()}   滚动PE {pe_s.iloc[-1]:.2f}"
          f"   （日度，{pe_s.index[0].date()} 起，{len(pe_s)} 天）")
    print(f"    核对    https://www.csindex.com.cn/#/indices/family/detail?indexCode=H00300")
except Exception as e:
    print("    FAILED:", e)

# ---------------------------------------------------------------- 2
print("\n[2] 中国 10 年期国债收益率 — ERP 用")
try:
    b = ak.bond_zh_us_yield_em()
    print(f"    接口    akshare.bond_zh_us_yield_em()  -> 东方财富")
    print(f"    最新    {b.iloc[-1, 0]}   中国10年 {b.iloc[-1, 3]}%")
    print(f"    同时点    中国2年 {b.iloc[-1, 1]}%   中国30年 {b.iloc[-1, 4]}%")
    print(f"    核对    https://data.eastmoney.com/cjsj/zmgzsyl.html")
except Exception as e:
    print("    FAILED:", e)

# ---------------------------------------------------------------- 3
print("\n[3] 中证红利 000922 — 估值展示用")
try:
    v = ak.index_value_csindex(symbol="000922")
    print(f"    接口    akshare.index_value_csindex('000922')  -> 中证官方")
    print(f"    最新    {v.iloc[0, 0]}   市盈率1 {v.iloc[0, 6]}   市盈率2 {v.iloc[0, 7]}"
          f"   股息率1 {v.iloc[0, 8]}%   股息率2 {v.iloc[0, 9]}%")
    print(f"    样本    {len(v)} 个交易日（仅近期，无历史）")
    print(f"    核对    https://www.csindex.com.cn/#/indices/family/detail?indexCode=000922")
except Exception as e:
    print("    FAILED:", e)

# ---------------------------------------------------------------- 4
print("\n[4] 沪深300 全收益 H00300 — 回测用")
try:
    h = market_data.index_history("H00300")
    print(f"    接口    market_data.index_history('H00300')  -> 中证官方（共享缓存）")
    print(f"    最新    {h.index[-1].date()}   收盘 {h['close'].iloc[-1]:.2f}   滚动PE {h['pe'].iloc[-1]:.2f}")
    print(f"    样本    {len(h)} 个交易日，{h.index[0].date()} 起")
    print(f"    核对    https://www.csindex.com.cn/#/indices/family/detail?indexCode=H00300")
except Exception as e:
    print("    FAILED:", e)

# ---------------------------------------------------------------- 5
print("\n[5] 中证红利 全收益 H00922 — 回测用")
try:
    h = market_data.index_history("H00922")
    print(f"    接口    market_data.index_history('H00922')  -> 中证官方（共享缓存）")
    print(f"    最新    {h.index[-1].date()}   收盘 {h['close'].iloc[-1]:.2f}   滚动PE {h['pe'].iloc[-1]:.2f}")
    print(f"    样本    {len(h)} 个交易日，{h.index[0].date()} 起")
    print(f"    核对    https://www.csindex.com.cn/#/indices/family/detail?indexCode=H00922")
except Exception as e:
    print("    FAILED:", e)

print("\n" + "=" * 72)
print("  口径说明")
print("=" * 72)
print("  估值信号、股息率推算与回测均已统一采用中证官方（CSIndex）日度加权口径。")
print("  10Y 国债收益率采用东方财富日度序列；已停用旧乐咕乐股接口。")
