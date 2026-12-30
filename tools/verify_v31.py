#!/usr/bin/env python3
"""여행지도 v3.1 검증 — 로컬/라이브 공용.

사용:
  python3 tools/verify_v31.py local
      저장소 루트를 http 로 띄우고, 가짜(합성) 리캡 데이터 + 가짜 /exec 로 전 기능을 검증합니다.
  KPM_RECAP_JSON=/path/to/backup.json python3 tools/verify_v31.py local
      같은 검증을 실제 리캡 백업 JSON 으로 합니다(그 파일은 커밋하지 않습니다).
  python3 tools/verify_v31.py live
      배포된 https://wjoehasa-eng.github.io/korea-photo-map/ 스모크(탭·빈 상태·콘솔 에러 0).

검증 항목(로컬)
  · 기존 화면 회귀: 250개 시·군·구, 예시 채우기, 타임라인·통계 전환 · 포스터 버튼 유지
  · 👣 발자취 삭제: 헤더 👣 버튼·지도 발자취 패널/레이어·푸터 '발자취' 문구·안내 항목·타임라인 문구 0건
  · 리캡 탭(앱): 대시보드(막대·비교표·KPI·하이라이트) 그대로 · 배속 0.5x~4x · 반복/1회(마지막 화면 정지 → 다시 재생) · 여행 추가/삭제
  · 공유 범위 UI: 전체 기간 / 연도 선택 드롭다운(2020~2030 미래 연도 포함) / 기간 설정(시작일~종료일, 실시간 N회·km, 겹치는 여행만)
    - 0건 연도 선택 → '해당 연도 기록이 아직 없어요' 안내 + 빈 내보내기 차단
  · 공유 HTML = 다크 지도 동선 애니메이션 전용: 대시보드·비교표·KPI·하이라이트·여행목록·메모·각주 DOM 0개,
    최소 컨트롤(재생/일시정지·배속 0.5x/1x/2x/4x·반복/1회)만, 독립 실행(외부 요청 0·콘솔 에러 0·배속·1회·다시 재생·연결 정보 없음)
    - 2024년 선택 시 HTML/이미지 제목·건수 반영 · 기간 설정(2026-01-01~2026-06-30) HTML 건수 일치
  · 공유 요약 이미지 PNG(1080×1350): 선택 범위 제목·건수 반영
  · 옛 Code.gs(리캡 API 없음) 안내 · 이 기기 JSON 백업
  · 모바일 390×844: 가로 넘침 없음, 툴바 겹침 없음, 연도 칩 가로 스크롤, 공유 범위 UI
"""
import http.server
import json
import os
import re
import socketserver
import sys
import threading
import urllib.parse
import time

_LIBS = "/workspace/.local/libs/usr/lib/x86_64-linux-gnu"
if os.path.isdir(_LIBS):
    os.environ["LD_LIBRARY_PATH"] = _LIBS + (":" + os.environ["LD_LIBRARY_PATH"] if os.environ.get("LD_LIBRARY_PATH") else "")

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOT_DIR = os.path.abspath(os.environ.get("KPM_SHOTS", os.path.join(ROOT, "shots")))
PORT = 8825
PORT_SHARE = 8826
LIVE = "https://wjoehasa-eng.github.io/korea-photo-map/"
MOCK_URL = "https://kpm-mock.test/exec"

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f" · {detail}" if detail != "" else ""))


# ── 가짜 /exec (Code.gs v3.0) ─────────────────────────────────────
class MockExec:
    def __init__(self, data, old_script=False):
        self.old = old_script
        self.calls = []
        self.places = [dict(p) for p in data["places"]]
        self.trips = [dict(t) for t in data["trips"]]
        self.years = [dict(y) for y in data["years"]]

    def origin(self):
        for p in self.places:
            if p.get("origin"):
                return p
        return None

    def handle(self, payload):
        a = payload.get("action", "ping")
        self.calls.append(a)
        if a == "ping":
            return {"ok": True, "app": "korea-photo-map", "version": "3.0", "title": "[mock]", "trips": 0, "photos": 0, "regions": 0, "photoFolder": True}
        if a == "list":
            return {"ok": True, "app": "korea-photo-map", "version": "3.0", "trips": [], "photos": [], "regions": []}
        if a == "recapList":
            if self.old:
                return {"ok": False, "error": "알 수 없는 action 입니다: recapList"}
            return {"ok": True, "app": "korea-photo-map", "version": "3.0", "origin": self.origin(),
                    "places": self.places, "trips": self.trips, "years": self.years}
        if a == "recapSaveTrip":
            t = payload.get("trip") or {}
            self.trips = [x for x in self.trips if x.get("id") != t.get("id")] + [t]
            pl = payload.get("place") or []
            if isinstance(pl, dict):
                pl = [pl]
            for p in list(pl) + ([payload["origin"]] if payload.get("origin") else []):
                if p:
                    self.places = [x for x in self.places if x.get("full") != p.get("full")] + [p]
            return {"ok": True, "trip": t}
        if a == "recapDeleteTrip":
            self.trips = [x for x in self.trips if x.get("id") != payload.get("id")]
            return {"ok": True, "deleted": payload.get("id")}
        if a == "recapImport":
            if payload.get("mode") == "replace":
                self.trips, self.places, self.years = [], [], []
            for p in payload.get("places") or []:
                self.places = [x for x in self.places if x.get("full") != p.get("full")] + [p]
            for y in payload.get("years") or []:
                self.years = [x for x in self.years if str(x.get("year")) != str(y.get("year"))] + [y]
            for t in payload.get("trips") or []:
                self.trips = [x for x in self.trips if x.get("id") != t.get("id")] + [t]
            return {"ok": True, "mode": payload.get("mode", "merge"), "trips": len(payload.get("trips") or []),
                    "places": len(payload.get("places") or []), "years": len(payload.get("years") or [])}
        return {"ok": True}


def install_mock(context, mock):
    def handler(route):
        if route.request.method == "OPTIONS":
            route.fulfill(status=204, headers={"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*", "Access-Control-Allow-Methods": "POST,GET,OPTIONS"})
            return
        try:
            payload = json.loads(route.request.post_data or "{}")
        except Exception:
            payload = {}
        res = mock.handle(payload)
        route.fulfill(status=200, content_type="application/json", headers={"Access-Control-Allow-Origin": "*"},
                      body=json.dumps(res, ensure_ascii=False))
    context.route("**/exec", handler)
    context.add_init_script("try{localStorage.setItem('kpm.cloud.url','%s')}catch(e){}" % MOCK_URL)


# ── 합성 데이터 (실제 기록 아님 · 구조 검증용) ────────────────────
def synthetic_data(start_year=2020, end_year=2026):
    origin = {"full": "테스트도 출발시", "short": "출발", "prov": "경기", "region": "수도권",
              "x": 306.8, "y": 355.2, "days": 0, "lab": 1, "dx": 10, "dy": 5, "an": "start", "origin": True}
    places = [
        {"full": "테스트도 가나시", "short": "가나", "prov": "경기", "region": "수도권", "x": 330.0, "y": 360.0, "days": 5, "lab": 1, "dx": 8, "dy": -5, "an": "start", "origin": False},
        {"full": "테스트도 다라군", "short": "다라", "prov": "강원", "region": "강원", "x": 450.0, "y": 300.0, "days": 3, "lab": 1, "dx": 8, "dy": 2, "an": "start", "origin": False},
        {"full": "테스트도 마바시", "short": "마바", "prov": "경남", "region": "경상", "x": 500.0, "y": 650.0, "days": 4, "lab": 1, "dx": 8, "dy": 4, "an": "start", "origin": False},
        {"full": "테스트도 바사군", "short": "바사", "prov": "전북", "region": "충청·전라", "x": 290.0, "y": 600.0, "days": 2, "lab": 1, "dx": -8, "dy": 0, "an": "end", "origin": False},
        {"full": "테스트도 아자시", "short": "아자", "prov": "제주", "region": "제주", "x": 270.0, "y": 900.0, "days": 1, "lab": 1, "dx": 8, "dy": 2, "an": "start", "origin": False},
    ]
    P = [p["full"] for p in places]
    trips, years = [], []
    n = 0
    for y in range(start_year, end_year + 1):
        for k, (mm, pset, km) in enumerate([("02", [P[0]], 60.0 + (y % 5)), ("07", [P[1], P[0]], 420.0 + (y % 3) * 10), ("10", [P[2 + (y % 3)]], 600.0 + (y % 4) * 20)]):
            n += 1
            start = f"{y}-{mm}-1{k}"
            end = f"{y}-{mm}-{1}{k + 1}" if k == 1 else start
            days = 2 if k == 1 else 1
            trips.append({"id": f"rc_s{n:04d}", "start": start, "end": end, "days": days,
                          "region": next(p["region"] for p in places if p["full"] == pset[-1]),
                          "places": pset, "km": km, "straightKm": round(km / 1.2, 1), "photos": 10 + n,
                          "memo": "", "createdAt": "2026-01-01T00:00:00.000Z", "updatedAt": "2026-01-01T00:00:00.000Z"})
        years.append({"year": str(y), "dwl": 100 + (y % 7), "span": 365 + (1 if y % 4 == 0 else 0), "photos": 1000 + (y % 5) * 100})
    return {"origin": origin, "places": [origin] + places, "trips": trips, "years": years}


def load_data():
    path = os.environ.get("KPM_RECAP_JSON")
    if path and os.path.exists(path):
        d = json.load(open(path, encoding="utf-8"))
        return d, "real"
    return synthetic_data(), "synthetic"


def norm_data(d):
    """백업 JSON(또는 합성 데이터)을 mock 응답 형태로 맞춘다."""
    if "places" in d and isinstance(d["places"], list):
        return d
    raise SystemExit("backup JSON must have places[], trips[], years[]")


# ── http 서버 ─────────────────────────────────────────────────────
class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve(directory, port):
    handler = lambda *a, **kw: QuietHandler(*a, directory=directory, **kw)
    socketserver.TCPServer.allow_reuse_address = True
    srv = socketserver.TCPServer(("127.0.0.1", port), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def expected_year_trips(data, year):
    return [t for t in data["trips"] if str(t["start"])[:4] == str(year)]


def collect_errors(page, errors, tag):
    page.on("console", lambda m: errors.append(f"[{tag}] console: {m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(f"[{tag}] pageerror: {e}"))


def api_state(page):
    return page.evaluate("() => { const r = document.getElementById('rcMount').querySelector('.rc-root') || document.getElementById('rcMount'); const s = r.__rc.state; return {year:s.year, playing:s.playing, finished:s.finished, idx:s.idx, len:s.list.length, loop:s.loop, speed:s.speed, active:s.active}; }")


def api_elapsed(page):
    return page.evaluate("() => { const r = document.getElementById('rcMount').querySelector('.rc-root') || document.getElementById('rcMount'); return r.__rc.elapsed(); }")


# ── 데스크톱 ──────────────────────────────────────────────────────
def share_payload_from_html(html_text):
    m = re.search(r"recapBoot\(document\.getElementById\('rcRoot'\), (\{.*\}), \{ standalone: true \}\);", html_text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except Exception:
        return None


def expected_range_trips(data, a, b):
    # 선택 기간과 하루라도 겹치는 여행 (시작일 <= 종료일 && 여행 끝 >= 시작일)
    return [t for t in data["trips"] if str(t["start"]) <= b and str(t.get("end") or t["start"]) >= a]


def share_payload_checks(tag, h, expect_trip_count):
    pl = share_payload_from_html(h)
    check(f"[{tag}] 공유 데이터 파싱", bool(pl), "")
    if not pl:
        return None
    check(f"[{tag}] 공유 trips 건수 일치", len(pl.get("trips") or []) == expect_trip_count, f"{len(pl.get('trips') or [])}/{expect_trip_count}")
    keys_ok = all(set(t.keys()) == {"p", "r", "dl"} for t in pl.get("trips") or [])
    check(f"[{tag}] trips 최소 필드(p·r·dl)만", keys_ok, sorted((pl.get("trips") or [{}])[0].keys()) if pl.get("trips") else None)
    blob = json.dumps(pl, ensure_ascii=False)
    check(f"[{tag}] 공유 데이터에 통계·메모·연도 없음", ("years" not in pl) and ("memo" not in blob) and ("sk" not in blob) and ("ph" not in blob) and ("excerpt" not in blob), sorted(pl.keys()))
    scope = pl.get("scope") or {}
    check(f"[{tag}] scope 요약(횟수·km)", scope.get("trips") == expect_trip_count and "km" in scope, scope)
    pkeys = all(set(v.keys()) <= {"short", "prov", "reg", "x", "y", "lab", "dx", "dy", "an"} for v in (pl.get("places") or {}).values())
    check(f"[{tag}] places 최소 필드", pkeys)
    return pl


def run_standalone(browser, html_path, expect, errors, shot_name, viewport=(1280, 900), do_speed=True, do_loop=True):
    """공유용 단일 HTML을 따로 열어 '다크 지도 동선 애니메이션 + 최소 컨트롤'만 있는지 확인한다."""
    base = os.path.dirname(html_path)
    srv = serve(base, PORT_SHARE)
    try:
        ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, accept_downloads=True)
        page = ctx.new_page()
        collect_errors(page, errors, "S")
        reqs = []
        page.on("request", lambda r: reqs.append(r.url))
        page.goto(f"http://127.0.0.1:{PORT_SHARE}/{os.path.basename(html_path)}", wait_until="load")
        page.wait_for_selector(".rc-toolbar", timeout=10000)
        page.wait_for_timeout(900)
        ext = [u for u in reqs if not u.startswith(f"http://127.0.0.1:{PORT_SHARE}/")]
        check("[S] 공유 HTML: 외부 요청 0건", len(ext) == 0, ext[:3])
        # 최소 컨트롤만: 재생/일시정지 · 배속 0.5x/1x/2x/4x · 반복/1회
        btns = page.eval_on_selector_all(".rc-toolbar button", "els => els.map(e => e.textContent.trim())")
        check("[S] 공유 HTML: 최소 컨트롤만", btns == ["⏸ 일시정지", "0.5x", "1x", "2x", "4x", "🔁 반복", "⏹ 1회"], btns)
        check("[S] 공유 HTML: 연도 칩·소리 버튼 없음", page.query_selector("[data-rc=yearSeg]") is None and page.query_selector("[data-rc=sound]") is None)
        # 아래쪽 상세 데이터 DOM 0개
        dom = page.evaluate("""() => ({
          dash: document.querySelectorAll('.rc-dash').length, bar: document.querySelectorAll('.rc-bar-row').length,
          barCard: document.querySelectorAll('.rc-card').length, cmp: document.querySelectorAll('.rc-cmp').length,
          kpi: document.querySelectorAll('.rc-kpi').length, hl: document.querySelectorAll('.rc-hl-card').length,
          trips: document.querySelectorAll('.rc-trips, .rc-trip-row').length, foot: document.querySelectorAll('.rc-foot').length,
          dashHead: document.querySelectorAll('.rc-dash-head').length, legend: document.querySelectorAll('.rc-legend').length
        })""")
        zero = all(dom[k] == 0 for k in ["dash", "bar", "barCard", "cmp", "kpi", "hl", "trips", "foot", "dashHead"])
        check("[S] 공유 HTML: 대시보드·비교표·KPI·하이라이트·여행목록·각주 DOM 0개", zero, dom)
        check("[S] 공유 HTML: 지도 범례 있음", dom["legend"] == 1, dom["legend"])
        check("[S] 공유 HTML: 제목", page.inner_text("[data-rc=title]") == expect["title"], page.inner_text("[data-rc=title]") + " / " + expect["title"])
        check("[S] 공유 HTML: 배지(총 횟수·거리)", page.inner_text("[data-rc=chip]") == expect["chip"], page.inner_text("[data-rc=chip]") + " / " + expect["chip"])
        check("[S] 공유 HTML: 지도 동선 아크 렌더", page.eval_on_selector_all("[data-rc=arc] path", "e=>e.length") > 0)
        # 지도가 화면 가운데쯤에 있는지(가로 중앙)
        box = page.evaluate("() => { const r = document.querySelector('[data-rc=stage]').getBoundingClientRect(); return {x:r.x, w:r.width, cx:r.x + r.width/2, vw: window.innerWidth, h:r.height, sh: document.documentElement.scrollHeight}; }")
        check("[S] 공유 HTML: 지도 화면 가운데 배치", abs(box["cx"] - box["vw"] / 2) <= 6, {k: (round(v) if isinstance(v, float) else v) for k, v in box.items()})
        # 읽기 전용: 데이터 관리/공유 버튼 없음
        check("[S] 공유 HTML: 읽기 전용(시트·공유 UI 없음)", len(page.query_selector_all("#rcShareCard, #rcDataCard, #rcAddTrip, #rcReload, #rcShareHtml")) == 0)
        root = "document.getElementById('rcRoot')"
        if do_speed:
            page.click('[data-rc=speedSeg] button[data-speed="1"]')
            t0 = time.time(); page.wait_for_timeout(700)
            ea = page.evaluate(f"() => {root}.__rc.elapsed()"); dt1 = time.time() - t0
            page.click('[data-rc=speedSeg] button[data-speed="4"]')
            t0 = time.time(); page.wait_for_timeout(250)
            eb = page.evaluate(f"() => {root}.__rc.elapsed()"); dt4 = time.time() - t0
            rate1, rate4 = ea / dt1, eb / dt4
            check("[S] 공유 HTML: 배속 4x가 1x보다 빠름(≈4배)", rate4 > rate1 * 2.2, f"1x={rate1:.2f}x 4x={rate4:.2f}x (elapsed {ea:.0f}/{eb:.0f})")
            check("[S] 공유 HTML: 0.5x 버튼 존재", page.is_visible('[data-rc=speedSeg] button[data-speed="0.5"]'))
        if do_loop:
            if not do_speed:
                page.click('[data-rc=speedSeg] button[data-speed="4"]')  # 1회 완주까지 기다리는 시간을 줄인다
                page.wait_for_timeout(60)
            page.click('[data-rc=loopSeg] button[data-loop="0"]')
            page.wait_for_function("() => document.querySelector('[data-rc=play]').textContent.includes('다시 재생')", timeout=60000)
            st = page.evaluate(f"() => {{ const s = {root}.__rc.state; return {{playing:s.playing, finished:s.finished, idx:s.idx, len:s.list.length}}; }}")
            check("[S] 공유 HTML: 1회 모드 마지막 화면 정지", st["finished"] and (not st["playing"]) and st["idx"] == st["len"] - 1, st)
            page.click("[data-rc=play]")
            page.wait_for_timeout(150)
            st2 = page.evaluate(f"() => {{ const s = {root}.__rc.state; return {{playing:s.playing, finished:s.finished, idx:s.idx}}; }}")
            check("[S] 공유 HTML: 다시 재생 동작", st2["playing"] and (not st2["finished"]) and st2["idx"] == 0, st2)
        page.wait_for_timeout(300)
        page.screenshot(path=os.path.join(SHOT_DIR, shot_name))
        check(f"[S] 공유 HTML 스크린샷 {shot_name}", os.path.exists(os.path.join(SHOT_DIR, shot_name)))
        ctx.close()
    finally:
        srv.shutdown()
        srv.server_close()


def run_desktop(browser, url, data, errors):
    years = sorted(set([str(t["start"])[:4] for t in data["trips"]]) | set(str(y["year"]) for y in data["years"]))
    latest = years[-1]
    mock = MockExec(data)
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)
    install_mock(ctx, mock)
    page = ctx.new_page()
    collect_errors(page, errors, "D")
    page.goto(url, wait_until="load")
    page.wait_for_selector("#map .region", timeout=20000)
    page.wait_for_timeout(800)

    # ── 기존 화면 회귀 ──
    check("[D] 시·군·구 250개 렌더", page.eval_on_selector_all("#map .region", "e => e.length") == 250)
    check("[D] 기존 탭 3개 + 리캡 탭", page.eval_on_selector_all("#viewTabs .view-tab", "e => e.length") == 4)
    # ── 👣 발자취 삭제 확인 ──
    top_txt = page.inner_text(".topbar")
    foot_txt = page.inner_text(".site-foot")
    check("[D] 헤더 👣 발자취 버튼 0건", page.query_selector("#btnTrail") is None and "👣" not in top_txt and "발자취" not in top_txt)
    check("[D] 지도 발자취 패널·레이어 0건", page.query_selector("#trailPanel, #trail-layer, #trailGrad") is None)
    check("[D] 푸터 '발자취' 문구 0건", ("발자취" not in foot_txt) and ("👣" not in foot_txt), foot_txt.replace("\n", " ")[-60:])
    check("[D] 포스터 버튼 유지", page.is_visible("#btnPoster"))
    # 안내 모달에 발자취 항목 없음
    page.click("#btnMenu")
    page.click('#menu button[data-act="about"]')
    page.wait_for_timeout(250)
    about_txt = page.inner_text("#aboutOverlay")
    check("[D] 안내 모달: 발자취 항목 없음 · v3.1", ("발자취" not in about_txt) and ("👣" not in about_txt) and ("v3.1" in about_txt), about_txt[:40].replace("\n", " "))
    page.click("#aboutClose")
    page.wait_for_timeout(150)

    page.click("#btnMenu")
    page.click('#menu button[data-act="sample"]')
    page.wait_for_function("() => Number(document.getElementById('visitedCount').textContent) > 0", timeout=20000)
    page.wait_for_timeout(700)
    check("[D] 예시 채우기 동작(기존)", int(page.inner_text("#visitedCount")) >= 15, page.inner_text("#visitedCount"))
    check("[D] 예시 채운 뒤에도 발자취 UI 0건", page.query_selector("#btnTrail, #trailPanel, #trail-layer, .trail-panel") is None)
    page.click('#viewTabs button[data-view="timeline"]')
    page.wait_for_timeout(600)
    check("[D] 타임라인 렌더(기존)", page.eval_on_selector_all("#timelineView .tl-card", "e=>e.length") > 0)
    check("[D] 타임라인 문구에 '발자취' 없음", "발자취" not in page.inner_text("#timelineView"))
    page.click('#viewTabs button[data-view="stats"]')
    page.wait_for_timeout(400)
    check("[D] 통계 렌더(기존)", len(page.inner_text("#statsView").strip()) > 20)
    page.click('#viewTabs button[data-view="map"]')
    page.wait_for_timeout(400)
    page.screenshot(path=os.path.join(SHOT_DIR, "v31-desktop-map-regression.png"))
    check("[D] 기존 지도 화면 스크린샷", os.path.exists(os.path.join(SHOT_DIR, "v31-desktop-map-regression.png")))

    # ── 포스터·룰렛 회귀 ──
    page.click("#btnPoster")
    page.wait_for_selector("#posterOverlay:not([hidden])")
    page.wait_for_timeout(700)
    check("[D] 포스터 미리보기 캔버스(기존)", page.eval_on_selector("#posterPreview", "c => c.width") == 800)
    sub_val = page.eval_on_selector("#posterSubInput", "e=>e.value")
    sub_ph = page.eval_on_selector("#posterSubInput", "e=>e.placeholder")
    check("[D] 포스터 문구에 '발자취' 없음", ("발자취" not in sub_val) and ("발자취" not in sub_ph), sub_val + " / " + sub_ph)
    page.click("#posterClose")
    page.wait_for_timeout(250)
    page.click("#btnRoulette")
    page.wait_for_selector("#rouletteOverlay:not([hidden])")
    page.click("#rouletteSpin")
    page.wait_for_timeout(1600)
    rpick = page.inner_text("#rouletteName")
    check("[D] 룰렛 추첨 결과(기존)", bool(rpick) and rpick != "🎲", rpick)
    page.click("#rouletteClose")
    page.wait_for_timeout(250)

    # ── 리캡 탭: 시트에서 불러오기 ──
    page.click('#viewTabs button[data-view="recap"]')
    page.wait_for_selector("#recapView .rc-toolbar", timeout=20000)
    page.wait_for_timeout(1200)
    ybtns = page.eval_on_selector_all("[data-rc=yearSeg] button", "els => els.map(e => ({y:e.dataset.year, txt:e.textContent, on:e.classList.contains('on')}))")
    check("[D] 연도 칩 = 연도 수 + 전체", [b["y"] for b in ybtns] == list(reversed(years)) + ["all"], [b["txt"] for b in ybtns])
    check("[D] 전체 라벨에 기간 표시", (years[0] + "–" + years[-1]) in ybtns[-1]["txt"], ybtns[-1]["txt"])
    check("[D] 기본 선택 = 최신 연도", ybtns[0]["y"] == latest and ybtns[0]["on"], ybtns[0])
    lt = expected_year_trips(data, latest)
    exp_chip = f"{len(lt)}회 · {round(sum(float(t['km']) for t in lt)):,} km"
    check("[D] 칩 = 횟수·거리", page.inner_text("[data-rc=chip]") == exp_chip, page.inner_text("[data-rc=chip]") + " / " + exp_chip)
    check("[D] 제목 = 최신연도 Recap", page.inner_text("[data-rc=title]") == f"{latest} Recap", page.inner_text("[data-rc=title]"))
    check("[D] 시트 출처 표시", "시트에서 불러옴" in page.inner_text("#rcSourcePill"), page.inner_text("#rcSourcePill"))
    page.wait_for_timeout(1200)
    n_arc = page.eval_on_selector_all("[data-rc=arc] path", "e=>e.length")
    check("[D] 동선 아크 그려짐(리캡)", n_arc > 0, n_arc)
    check("[D] 진행 바 움직임", page.eval_on_selector("[data-rc=prog]", "e=>parseFloat(e.style.width)||0") > 0)
    page.screenshot(path=os.path.join(SHOT_DIR, "v31-desktop-recap-top.png"))
    check("[D] 리캡 상단 스크린샷", os.path.exists(os.path.join(SHOT_DIR, "v31-desktop-recap-top.png")))

    # 여행 0회인 해(있다면): 칩·비교표에 남고, 눌러도 안전하게 빈 상태를 보여 준다
    empty_years = [y for y in years if not expected_year_trips(data, y)]
    if empty_years:
        ey = empty_years[0]
        page.click(f'[data-rc=yearSeg] button[data-year="{ey}"]')
        page.wait_for_timeout(300)
        check("[D] 0회인 해: 칩 0회·0km 안전", page.inner_text("[data-rc=chip]").startswith("0회"), page.inner_text("[data-rc=chip]"))
        check("[D] 0회인 해: 제목", page.inner_text("[data-rc=title]") == f"{ey} Recap")
        ey_photos = next((int(y["photos"]) for y in data["years"] if str(y["year"]) == ey), 0)
        tick = page.inner_text("[data-rc=tkDate]") + " " + page.inner_text("[data-rc=tkRoute]")
        check("[D] 0회인 해: 위치 기록 없음 안내", "위치 기록이 없는 해예요" in tick and f"사진 {ey_photos:,}장" in tick, tick)
        check("[D] 0회인 해: 하이라이트에 안내", "위치 기록이 없는 해예요" in page.inner_text(".rc-dash"))
        check("[D] 0회인 해: 재생 버튼 비활성", page.eval_on_selector("[data-rc=play]", "e=>e.disabled"))
        page.screenshot(path=os.path.join(SHOT_DIR, "v31-desktop-recap-empty-year.png"))
        page.click(f'[data-rc=yearSeg] button[data-year="{latest}"]')
        page.wait_for_timeout(200)

    # 앱 대시보드(리캡 탭 안)는 그대로 — 공유 파일에서만 제외
    check("[D] 앱 대시보드: 막대 = 연도 수", page.eval_on_selector_all(".rc-bar-row", "e=>e.length") == len(years), page.eval_on_selector_all(".rc-bar-row", "e=>e.length"))
    check("[D] 앱 대시보드: 비교표 열 = 연도 수", page.eval_on_selector_all(".rc-cmp thead th", "e=>e.length") == len(years) + 1)
    check("[D] 앱 대시보드: 비교표 9행(해외 포함)", page.eval_on_selector_all(".rc-cmp tbody tr", "e=>e.length") == 9)
    check("[D] 앱 대시보드: 하이라이트 카드 = 연도 수", page.eval_on_selector_all(".rc-hl-card", "e=>e.length") == len(years))
    check("[D] 앱 대시보드: KPI 3개", page.eval_on_selector_all(".rc-kpi", "e=>e.length") == 3)
    dash_txt = page.inner_text(".rc-dash")
    check("[D] 연도 수에 맞춘 라벨", (f"{len(years)}년 총 여행" in dash_txt) and (len(years) == 3 or "3년 총" not in dash_txt) and ("3년 비교" not in dash_txt))
    check("[D] 연도별 비교 제목", "연도별 비교" in dash_txt or (len(years) == 1 and "정리" in dash_txt))
    page.eval_on_selector(".rc-dash", "e => e.scrollIntoView({block:'start'})")
    page.wait_for_timeout(300)
    page.screenshot(path=os.path.join(SHOT_DIR, "v31-desktop-recap-dash.png"))
    check("[D] 리캡 대시보드 스크린샷", os.path.exists(os.path.join(SHOT_DIR, "v31-desktop-recap-dash.png")))
    page.eval_on_selector(".rc-toolbar", "e => e.scrollIntoView({block:'center'})")
    page.wait_for_timeout(200)

    # ── 배속: 1x vs 4x + 재생 중 전환 ──
    page.click(f'[data-rc=yearSeg] button[data-year="{latest}"]')
    page.click('[data-rc=speedSeg] button[data-speed="1"]')
    page.wait_for_timeout(1000)
    e1 = api_elapsed(page)
    page.click(f'[data-rc=yearSeg] button[data-year="{latest}"]')
    page.click('[data-rc=speedSeg] button[data-speed="4"]')
    page.wait_for_timeout(1000)
    e4 = api_elapsed(page)
    check("[D] 4x가 1x보다 빠름(≈4배)", e4 > e1 * 2.8, f"1x={e1:.0f}ms 4x={e4:.0f}ms")
    check("[D] 배속 버튼 상태(4x)", page.eval_on_selector('[data-rc=speedSeg] button[data-speed="4"]', "e=>e.classList.contains('on') && e.getAttribute('aria-pressed')==='true'"))
    check("[D] 0.5x 버튼 존재", page.is_visible('[data-rc=speedSeg] button[data-speed="0.5"]'))
    # 재생 중 전환: 가상 시계가 끊기지 않고 빨라진다
    page.click(f'[data-rc=yearSeg] button[data-year="{latest}"]')
    page.click('[data-rc=speedSeg] button[data-speed="1"]')
    page.wait_for_timeout(600)
    ea = api_elapsed(page)
    page.click('[data-rc=speedSeg] button[data-speed="4"]')
    page.wait_for_timeout(300)
    eb = api_elapsed(page)
    check("[D] 재생 중 배속 전환 = 이어짐", eb > ea + 600 and eb < ea + 2400, f"before={ea:.0f} after={eb:.0f}")
    page.click('[data-rc=speedSeg] button[data-speed="0.5"]')
    page.wait_for_timeout(200)
    ec = api_elapsed(page)
    st = api_state(page)
    check("[D] 0.5x 전환 시 느려짐", st["speed"] == 0.5 and ec >= eb, f"speed={st['speed']}")

    # ── 1회 모드: 마지막 화면에서 정지 → 다시 재생 ──
    check("[D] 기본 반복 모드 ON", page.eval_on_selector('[data-rc=loopSeg] button[data-loop="1"]', "e=>e.classList.contains('on')"))
    page.click('[data-rc=loopSeg] button[data-loop="0"]')
    page.click('[data-rc=speedSeg] button[data-speed="4"]')
    page.click(f'[data-rc=yearSeg] button[data-year="{latest}"]')
    page.wait_for_function("() => document.querySelector('[data-rc=play]').textContent.includes('다시 재생')", timeout=60000)
    st = api_state(page)
    check("[D] 1회: 마지막 트립에서 정지", st["finished"] and (not st["playing"]) and st["idx"] == st["len"] - 1, st)
    check("[D] 1회: 재생 버튼 '↺ 다시 재생'", "다시 재생" in page.inner_text("[data-rc=play]"), page.inner_text("[data-rc=play]"))
    check("[D] 1회: 진행 바 100%", float(page.eval_on_selector("[data-rc=prog]", "e=>parseFloat(e.style.width)||0")) >= 99.9, page.eval_on_selector("[data-rc=prog]", "e=>e.style.width"))
    exp_arcs = sum(len(t["places"]) for t in lt)
    got_arcs = page.eval_on_selector_all("[data-rc=arc] path", "e=>e.length")
    check("[D] 1회: 전체 동선 아크 유지", got_arcs == exp_arcs and got_arcs > 0, f"{got_arcs}/{exp_arcs}")
    exp_places = set(k for t in lt for k in t["places"])
    got_dots = page.eval_on_selector_all("[data-rc=dot] g", "e=>e.length")
    check("[D] 1회: 방문지 마커 유지", got_dots == len(exp_places), f"{got_dots}/{len(exp_places)}")
    last_trip = lt[-1]
    check("[D] 1회: 마지막 트립 티커", page.inner_text("[data-rc=tkRoute]").endswith(next(p["short"] for p in data["places"] if p["full"] == last_trip["places"][-1])), page.inner_text("[data-rc=tkRoute]"))
    page.wait_for_timeout(600)
    st2 = api_state(page)
    check("[D] 1회: 정지 상태 유지", st2["finished"] and (not st2["playing"]))
    # 다시 재생 → 처음부터
    page.click("[data-rc=play]")
    page.wait_for_timeout(120)
    st3 = api_state(page)
    check("[D] 다시 재생: 처음부터 재생", st3["playing"] and (not st3["finished"]) and st3["idx"] == 0, st3)
    check("[D] 다시 재생 중 버튼 '⏸ 일시정지'", "일시정지" in page.inner_text("[data-rc=play]"), page.inner_text("[data-rc=play]"))
    # 일시정지 → ▶ 재생
    page.click("[data-rc=play]")
    page.wait_for_timeout(100)
    st4 = api_state(page)
    check("[D] 일시정지 후 '▶ 재생'", (not st4["playing"]) and (not st4["finished"]) and page.inner_text("[data-rc=play]").strip() == "▶ 재생", page.inner_text("[data-rc=play]"))
    page.click("[data-rc=play]")
    page.wait_for_timeout(100)

    # ── 반복 모드: 끝나면 처음부터 다시 ──
    page.click('[data-rc=loopSeg] button[data-loop="1"]')
    page.click('[data-rc=speedSeg] button[data-speed="4"]')
    page.click(f'[data-rc=yearSeg] button[data-year="{latest}"]')
    seen_end = False
    wrapped = None
    for _ in range(400):
        st = api_state(page)
        if st["idx"] == st["len"] - 1:
            seen_end = True
        if seen_end and st["playing"] and st["idx"] < 3:
            wrapped = st
            break
        page.wait_for_timeout(100)
    check("[D] 반복: 끝나면 처음부터 다시 재생", bool(wrapped) and (not wrapped["finished"]), wrapped or api_state(page))
    page.click("[data-rc=play]")  # pause
    page.wait_for_timeout(150)

    # ── 여행 추가(다음 해) → 자동 집계 ──
    next_year = str(int(latest) + 1)
    page.click("#rcAddTrip")
    page.wait_for_selector("#rcAddOverlay:not([hidden])")
    page.fill("#rcAddStart", f"{next_year}-01-05")
    page.dispatch_event("#rcAddStart", "change")
    page.fill("#rcAddEnd", f"{next_year}-01-06")
    page.select_option("#rcPlaceSelect", index=1)
    page.click("#rcPlaceAdd")
    chips = page.eval_on_selector_all("#rcPlaceChips .rc-chip", "e=>e.length")
    check("[D] 여행 추가: 장소 칩", chips == 1, chips)
    note = page.inner_text("#rcAddNote")
    check("[D] 여행 추가: 거리 자동 계산 표시", "약" in note and "km" in note, note[:60])
    page.click("#rcAddSave")
    page.wait_for_selector("#rcAddOverlay[hidden]", state="attached", timeout=15000)
    page.wait_for_timeout(700)
    ybtns2 = page.eval_on_selector_all("[data-rc=yearSeg] button", "els => els.map(e => e.dataset.year)")
    check("[D] 2027 연도 칩 자동 추가", next_year in ybtns2 and ybtns2[0] == next_year, ybtns2)
    check("[D] 새 연도 선택됨", api_state(page)["year"] == next_year)
    check("[D] 새 연도 칩 '1회'", page.inner_text("[data-rc=chip]").startswith("1회"), page.inner_text("[data-rc=chip]"))
    check("[D] 막대 수 증가", page.eval_on_selector_all(".rc-bar-row", "e=>e.length") == len(years) + 1)
    check("[D] 비교표에 새 연도 열", (next_year + "년") in page.inner_text(".rc-cmp thead"))
    check("[D] 하이라이트 카드 증가", page.eval_on_selector_all(".rc-hl-card", "e=>e.length") == len(years) + 1)
    check("[D] 전체 라벨 갱신", (years[0] + "–" + next_year) in page.inner_text('[data-rc=yearSeg] button[data-year="all"]'), page.inner_text('[data-rc=yearSeg] button[data-year="all"]'))
    check("[D] 시트에 저장 요청", "recapSaveTrip" in mock.calls and any(str(t["start"]).startswith(next_year) for t in mock.trips))
    page.screenshot(path=os.path.join(SHOT_DIR, "v31-desktop-recap-2027-added.png"))
    # 삭제 → 원복
    page.eval_on_selector("#rcTripList", "e => e.open = true")
    page.wait_for_timeout(200)
    page.click("#rcTripRows .rc-tr-del")
    page.wait_for_selector(".overlay .btn.primary[data-v='1']")
    page.click(".overlay .btn.primary[data-v='1']")
    page.wait_for_timeout(800)
    ybtns3 = page.eval_on_selector_all("[data-rc=yearSeg] button", "els => els.map(e => e.dataset.year)")
    check("[D] 삭제 후 새 연도 칩 사라짐", next_year not in ybtns3, ybtns3)
    check("[D] 삭제 시트 반영", "recapDeleteTrip" in mock.calls and not any(str(t["start"]).startswith(next_year) for t in mock.trips))

    # ════════════════════════════════════════════════════════════
    # 공유 범위 UI: 전체 기간 / 연도 선택 드롭다운 / 기간 설정
    # ════════════════════════════════════════════════════════════
    check("[D] 고정 '2026년만' 버튼 삭제", page.query_selector("#rcScopeYear") is None and "년만" not in page.inner_text("#rcShareCard") and page.query_selector("#rcShareScope") is None)
    opts = page.eval_on_selector_all("#rcShareYear option", "els => els.map(e => ({v:e.value, t:e.textContent.trim()}))")
    opt_vals = [o["v"] for o in opts]
    check("[D] 연도 드롭다운 2020~2030 존재", all(str(y) in opt_vals for y in range(2020, 2031)), f"{opt_vals[0]}~{opt_vals[-1]} ({len(opt_vals)})")
    check("[D] 미래 연도(2027~2030) 미리 존재", all(str(y) in opt_vals for y in (2027, 2028, 2029, 2030)), [v for v in opt_vals if int(v) >= 2027])
    check("[D] 연도 옵션 라벨 'N년'", all(o["t"] == o["v"] + "년" for o in opts), [o["t"] for o in opts[:2]])
    check("[D] 연도 드롭다운 오름차순", opt_vals == sorted(opt_vals), opt_vals[:3])
    # 기본: 플레이어가 고른 최신 연도
    check("[D] 공유 범위 기본 = 최신 연도", page.eval_on_selector("#rcShareYear", "e => e.value") == latest, page.eval_on_selector("#rcShareYear", "e => e.value"))
    note0 = page.inner_text("#rcShareNote")
    check("[D] 공유 안내 기본 문구", ("공유 범위" in note0) and ((latest + "년") in note0) and "전체 기간" not in note0, note0[:90])

    # ── 연도 선택: 2024년(있으면) → HTML·이미지 제목·건수 반영 ──
    ysel = "2024" if ("2024" in opt_vals and expected_year_trips(data, "2024")) else latest
    yt = expected_year_trips(data, ysel)
    ykm = round(sum(float(t["km"]) for t in yt))
    page.select_option("#rcShareYear", ysel)
    page.wait_for_timeout(300)
    note1 = page.inner_text("#rcShareNote")
    check("[D] 연도 선택 → 안내 실시간 갱신", (ysel + "년") in note1 and f"{len(yt)}회 · {ykm:,} km" in note1, note1[:90])
    check("[D] 연도 선택 버튼 강조(연도 모드)", page.eval_on_selector("#rcShareYear", "e => e.closest('.rc-scope-year').classList.contains('on')"))
    page.eval_on_selector("#rcShareCard", "e => e.scrollIntoView({block:'center'})")
    page.wait_for_timeout(250)
    page.screenshot(path=os.path.join(SHOT_DIR, "v31-share-range-ui.png"))
    with page.expect_download(timeout=15000) as dl:
        page.click("#rcShareHtml")
    p_year = os.path.join(SHOT_DIR, f"v31-share-{ysel}.html")
    dl.value.save_as(p_year)
    h_year = open(p_year, encoding="utf-8").read()
    check("[D] HTML 공유 파일 생성", os.path.getsize(p_year) > 30000, os.path.getsize(p_year))
    check("[D] HTML 제목에 선택 연도", ('"title":"' + ysel + ' Recap"') in h_year)
    check("[D] HTML 파일명에 선택 연도", dl.value.suggested_filename == f"여행리캡-{ysel}.html", dl.value.suggested_filename)
    share_payload_checks("D-연도", h_year, len(yt))
    leaks = [x for x in ["script." + "google", "/exec", MOCK_URL, "kpm.cloud", "#s=", "spreadsheet", "recap_trips", "token"] if x in h_year]
    at_wo_css = re.sub(r"@(media|keyframes|supports|font-face|import)", "", h_year)
    has_email = bool(re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}", at_wo_css))
    has_handle = bool(re.search(r"@[A-Za-z0-9_]{4,}", at_wo_css))
    check("[D] HTML: 연결 정보 없음", (not leaks) and (not has_email) and (not has_handle), leaks)
    check("[D] HTML: 외부 링크/스크립트 없음", ("<link" not in h_year) and ("src=" not in h_year) and h_year.count("<script") == 1)
    chip_year = f"{len(yt)}회 · {ykm:,} km"
    run_standalone(browser, p_year, {"title": f"{ysel} Recap", "chip": chip_year}, errors, "v31-share-only-map.png", do_speed=False, do_loop=True)

    # ── 요약 이미지: 선택 연도(2024년) 제목·건수 반영 ──
    page.click("#rcShareImg")
    page.wait_for_selector("#rcImgOverlay:not([hidden])", timeout=15000)
    page.wait_for_function("() => { const i = document.getElementById('rcImgPreview'); return i && i.complete && i.naturalWidth > 0; }", timeout=15000)
    dims = page.eval_on_selector("#rcImgPreview", "i => [i.naturalWidth, i.naturalHeight]")
    check("[D] 요약 이미지 1080×1350", dims == [1080, 1350], dims)
    inote = page.inner_text("#rcImgNote")
    check("[D] 이미지 미리보기 안내: 선택 연도·건수", (ysel + "년") in inote and f"{len(yt)}회" in inote, inote)
    check("[D] 이미지 alt: 선택 연도 제목", f"{ysel} Recap" in (page.get_attribute("#rcImgPreview", "alt") or ""), page.get_attribute("#rcImgPreview", "alt"))
    page.screenshot(path=os.path.join(SHOT_DIR, "v31-desktop-recap-image-modal.png"))
    with page.expect_download(timeout=15000) as dl:
        page.click("#rcImgDownload")
    png = os.path.join(SHOT_DIR, f"v31-share-{ysel}.png")
    dl.value.save_as(png)
    check("[D] PNG 저장", open(png, "rb").read(8) == b"\x89PNG\r\n\x1a\n" and os.path.getsize(png) > 30000, os.path.getsize(png))
    check("[D] PNG 파일명에 선택 연도", dl.value.suggested_filename == f"여행리캡-{ysel}.png", dl.value.suggested_filename)
    page.click("#rcImgClose")

    # ── 전체 기간 ──
    page.click("#rcScopeAll")
    page.wait_for_timeout(250)
    all_trips = data["trips"]
    all_km = round(sum(float(t["km"]) for t in all_trips))
    noteA = page.inner_text("#rcShareNote")
    check("[D] 전체 기간 안내", "전체 기간" in noteA and f"{len(all_trips)}회 · {all_km:,} km" in noteA, noteA[:90])
    with page.expect_download(timeout=15000) as dl:
        page.click("#rcShareHtml")
    p_all = os.path.join(SHOT_DIR, "v31-share-all.html")
    dl.value.save_as(p_all)
    h_all = open(p_all, encoding="utf-8").read()
    share_payload_checks("D-전체", h_all, len(all_trips))
    allyears = sorted(set(str(t["start"])[:4] for t in all_trips))
    all_label = (allyears[0] + "–" + allyears[-1]) if len(allyears) > 1 else allyears[0]
    check("[D] 전체 HTML 제목", ('"title":"' + all_label + ' Recap"') in h_all, all_label)
    run_standalone(browser, p_all, {"title": f"{all_label} Recap", "chip": f"{len(all_trips)}회 · {all_km:,} km"}, errors, "v31-share-all-desktop.png", do_speed=True, do_loop=False)

    # ── 데이터 0건 연도: 안내 + 빈 내보내기 방지 ──
    empty_year = next((y for y in opt_vals if not expected_year_trips(data, y)), None)
    if empty_year:
        page.select_option("#rcShareYear", empty_year)
        page.wait_for_timeout(250)
        noteE = page.inner_text("#rcShareNote")
        check("[D] 0건 연도: 안내 문구", ("해당 연도 기록이 아직 없어요" in noteE) and ((empty_year + "년") in noteE), noteE[:90])
        dl_count = [0]
        page.on("download", lambda d: dl_count.__setitem__(0, dl_count[0] + 1))
        page.click("#rcShareHtml")
        page.wait_for_timeout(800)
        check("[D] 0건 연도: 빈 HTML 내보내기 차단", dl_count[0] == 0, dl_count[0])
        check("[D] 0건 연도: 토스트 안내", "해당 연도 기록이 아직 없어요" in page.inner_text("#toast"), page.inner_text("#toast"))
        page.screenshot(path=os.path.join(SHOT_DIR, "v31-share-empty-year.png"))
    else:
        check("[D] 0건 연도: 안내 문구", False, "데이터에 0건 연도가 없음")

    # ── 기간 설정: 2026-01-01 ~ 2026-06-30 ──
    page.click("#rcScopeRange")
    page.wait_for_timeout(250)
    check("[D] 기간 설정: 패널 열림(date 입력 2개)", page.is_visible("#rcRangePanel") and page.is_visible("#rcRangeStart") and page.is_visible("#rcRangeEnd"))
    d_min = min(str(t["start"]) for t in data["trips"])
    d_max = max(str(t.get("end") or t["start"]) for t in data["trips"])
    rs0, re0 = page.eval_on_selector("#rcRangeStart", "e=>e.value"), page.eval_on_selector("#rcRangeEnd", "e=>e.value")
    check("[D] 기간 설정 기본값 = 데이터 최소~최대", rs0 == d_min and re0 == d_max, (rs0, re0, d_min, d_max))
    page.fill("#rcRangeStart", "2026-01-01")
    page.fill("#rcRangeEnd", "2026-06-30")
    page.wait_for_timeout(400)
    rt = expected_range_trips(data, "2026-01-01", "2026-06-30")
    rkm = round(sum(float(t["km"]) for t in rt))
    check("[D] 기간 설정: 미리보기 N회·km", page.inner_text("#rcRangePreview") == f"{len(rt)}회 · {rkm:,} km", page.inner_text("#rcRangePreview") + f" / {len(rt)}회 · {rkm:,} km")
    noteR = page.inner_text("#rcShareNote")
    check("[D] 기간 설정: 안내 범위 실시간 갱신", ("2026-01-01 ~ 2026-06-30" in noteR) and (f"{len(rt)}회" in noteR) and (f"{rkm:,} km" in noteR), noteR[:100])
    page.eval_on_selector("#rcShareCard", "e => e.scrollIntoView({block:'center'})")
    page.wait_for_timeout(2800)  # 직전 토스트가 사라진 깨끗한 화면
    page.screenshot(path=os.path.join(SHOT_DIR, "v31-share-range-ui.png"))
    with page.expect_download(timeout=15000) as dl:
        page.click("#rcShareHtml")
    p_rng = os.path.join(SHOT_DIR, "v31-share-range.html")
    dl.value.save_as(p_rng)
    h_rng = open(p_rng, encoding="utf-8").read()
    share_payload_checks("D-기간", h_rng, len(rt))
    check("[D] 기간 HTML 제목 = 기간 Recap", '"title":"2026-01-01 ~ 2026-06-30 Recap"' in h_rng)
    check("[D] 기간 HTML: 겹치는 여행만 포함", len(rt) > 0 and len(rt) < len(all_trips) and all(str(t["start"]) <= "2026-06-30" and str(t.get("end") or t["start"]) >= "2026-01-01" for t in rt))
    run_standalone(browser, p_rng, {"title": "2026-01-01 ~ 2026-06-30 Recap", "chip": f"{len(rt)}회 · {rkm:,} km"}, errors, "v31-share-range-desktop.png", do_speed=False, do_loop=False)
    # 기간 설정 요약 이미지
    page.click("#rcShareImg")
    page.wait_for_selector("#rcImgOverlay:not([hidden])", timeout=15000)
    page.wait_for_function("() => { const i = document.getElementById('rcImgPreview'); return i && i.complete && i.naturalWidth > 0; }", timeout=15000)
    inote2 = page.inner_text("#rcImgNote")
    check("[D] 기간 이미지 안내 일치", ("2026-01-01 ~ 2026-06-30" in inote2) and (f"{len(rt)}회" in inote2) and (f"{rkm:,} km" in inote2), inote2)
    with page.expect_download(timeout=15000) as dl:
        page.click("#rcImgDownload")
    png_r = os.path.join(SHOT_DIR, "v31-share-range.png")
    dl.value.save_as(png_r)
    check("[D] 기간 PNG 저장", os.path.getsize(png_r) > 30000 and dl.value.suggested_filename == "여행리캡-2026-01-01~2026-06-30.png", dl.value.suggested_filename)
    page.click("#rcImgClose")

    # ── 이 기기 JSON 내보내기/불러오기 ──
    with page.expect_download(timeout=15000) as dl:
        page.click("#rcExportBtn")
    pj = os.path.join(SHOT_DIR, "v31-backup.json")
    dl.value.save_as(pj)
    bj = json.load(open(pj, encoding="utf-8"))
    check("[D] JSON 백업 내보내기", bj.get("app") == "korea-photo-map-recap" and len(bj["trips"]) == len(data["trips"]), len(bj.get("trips", [])))

    ctx.close()
    return years, latest


# ── 시트 미연결 기기: 빈 상태 → JSON 불러오기 → 이 기기 백업(localStorage) ──
def run_local_import(browser, url, data, errors):
    years = sorted(set([str(t["start"])[:4] for t in data["trips"]]) | set(str(y["year"]) for y in data["years"]))
    latest = years[-1]
    import tempfile
    tmp = os.path.join(SHOT_DIR, "v31-import-test.json")
    payload = {"app": "korea-photo-map-recap", "version": 1, "exportedAt": "2026-12-30T00:00:00.000Z",
               "places": data["places"], "trips": data["trips"], "years": data["years"]}
    json.dump(payload, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    collect_errors(page, errors, "J")
    page.goto(url, wait_until="load")
    page.wait_for_selector("#map .region", timeout=20000)
    page.wait_for_timeout(500)
    page.click('#viewTabs button[data-view="recap"]')
    page.wait_for_selector("#rcEmptyImport", timeout=15000)
    check("[J] 미연결 기기: 빈 상태 안내", page.is_visible("#rcEmptyReload") and "시트에 연결돼 있지 않아요" in page.inner_text("#recapView"))
    page.screenshot(path=os.path.join(SHOT_DIR, "v31-unlinked-empty.png"))
    page.set_input_files("#rcImportInput", tmp)
    page.wait_for_selector("#recapView .rc-toolbar", timeout=15000)
    page.wait_for_timeout(700)
    ybtns = page.eval_on_selector_all("[data-rc=yearSeg] button", "els => els.map(e => e.dataset.year)")
    check("[J] JSON 불러오기 → 연도 칩", ybtns == list(reversed(years)) + ["all"], ybtns)
    check("[J] JSON 불러오기 → 출처 이 기기", "이 기기" in page.inner_text("#rcSourcePill"), page.inner_text("#rcSourcePill"))
    lt = expected_year_trips(data, latest)
    check("[J] JSON 불러오기 → 칩 값", page.inner_text("[data-rc=chip]").startswith(f"{len(lt)}회"), page.inner_text("[data-rc=chip]"))
    # 새로고침 후에도 localStorage 백업으로 유지
    page.reload(wait_until="load")
    page.wait_for_selector("#map .region", timeout=20000)
    page.wait_for_timeout(400)
    page.click('#viewTabs button[data-view="recap"]')
    page.wait_for_selector("#recapView .rc-toolbar", timeout=15000)
    page.wait_for_timeout(500)
    check("[J] 새로고침 후 localStorage 백업 유지", page.eval_on_selector_all(".rc-bar-row", "e=>e.length") == len(years))
    ctx.close()


# ── 옛 Code.gs(리캡 API 없음) + 빈 상태 ──────────────────────────
def run_old_script(browser, url, data, errors):
    mock = MockExec(data, old_script=True)
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    install_mock(ctx, mock)
    page = ctx.new_page()
    collect_errors(page, errors, "O")
    page.goto(url, wait_until="load")
    page.wait_for_selector("#map .region", timeout=20000)
    page.wait_for_timeout(600)
    page.click('#viewTabs button[data-view="recap"]')
    page.wait_for_selector("#rcEmptyReload", timeout=15000)
    txt = page.inner_text("#recapView")
    check("[O] 옛 스크립트: 안내 문구", "새 Code.gs" in txt and "새 버전으로 배포" in txt, txt[:120].replace("\n", " "))
    check("[O] 옛 스크립트: 빈 상태 버튼 4개", len(page.query_selector_all("#rcEmptyReload, #rcEmptyImport, #rcEmptyAdd, #rcEmptyExport")) == 4)
    check("[O] 옛 스크립트: 상태 배지", "배포 전" in page.inner_text("#recapView"))
    page.screenshot(path=os.path.join(SHOT_DIR, "v31-old-script-empty.png"))
    ctx.close()


# ── 모바일 390×844 ──────────────────────────────────────────────
def run_mobile(browser, url, data, errors):
    years = sorted(set([str(t["start"])[:4] for t in data["trips"]]) | set(str(y["year"]) for y in data["years"]))
    latest = years[-1]
    mock = MockExec(data)
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, accept_downloads=True,
                              user_agent="Mozilla/5.0 (Linux; Android 14; SM-S921N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Mobile Safari/537.36")
    install_mock(ctx, mock)
    page = ctx.new_page()
    collect_errors(page, errors, "M")
    page.goto(url, wait_until="load")
    page.wait_for_selector("#map .region", timeout=20000)
    page.wait_for_timeout(700)
    check("[M] 지도 250개", page.eval_on_selector_all("#map .region", "e=>e.length") == 250)
    check("[M] 발자취 버튼·패널 0건", page.query_selector("#btnTrail, #trailPanel, #trail-layer") is None)
    check("[M] 지도 화면 가로 넘침 없음", page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth") <= 1)
    check("[M] 리캡 탭 버튼 보임", page.is_visible('#viewTabs button[data-view="recap"]'))
    page.click('#viewTabs button[data-view="recap"]')
    page.wait_for_selector("#recapView .rc-toolbar", timeout=20000)
    page.wait_for_timeout(1000)
    check("[M] 리캡 가로 넘침 없음", page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth") <= 1,
          page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    # 툴바 겹침 검사
    boxes = page.evaluate("""() => {
      const sel = ['[data-rc=play]', '[data-rc=speedSeg]', '[data-rc=loopSeg]', '[data-rc=yearSeg]'];
      return sel.map(s => { const r = document.querySelector(s).getBoundingClientRect(); return {s, x:r.x, y:r.y, w:r.width, h:r.height}; });
    }""")
    overlap = False
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a, b = boxes[i], boxes[j]
            if a["x"] < b["x"] + b["w"] - 0.5 and b["x"] < a["x"] + a["w"] - 0.5 and a["y"] < b["y"] + b["h"] - 0.5 and b["y"] < a["y"] + a["h"] - 0.5:
                overlap = True
    inside = all(b["x"] >= 0 and b["x"] + b["w"] <= 391 for b in boxes)
    check("[M] 툴바 겹침 없음", not overlap, [(b["s"], round(b["x"]), round(b["y"]), round(b["w"])) for b in boxes])
    check("[M] 툴바 화면 안", inside)
    yseg = page.evaluate("() => { const e = document.querySelector('[data-rc=yearSeg]'); const cs = getComputedStyle(e); return {sw:e.scrollWidth, cw:e.clientWidth, ox:cs.overflowX}; }")
    if len(years) + 1 > 4:
        check("[M] 연도 칩 가로 스크롤(많은 연도)", yseg["ox"] == "auto" and yseg["sw"] > yseg["cw"], yseg)
    else:
        check("[M] 연도 칩 한 줄 유지", yseg["ox"] == "auto" and yseg["sw"] >= yseg["cw"] - 1, yseg)
    # 단계 폭이 화면 안
    stbox = page.evaluate("() => { const r = document.querySelector('[data-rc=stage]').getBoundingClientRect(); return {x:r.x, y:r.y, w:r.width, h:r.height}; }")
    check("[M] 무대 화면 안", stbox["x"] >= 0 and stbox["x"] + stbox["w"] <= 391 and stbox["h"] > 300, stbox)
    page.screenshot(path=os.path.join(SHOT_DIR, "v31-mobile-recap-top.png"))
    check("[M] 모바일 리캡 상단 스크린샷", os.path.exists(os.path.join(SHOT_DIR, "v31-mobile-recap-top.png")))
    # 배속·1회 토글
    page.click('[data-rc=speedSeg] button[data-speed="4"]')
    page.wait_for_timeout(100)
    check("[M] 배속 4x 적용", api_state(page)["speed"] == 4)
    page.click('[data-rc=loopSeg] button[data-loop="0"]')
    page.wait_for_timeout(100)
    check("[M] 1회 모드 적용", api_state(page)["loop"] is False)
    page.click('[data-rc=loopSeg] button[data-loop="1"]')
    # 대시보드 스크린샷
    page.eval_on_selector(".rc-dash", "e => e.scrollIntoView({block:'start'})")
    page.wait_for_timeout(400)
    check("[M] 대시보드 가로 넘침 없음", page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth") <= 1)
    page.screenshot(path=os.path.join(SHOT_DIR, "v31-mobile-recap-dash.png"))
    # 공유 카드 보이기
    page.eval_on_selector("#rcShareCard", "e => e.scrollIntoView({block:'center'})")
    page.wait_for_timeout(300)
    page.screenshot(path=os.path.join(SHOT_DIR, "v31-mobile-recap-share.png"))
    check("[M] 모바일 공유 카드 보임", page.is_visible("#rcShareHtml") and page.is_visible("#rcShareImg"))
    # 공유 범위 UI(모바일): 연도 드롭다운 · 기간 설정
    mopts = page.eval_on_selector_all("#rcShareYear option", "els => els.map(e => e.value)")
    check("[M] 연도 드롭다운 2020~2030", all(str(y) in mopts for y in range(2020, 2031)), len(mopts))
    page.select_option("#rcShareYear", "2024")
    page.wait_for_timeout(250)
    check("[M] 2024년 선택 → 안내 갱신", "2024년" in page.inner_text("#rcShareNote"), page.inner_text("#rcShareNote")[:60])
    page.click("#rcScopeRange")
    page.wait_for_timeout(250)
    check("[M] 기간 설정 패널 열림", page.is_visible("#rcRangeStart") and page.is_visible("#rcRangeEnd"))
    check("[M] 기간 패널 가로 넘침 없음", page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth") <= 1)
    page.fill("#rcRangeStart", "2026-01-01")
    page.fill("#rcRangeEnd", "2026-06-30")
    page.wait_for_timeout(350)
    check("[M] 기간 미리보기 표시", "회" in page.inner_text("#rcRangePreview") and "km" in page.inner_text("#rcRangePreview"), page.inner_text("#rcRangePreview"))
    page.screenshot(path=os.path.join(SHOT_DIR, "v31-mobile-share-range.png"))
    # 이미지 미리보기 (모바일)
    page.click("#rcShareImg")
    page.wait_for_selector("#rcImgOverlay:not([hidden])", timeout=15000)
    page.wait_for_function("() => { const i = document.getElementById('rcImgPreview'); return i && i.complete && i.naturalWidth > 0; }", timeout=15000)
    check("[M] 모바일 요약 이미지", page.eval_on_selector("#rcImgPreview", "i => i.naturalWidth") == 1080)
    page.screenshot(path=os.path.join(SHOT_DIR, "v31-mobile-recap-image-modal.png"))
    page.click("#rcImgClose")
    # 공유 HTML 다운로드 폴백
    with page.expect_download(timeout=15000) as dl:
        page.click("#rcShareHtml")
    check("[M] 모바일 HTML 공유(다운로드 폴백)", dl.value.suggested_filename.endswith(".html"), dl.value.suggested_filename)
    ctx.close()


def run_live(browser, errors):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    collect_errors(page, errors, "L")
    page.goto(LIVE, wait_until="load")
    page.wait_for_selector("#map .region", timeout=30000)
    page.wait_for_timeout(800)
    check("[L] 라이브 지도 250개", page.eval_on_selector_all("#map .region", "e=>e.length") == 250)
    check("[L] 라이브 헤더 👣 발자취 버튼 없음", page.query_selector("#btnTrail") is None and "발자취" not in page.inner_text(".site-foot"))
    check("[L] 라이브 리캡 탭 존재", page.is_visible('#viewTabs button[data-view="recap"]'))
    page.click('#viewTabs button[data-view="recap"]')
    page.wait_for_function("() => { const v = document.getElementById('recapView'); return v && !v.hidden && (v.querySelector('.rc-toolbar') || v.querySelector('.rc-empty')); }", timeout=30000)
    page.wait_for_timeout(1200)
    page.screenshot(path=os.path.join(SHOT_DIR, "v31-live-recap.png"))
    has_toolbar = bool(page.query_selector("#recapView .rc-toolbar"))
    has_empty = bool(page.query_selector("#recapView .rc-empty"))
    check("[L] 라이브 리캡: 데이터 또는 빈 상태", has_toolbar or has_empty, f"toolbar={has_toolbar} empty={has_empty}")
    ctx.close()


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "local"
    os.makedirs(SHOT_DIR, exist_ok=True)
    errors = []
    srv = None
    if mode == "live":
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--no-sandbox"])
            run_live(browser, errors)
            browser.close()
    else:
        srv = serve(ROOT, PORT)
        url = f"http://127.0.0.1:{PORT}/index.html"
        raw, kind = load_data()
        data = norm_data(raw)
        print(f"· 리캡 데이터: {kind} · trips={len(data['trips'])} places={len(data['places'])} years={len(data['years'])}")
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--no-sandbox"])
            run_desktop(browser, url, data, errors)
            run_local_import(browser, url, data, errors)
            run_old_script(browser, url, data, errors)
            run_mobile(browser, url, data, errors)
            browser.close()
    check("콘솔 에러 0건", len(errors) == 0, errors[:5])
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} 통과")
    if srv:
        srv.shutdown()
        srv.server_close()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
