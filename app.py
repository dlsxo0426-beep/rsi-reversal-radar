import streamlit as st
import pandas as pd
import numpy as np
import yfinance as yf
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import time

st.set_page_config(page_title="RSI Reversal Radar", page_icon="📡", layout="wide")

st.markdown("""
<style>
.block-container {padding-top: 1.4rem; max-width: 1500px;}
.metric-card {background: #111827; border: 1px solid #263244; border-radius: 12px; padding: 14px;}
.small-muted {color: #94a3b8; font-size: .85rem;}
</style>
""", unsafe_allow_html=True)

st.title("📡 RSI Reversal Radar")
st.caption("Korea + US · Daily + 4-hour · RSI oversold + bullish divergence + converging correction")

@st.cache_data(ttl=86400, show_spinner=False)
def load_universe():
    """Fetch exchange listings. FinanceDataReader supplies KRX/NASDAQ/NYSE symbols."""
    import FinanceDataReader as fdr
    frames = []
    for market in ["KRX", "NASDAQ", "NYSE"]:
        try:
            df = fdr.StockListing(market)
            if df is None or df.empty:
                continue
            code_col = "Code" if "Code" in df.columns else ("Symbol" if "Symbol" in df.columns else None)
            name_col = "Name" if "Name" in df.columns else code_col
            if not code_col:
                continue
            part = pd.DataFrame({
                "symbol": df[code_col].astype(str).str.strip(),
                "name": df[name_col].astype(str).str.strip(),
                "market": market
            })
            if market == "KRX":
                part["symbol"] = part["symbol"].apply(lambda x: x.zfill(6) + ".KS")
                # KOSDAQ symbols are routed to KQ by Yahoo; market column identifies them where available.
                if "Market" in df.columns:
                    part.loc[df["Market"].astype(str).str.contains("KOSDAQ", case=False, na=False).values, "symbol"] = (
                        df.loc[df["Market"].astype(str).str.contains("KOSDAQ", case=False, na=False), code_col]
                        .astype(str).str.zfill(6).values + ".KQ"
                    )
                # Exclude ETFs/ETNs and preferred-share suffixes where possible.
                if "Category" in df.columns:
                    part = part[~df["Category"].astype(str).str.contains("ETF|ETN|리츠", case=False, na=False)]
            else:
                # Yahoo symbols can contain dots; retain valid listed common-stock symbols.
                part = part[part["symbol"].str.match(r"^[A-Za-z][A-Za-z0-9.\-]*$", na=False)]
            frames.append(part)
        except Exception:
            continue
    if not frames:
        raise RuntimeError("거래소 종목 목록을 가져오지 못했습니다. 네트워크 또는 FinanceDataReader 상태를 확인하세요.")
    out = pd.concat(frames, ignore_index=True).drop_duplicates("symbol")
    out = out[out["symbol"].notna() & (out["symbol"] != "")]
    return out.reset_index(drop=True)

def rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1/period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1/period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))

def pivot_lows(series, left=3, right=3):
    vals = series.to_numpy(dtype=float)
    found = []
    for i in range(left, len(vals) - right):
        window = vals[i-left:i+right+1]
        if np.isfinite(vals[i]) and vals[i] == np.nanmin(window) and np.sum(window == vals[i]) == 1:
            found.append(i)
    return found

def pivot_highs(series, left=3, right=3):
    vals = series.to_numpy(dtype=float)
    found = []
    for i in range(left, len(vals) - right):
        window = vals[i-left:i+right+1]
        if np.isfinite(vals[i]) and vals[i] == np.nanmax(window) and np.sum(window == vals[i]) == 1:
            found.append(i)
    return found

def analyze_frame(df, label):
    if df is None or df.empty or len(df) < 55:
        return {"ok": False, "reason": "데이터 부족"}
    close = df["Close"].dropna()
    high = df["High"].reindex(close.index).dropna()
    low = df["Low"].reindex(close.index).dropna()
    common = close.index.intersection(high.index).intersection(low.index)
    close, high, low = close.loc[common], high.loc[common], low.loc[common]
    rs = rsi(close)
    if len(close) < 55 or rs.dropna().empty:
        return {"ok": False, "reason": "RSI 계산 데이터 부족"}

    # RSI oversold: latest completed candle's RSI <= 30.
    current_rsi = float(rs.iloc[-1])
    oversold = np.isfinite(current_rsi) and current_rsi <= 30

    # Bullish divergence: latest two confirmed price pivot lows; price lower low, RSI higher low.
    lp = pivot_lows(low, 3, 3)
    divergence = False
    if len(lp) >= 2:
        a, b = lp[-2], lp[-1]
        if b > a and b < len(rs) and np.isfinite(rs.iloc[a]) and np.isfinite(rs.iloc[b]):
            divergence = bool(low.iloc[b] < low.iloc[a] and rs.iloc[b] > rs.iloc[a])

    # Converging correction: latest two confirmed pivot highs/lows form lower highs + higher lows,
    # and the range between recent swing boundaries is narrower than the preceding range.
    hp = pivot_highs(high, 3, 3)
    convergence = False
    if len(hp) >= 2 and len(lp) >= 2:
        h1, h2 = hp[-2], hp[-1]
        l1, l2 = lp[-2], lp[-1]
        if h2 > h1 and l2 > l1:
            upper_falling = high.iloc[h2] < high.iloc[h1]
            lower_rising = low.iloc[l2] > low.iloc[l1]
            old_width = high.iloc[h1] - low.iloc[l1]
            new_width = high.iloc[h2] - low.iloc[l2]
            narrowing = old_width > 0 and new_width > 0 and new_width < old_width * 0.85
            convergence = bool(upper_falling and lower_rising and narrowing)

    return {
        "ok": True, "rsi": current_rsi, "oversold": oversold,
        "divergence": divergence, "convergence": convergence,
        "all": bool(oversold and divergence and convergence),
        "last": close.index[-1]
    }

def fetch_symbol(symbol):
    try:
        # Yahoo Finance provides up to roughly 60 days for 4-hour bars.
        daily = yf.download(symbol, period="9mo", interval="1d", auto_adjust=True,
                            progress=False, threads=False, timeout=15)
        intraday = yf.download(symbol, period="60d", interval="4h", auto_adjust=True,
                               progress=False, threads=False, timeout=15)
        for frame in (daily, intraday):
            if isinstance(frame.columns, pd.MultiIndex):
                frame.columns = frame.columns.get_level_values(0)
        d = analyze_frame(daily, "일봉")
        h = analyze_frame(intraday, "4시간봉")
        if not d["ok"] or not h["ok"]:
            return None
        # Strict requested mode: all three conditions must hold on BOTH timeframes.
        matched = d["all"] and h["all"]
        return {
            "symbol": symbol, "daily_rsi": round(d["rsi"], 1), "4h_rsi": round(h["rsi"], 1),
            "daily_div": d["divergence"], "4h_div": h["divergence"],
            "daily_conv": d["convergence"], "4h_conv": h["convergence"],
            "matched": matched
        }
    except Exception:
        return None

with st.sidebar:
    st.header("스캔 설정")
    market_choice = st.multiselect("시장", ["KRX", "NASDAQ", "NYSE"], default=["KRX", "NASDAQ", "NYSE"])
    max_symbols = st.select_slider("이번 실행에서 검사할 최대 종목 수", options=[100, 250, 500, 1000, 2000, 5000, 10000, 20000], value=10000)
    workers = st.slider("동시 요청 수", 1, 8, 4)
    st.caption("전체 상장 종목을 선택해도 데이터 제공처의 호출 제한 때문에 여러 번 나눠 검사하는 것을 권장합니다.")

if "results" not in st.session_state:
    st.session_state.results = pd.DataFrame()
if "scan_time" not in st.session_state:
    st.session_state.scan_time = None

c1, c2, c3 = st.columns(3)
c1.metric("시간 기준", "일봉 + 4시간봉")
c2.metric("필수 조건", "3개 모두 충족")
c3.metric("대상 시장", "한국 + 미국")

st.info("엄격한 동시 충족 모드: RSI ≤ 30, 상승 다이버전스, 수렴 조정이 **일봉과 4시간봉 각각에서 모두 확인된 종목만** 최종 결과에 표시합니다.")

if st.button("🔎 전체 종목 스캔 시작", type="primary", use_container_width=True):
    try:
        with st.spinner("거래소 상장 종목 목록을 불러오는 중..."):
            universe = load_universe()
            universe = universe[universe["market"].isin(market_choice)]
            universe = universe.head(max_symbols)
        st.write(f"검사 대상: **{len(universe):,}개**")
        rows = []
        progress = st.progress(0)
        status = st.empty()
        items = universe["symbol"].tolist()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(fetch_symbol, s): s for s in items}
            done = 0
            for future in as_completed(futures):
                done += 1
                result = future.result()
                if result:
                    rows.append(result)
                if done % 5 == 0 or done == len(items):
                    progress.progress(done / max(1, len(items)))
                    status.write(f"데이터 분석 중... {done:,}/{len(items):,} · 후보 {sum(x['matched'] for x in rows):,}")
        res = pd.DataFrame(rows)
        if not res.empty:
            res = res[res["matched"]].sort_values(["daily_rsi", "4h_rsi"])
        st.session_state.results = res
        st.session_state.scan_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    except Exception as e:
        st.error(f"스캔 실패: {e}")

st.subheader("🎯 세 조건 동시 충족 종목")
if st.session_state.scan_time:
    st.caption(f"마지막 스캔: {st.session_state.scan_time}")
res = st.session_state.results
if res.empty:
    st.write("아직 결과가 없습니다. 왼쪽에서 시장과 검사 수를 선택한 뒤 스캔을 시작하세요.")
else:
    st.success(f"조건을 모두 충족한 종목 {len(res)}개")
    display = res.rename(columns={
        "symbol":"티커", "daily_rsi":"일봉 RSI", "4h_rsi":"4시간 RSI",
        "daily_div":"일봉 상승 다이버전스", "4h_div":"4시간 상승 다이버전스",
        "daily_conv":"일봉 수렴", "4h_conv":"4시간 수렴"
    })
    display = display.drop(columns=["matched"], errors="ignore")
    st.dataframe(display, use_container_width=True, hide_index=True)
    st.download_button("결과 CSV 다운로드", display.to_csv(index=False).encode("utf-8-sig"),
                       file_name="rsi_reversal_radar_results.csv", mime="text/csv")

with st.expander("탐지 로직과 데이터 한계"):
    st.markdown("""
- **RSI:** Wilder 방식 RSI(14), 최신 봉의 RSI가 30 이하.
- **상승 다이버전스:** 좌우 3개 봉으로 확정된 최근 두 저점에서 가격은 낮은 저점, RSI는 높은 저점.
- **수렴 조정:** 최근 두 확정 고점은 낮아지고 최근 두 확정 저점은 높아지며, 스윙 폭이 이전보다 15% 이상 축소.
- 위 세 조건을 **일봉과 4시간봉 양쪽에서 모두** 만족해야 결과에 포함합니다.
- 피벗은 오른쪽 3개 봉이 지나야 확정되므로 신호가 늦게 표시됩니다.
- 4시간 데이터의 이용 가능 기간과 시각은 Yahoo Finance의 제공 범위에 따릅니다. 미국/한국 시장의 모든 종목에 대해 완전한 실시간·무제한 스캔을 보장하지 않습니다.
- 본 도구는 정보 제공용 기술적 스크리너이며 투자 권유가 아닙니다.
""")
