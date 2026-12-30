# 개발용 스크립트

- `verify_v21.py` — Playwright로 앱을 띄워 v2.1 동작을 검증합니다.
  데스크톱(1280×900)·모바일(390×844)에서 콘솔 에러 0건, 예시 채우기, 발자취 기능 제거 확인(v3.1),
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

- `verify_v31.py` — Playwright로 v3.1을 검증합니다(v3.0 리캡 검증을 대체).
  기존 화면 회귀(250개 시·군·구·예시 채우기·타임라인·통계·포스터·룰렛)에 더해,
  헤더 `👣` 버튼·지도 발자취 패널·푸터 문구·안내 항목 0건(발자취 삭제),
  리캡 탭 대시보드(앱 안) 유지·배속 0.5x~4x·반복/1회(마지막 화면 정지 → 다시 재생)·여행 추가로 새 연도 자동 집계,
  공유 범위 UI(전체 기간 / 연도 선택 드롭다운 2020~2030 / 기간 설정 시작일~종료일·실시간 N회·km·겹치는 여행만·0건 안내),
  동선 애니메이션 전용 공유 HTML(아래 대시보드·목록·메모·각주 DOM 0개, 최소 컨트롤, 독립 실행·외부 요청 0·연결 정보 없음),
  요약 이미지 PNG(선택 범위 제목·건수 반영)·옛 스크립트 안내·모바일 390 레이아웃을 확인합니다.
  데이터는 합성(가짜)으로 자체 검증하고, `KPM_RECAP_JSON=<백업.json>` 을 주면 실제 리캡 백업으로 같은 검증을 합니다(그 파일은 커밋하지 않음).
  ```bash
  python3 tools/verify_v31.py local
  KPM_RECAP_JSON=/path/to/backup.json python3 tools/verify_v31.py local
  python3 tools/verify_v31.py live
  ```
