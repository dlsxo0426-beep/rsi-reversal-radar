import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import numpy as np
import pandas as pd
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="RSI Reversal Radar", page_icon="📡", layout="wide")

st.markdown("""
<style>
.block-container {padding-top: 1.4rem; max-width: 1500px;}
.small-muted {color: #94a3b8; font-size: .85rem;}
</style>
""", unsafe_allow_html=True)

st.title("📡 RSI Reversal Radar")
st.caption("한국 + 미국 · 일봉 + 4시간봉 · RSI 과매도 + 상승 다이버전스 + 수렴 조정")

DB_FILE = "radar_history.db"


@st.cache_data(ttl=86400, show_spinner=False)
def load_universe():
    """거래소 상장 종목 목록 불러오기."""
    import FinanceDataReader as fdr

    frames = []
    for market in ["KRX", "NASDAQ", "NYSE"]:
        try:
            df = fdr.StockListing(market)
            if df is None or df.empty:
                continue

            code_col = "Code" if "Code" in df.columns else (
                "Symbol" if "Symbol" in df.columns else None
            )
            name_col = "Name" if "Name" in df.columns else code_col
            if not code_col:
                continue

            part = pd.DataFrame({
                "symbol": df[code_col].astype(str).str.strip(),
                "name": df[name_col].astype(str).str.strip(),
                "market": market
            })

            if market == "KRX":
                part["symbol"] = part["symbol"].apply(
                    lambda x: x.zfill(6) + ".KS"
                )
                if "Market" in df.columns:
                    kosdaq = df["Market"].astype(str).str.contains(
                        "KOSDAQ", case=False, na=False
                    )
                    part.loc[kosdaq.values, "symbol"] = (
                        df.loc[kosdaq, code_col].astype(str).str.zfill(6) + ".KQ"
                    ).values
                if "Category" in df.columns:
                    keep = ~df["Category"].astype(str).str.contains(
                        "ETF|ETN|리츠", case=False, na=False
                    )
                    part = part.loc[keep.values]
            else:
                part = part[
                    part["symbol"].str.match(
                        r"^[A-Za-z][A-Za-z0-9.\-]*$", na=False
                    )
                ]

            frames.append(part)
        except Exception:
            continue

    if not frames:
        raise RuntimeError(
            "거래소 종목 목록을 가져오지 못했습니다. "
            "네트워크 또는 FinanceDataReader 상태를 확인하세요."
        )

    out = pd.concat(frames, ignore_index=True).drop_duplicates("symbol")
    out = out[out["symbol"].notna() & (out["symbol"] != "")]
    return out.reset_index(drop=True)


def init_history_db():
    with sqlite3.connect(DB_FILE) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS scan_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scan_time TEXT NOT NULL,
                symbol TEXT NOT NULL,
                daily_rsi REAL,
                h4_rsi REAL
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_history_time
            ON scan_history(scan_time)
        """)


def save_history(results, scan_time):
    if results.empty:
        return
    rows = [
        (scan_time, row["symbol"], float(row["daily_rsi"]), float(row["4h_rsi"]))
        for _, row in results.iterrows()
    ]
    with sqlite3.connect(DB_FILE) as conn:
        conn.executemany("""
            INSERT INTO scan_history (scan_time, symbol, daily_rsi, h4_rsi)
            VALUES (?, ?, ?, ?)
        """, rows)


def load_history():
    with sqlite3.connect(DB_FILE) as conn:
        return pd.read_sql_query("""
            SELECT scan_time, symbol, daily_rsi, h4_rsi
            FROM scan_history
            ORDER BY id DESC
            LIMIT 500
        """, conn)


def rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(
        alpha=1 / period, min_periods=period, adjust=False
    ).mean()
    avg_loss = loss.ewm(
        alpha=1 / period, min_periods=period, adjust=False
    ).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def pivot_lows(series, left=3, right=3):
    vals = series.to_numpy(dtype=float)
    found = []
    for i in range(left, len(vals) - right):
        window = vals[i-left:i+right+1]
        if (
            np.isfinite(vals[i])
            and vals[i] == np.nanmin(window)
            and np.sum(window == vals[i]) == 1
        ):
            found.append(i)
    return found


def pivot_highs(series, left=3, right=3):
    vals = series.to_numpy(dtype=float)
    found = []
    for i in range(left, len(vals) - right):
        window = vals[i-left:i+right+1]
        if (
            np.isfinite(vals[i])
            and vals[i] == np.nanmax(window)
            and np.sum(window == vals[i]) == 1
        ):
            found.append(i)
    return found


def analyze_frame(df):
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

    current_rsi = float(rs.iloc[-1])
    oversold = np.isfinite(current_rsi) and current_rsi <= 30

    lp = pivot_lows(low, 3, 3)
    divergence = False
    if len(lp) >= 2:
        a, b = lp[-2], lp[-1]
        if (
            b > a and b < len(rs)
            and np.isfinite(rs.iloc[a]) and np.isfinite(rs.iloc[b])
        ):
            divergence = bool(
                low.iloc[b] < low.iloc[a] and rs.iloc[b] > rs.iloc[a]
            )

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
            narrowing = (
                old_width > 0 and new_width > 0
                and new_width < old_width * 0.85
            )
            convergence = bool(
                upper_falling and lower_rising and narrowing
            )

    return {
        "ok": True,
        "rsi": current_rsi,
        "oversold": oversold,
        "divergence": divergence,
        "convergence": convergence,
        "all": bool(oversold and divergence and convergence)
    }


def fetch_symbol(symbol):
    try:
        daily = yf.download(
            symbol, period="9mo", interval="1d", auto_adjust=True,
            progress=False, threads=False, timeout=15
        )
        intraday = yf.download(
            symbol, period="60d", interval="4h", auto_adjust=True,
            progress=False, threads=False, timeout=15
        )

        for frame in (daily, intraday):
            if isinstance(frame.columns, pd.MultiIndex):
                frame.columns = frame.columns.get_level_values(0)

        d = analyze_frame(daily)
        h = analyze_frame(intraday)
        if not d["ok"] or not h["ok"]:
            return None

        return {
            "symbol": symbol,
            "daily_rsi": round(d["rsi"], 1),
            "4h_rsi": round(h["rsi"], 1),
            "daily_div": d["divergence"],
            "4h_div": h["divergence"],
            "daily_conv": d["convergence"],
            "4h_conv": h["convergence"],
            "matched": bool(d["all"] and h["all"])
        }
    except Exception:
        return None


def run_scan(market_choice, max_symbols, workers):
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
            if result and result["matched"]:
                rows.append(result)
            if done % 5 == 0 or done == len(items):
                progress.progress(done / max(1, len(items)))
                status.write(
                    f"데이터 분석 중... {done:,}/{len(items):,} · "
                    f"조건 충족 {len(rows):,}개"
                )

    result_df = pd.DataFrame(rows)
    if not result_df.empty:
        result_df = result_df.sort_values(["daily_rsi", "4h_rsi"])
    return result_df


init_history_db()

with st.sidebar:
    st.header("스캔 설정")
    market_choice = st.multiselect(
        "시장", ["KRX", "NASDAQ", "NYSE"],
        default=["KRX", "NASDAQ", "NYSE"]
    )
    max_symbols = st.select_slider(
        "이번 실행에서 검사할 최대 종목 수",
        options=[100, 250, 500, 1000, 2000, 5000, 10000, 20000],
        value=250
    )
    workers = st.slider("동시 요청 수", 1, 8, 3)
    st.caption(
        "처음에는 100~500개로 테스트하세요. "
        "종목 수가 많으면 데이터 제공처의 호출 제한이나 시간 초과가 발생할 수 있습니다."
    )
    st.checkbox("15분마다 자동 검색", key="auto_scan")

if "results" not in st.session_state:
    st.session_state.results = pd.DataFrame()
if "scan_time" not in st.session_state:
    st.session_state.scan_time = None
if "last_auto_scan_epoch" not in st.session_state:
    st.session_state.last_auto_scan_epoch = 0

# Streamlit 내장 fragment를 이용한 15분 자동 새로고침
# 외부 streamlit-autorefresh 패키지를 사용하지 않습니다.
@st.fragment(run_every="15m" if st.session_state.auto_scan else None)
def automatic_refresh_trigger():
    if st.session_state.auto_scan:
        st.rerun()

automatic_refresh_trigger()

c1, c2, c3 = st.columns(3)
c1.metric("시간 기준", "일봉 + 4시간봉")
c2.metric("필수 조건", "3개 모두 충족")
c3.metric("대상 시장", "한국 + 미국")

st.info(
    "일봉과 4시간봉 각각에서 RSI ≤ 30, 상승 다이버전스, "
    "수렴 조정 조건을 모두 만족한 종목만 표시합니다."
)

manual_scan = st.button(
    "🔎 전체 종목 스캔 시작",
    type="primary",
    use_container_width=True
)

now_epoch = time.time()
auto_due = (
    st.session_state.auto_scan
    and (
        st.session_state.last_auto_scan_epoch == 0
        or now_epoch - st.session_state.last_auto_scan_epoch >= 15 * 60
    )
)

if manual_scan or auto_due:
    if not market_choice:
        st.warning("검사할 시장을 하나 이상 선택하세요.")
    else:
        if auto_due and not manual_scan:
            st.session_state.last_auto_scan_epoch = now_epoch
            st.info("15분 자동 검색을 시작합니다.")
        try:
            res = run_scan(market_choice, max_symbols, workers)
            scan_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            st.session_state.results = res
            st.session_state.scan_time = scan_time
            st.session_state.last_auto_scan_epoch = time.time()
            save_history(res, scan_time)
            st.success(f"검색 완료: 조건을 충족한 종목 {len(res)}개")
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
        "symbol": "티커",
        "daily_rsi": "일봉 RSI",
        "4h_rsi": "4시간 RSI",
        "daily_div": "일봉 상승 다이버전스",
        "4h_div": "4시간 상승 다이버전스",
        "daily_conv": "일봉 수렴",
        "4h_conv": "4시간 수렴"
    }).drop(columns=["matched"], errors="ignore")
    st.dataframe(display, use_container_width=True, hide_index=True)
    st.download_button(
        "결과 CSV 다운로드",
        display.to_csv(index=False).encode("utf-8-sig"),
        file_name="rsi_reversal_radar_results.csv",
        mime="text/csv"
    )

st.divider()
st.subheader("📚 과거 발견 종목 기록")
history = load_history()
if history.empty:
    st.info("아직 저장된 검색 기록이 없습니다.")
else:
    history_display = history.rename(columns={
        "scan_time": "검색 시간",
        "symbol": "종목 코드",
        "daily_rsi": "일봉 RSI",
        "h4_rsi": "4시간 RSI"
    })
    st.dataframe(
        history_display, use_container_width=True, hide_index=True
    )
    st.download_button(
        "과거 기록 CSV 다운로드",
        history_display.to_csv(index=False).encode("utf-8-sig"),
        file_name="rsi_reversal_history.csv",
        mime="text/csv"
    )

with st.expander("탐지 로직과 데이터 한계"):
    st.markdown("""
- **RSI:** Wilder 방식 RSI(14), 최신 봉의 RSI가 30 이하.
- **상승 다이버전스:** 좌우 3개 봉으로 확정된 최근 두 저점에서 가격은 낮은 저점, RSI는 높은 저점.
- **수렴 조정:** 최근 두 확정 고점은 낮아지고 최근 두 확정 저점은 높아지며, 스윙 폭이 이전보다 15% 이상 축소.
- 위 세 조건을 **일봉과 4시간봉 양쪽에서 모두** 만족해야 결과에 포함합니다.
- 피벗은 오른쪽 3개 봉이 지나야 확정되므로 신호가 늦게 표시됩니다.
- 4시간 데이터의 이용 가능 기간과 시각은 Yahoo Finance 제공 범위에 따릅니다.
- 자동 검색은 앱이 깨어 있고 세션이 유지되는 동안 작동합니다. 앱이 잠들거나 종료되면 자동 검색도 멈춥니다.
- SQLite 기록은 Streamlit Cloud의 재배포·서버 재시작 이후 영구 보존이 보장되지 않습니다.
- 이 도구는 정보 제공용 기술적 스크리너이며 투자 권유가 아닙니다.
""")
