# RSI Reversal Radar - updated

## 적용 방법
1. GitHub 저장소에서 기존 `app.py`를 이 폴더의 `app.py` 내용으로 교체합니다.
2. 기존 `requirements.txt`를 이 폴더의 `requirements.txt` 내용으로 교체합니다.
3. GitHub에 Commit changes 합니다. Streamlit Cloud가 재배포합니다.

## 참고
- 자동 검색은 앱이 실행/접속되어 있는 동안 15분 간격으로 동작합니다.
- Streamlit Cloud가 앱을 절전시키거나 재시작하면 자동 검색이 중단될 수 있습니다.
- SQLite 기록은 재배포나 서버 재시작 후 유지된다고 보장되지 않습니다.
- 전체 시장 수천 종목을 짧은 간격으로 검사하면 Yahoo Finance 호출 제한 또는 시간 초과가 발생할 수 있으므로 100~500개로 먼저 테스트하세요.
