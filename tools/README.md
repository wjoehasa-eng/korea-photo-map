# 개발용 스크립트

- `verify_v21.py` — Playwright로 앱을 띄워 v2.1 동작을 검증합니다.
  데스크톱(1280×900)·모바일(390×844)에서 콘솔 에러 0건, 예시 채우기, 발자취 동선(경로선·번호 마커·누적 km·재생/일시정지/속도/초기화),
  태그 필터, 포스터, 룰렛, 드라이브 설정 모달, 여러 지역 사진 일괄 분류(EXIF GPS/날짜 묶음 → 한 번에 저장)를 확인하고
  스크린샷을 `shots/` 에 남깁니다.
  ```bash
  pip install playwright pillow && playwright install chromium
  python3 tools/verify_v21.py local     # 저장소 루트를 http 로 띄워 검증
  python3 tools/verify_v21.py live      # 배포된 페이지 검증
  KPM_SHOTS=./shots python3 tools/verify_v21.py local
  ```
- `make_icons.py` — 앱 아이콘 PNG를 다시 그립니다(파스텔 지도 + 핀 + 사진 카드).
  ```bash
  python3 tools/make_icons.py    # icons/icon-192.png · icon-512.png · icon-maskable-512.png
  ```

> 행정구역 경계 데이터는 v2.1부터 `index.html` 안에 들어 있습니다(단일 파일 구조).
> 경계를 새로 만들 때는 통계청(KOSTAT) 2018 TopoJSON을 SVG path로 변환해 `window.__REGIONS_DATA__` 를 갱신하면 됩니다.
