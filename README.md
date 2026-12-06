# RSI Reversal Radar

한국(KRX) 및 미국(NASDAQ/NYSE) 상장 종목을 대상으로 아래 조건을 **일봉과 4시간봉 각각에서 모두** 만족하는 종목을 찾는 Streamlit 스크리너입니다.

1. RSI(14) ≤ 30
2. 상승 다이버전스: 최근 확정 피벗 저점 2개에서 가격은 lower low, RSI는 higher low
3. 수렴 조정: 최근 확정 피벗 고점은 낮아지고 피벗 저점은 높아지며, 스윙 폭이 15% 이상 축소

## 실행 방법

Python 3.10 이상 권장.

```bash
python -m venv .venv
# macOS/Linux
source .venv/bin/activate
# Windows
.venv\Scripts\activate

pip install -r requirements.txt
streamlit run app.py
```

브라우저에서 Streamlit이 안내하는 로컬 주소를 엽니다.

## GitHub에 올리기

저장소 `rsi-reversal-radar`에서 **Add file → Upload files**를 선택하고 이 프로젝트의 파일들을 업로드한 뒤 Commit changes를 누릅니다.

## Streamlit Community Cloud 배포

1. GitHub에 파일을 커밋합니다.
2. https://share.streamlit.io 에서 GitHub 계정으로 로그인합니다.
3. New app을 선택하고 저장소/브랜치/`app.py`를 지정합니다.
4. Deploy를 누릅니다.

## 중요한 데이터 및 범위 제한

- 가격 데이터는 `yfinance`를 통해 Yahoo Finance에서 조회합니다. Yahoo Finance는 비공식 데이터 접근 경로이며, 이용 가능 여부·정확도·호출 제한·지연은 보장되지 않습니다.
- 4시간봉은 제공 기간이 짧습니다(일반적으로 최근 약 60일). 데이터 공급처 정책에 따라 달라질 수 있습니다.
- 한국 종목 티커 변환은 FinanceDataReader 상장 목록의 시장 정보를 이용합니다. 공급처의 종목 코드/시장 분류가 바뀌면 일부 심볼이 누락될 수 있습니다.
- 초기 설정은 최대 500개 종목을 검사합니다. 전체 시장 스캔은 매우 많은 데이터 요청이 필요해 시간 초과 또는 호출 제한이 발생할 수 있습니다. 여러 번 나누어 실행하거나 유료 데이터 API를 연결하는 것이 좋습니다.
- 일봉과 4시간봉 모두에서 세 조건을 동시에 요구하므로 신호가 드물 수 있습니다.
- 피벗 기반 다이버전스/수렴은 오른쪽 3개 봉이 완성된 뒤 확정됩니다. 이는 신호 지연을 의미하며, 실시간 예측이 아닙니다.
- 본 소프트웨어는 교육·정보 제공 목적이며 투자 조언이 아닙니다. 매매 전 데이터와 차트를 직접 확인하세요.

## 알고리즘 조정

`app.py`의 `analyze_frame()`에서 피벗 폭(현재 좌우 3봉), RSI 기간(14), 수렴 폭 축소 기준(15%)을 조정할 수 있습니다.
