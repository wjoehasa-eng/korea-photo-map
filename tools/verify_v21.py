#!/usr/bin/env python3
"""여행지도 v2.1 검증 (로컬/라이브 공용).

사용:
  python3 tools/verify_v21.py local   # 저장소 루트를 http 로 띄워 검증
  python3 tools/verify_v21.py live    # https://wjoehasa-eng.github.io/korea-photo-map/ 검증

- 데스크톱 1280x900 · 모바일 390x844
- 콘솔 에러 0건
- 예시 채우기 → 발자취 동선(경로선·번호 마커·누적 km·재생/일시정지/속도/초기화)
- 태그 필터, 포스터, 룰렛, 설정(드라이브) 모달
- 여러 지역 사진 한 번에 올리기(GPS/날짜별 묶음 미리보기 → 저장)
- 스크린샷: shots/korea-photo-map-v21-desktop.png / -mobile.png (KPM_SHOTS 로 경로 변경)
"""
import http.server
import os
import re
import shutil
import socketserver
import struct
import sys
import threading

from playwright.sync_api import sync_playwright
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOT_DIR = os.path.abspath(os.environ.get("KPM_SHOTS", os.path.join(ROOT, "shots")))
PORT = 8821
LIVE = "https://wjoehasa-eng.github.io/korea-photo-map/"

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f" · {detail}" if detail else ""))


# ── EXIF(GPS·날짜) 들어간 테스트 사진 만들기 ─────────────────
def _rational(v):
    return struct.pack("<II", int(round(v * 10000)), 10000)


def _deg_to_rationals(deg):
    d = int(deg)
    m = int((deg - d) * 60)
    s = (deg - d - m / 60) * 3600
    return _rational(d), _rational(m), _rational(s)


def make_exif_jpeg(path, color, date, lat=None, lon=None):
    im = Image.new("RGB", (900, 675), color)
    d = ImageDraw.Draw(im)
    d.rectangle([40, 40, 860, 635], outline=(255, 255, 255), width=10)
    base = path + ".base.jpg"
    im.save(base, quality=88)

    if not (lat is not None and lon is not None):
        shutil.move(base, path)
        return path

    dt = date.replace("-", ":") + " 10:30:00"
    dt_b = dt.encode("ascii") + b"\x00"

    # TIFF 레이아웃
    ifd0_off = 8
    exif_off = ifd0_off + 2 + 3 * 12 + 4          # 50
    gps_off = exif_off + 2 + 1 * 12 + 4           # 68
    gps_count = 4
    data_off = gps_off + 2 + gps_count * 12 + 4   # 122
    dt0_off = data_off
    dt1_off = dt0_off + len(dt_b)
    lat_off = dt1_off + len(dt_b)
    lon_off = lat_off + 24
    end = lon_off + 24

    b = bytearray()
    b += b"II" + struct.pack("<HI", 0x2A, 8)
    # IFD0
    b += struct.pack("<H", 3)
    b += struct.pack("<HHII", 0x0132, 2, len(dt_b), dt0_off)
    b += struct.pack("<HHII", 0x8769, 4, 1, exif_off)
    b += struct.pack("<HHII", 0x8825, 4, 1, gps_off)
    b += struct.pack("<I", 0)
    # Exif IFD
    b += struct.pack("<H", 1)
    b += struct.pack("<HHII", 0x9003, 2, len(dt_b), dt1_off)
    b += struct.pack("<I", 0)
    # GPS IFD
    b += struct.pack("<H", gps_count)
    b += struct.pack("<HHI", 1, 2, 2) + b"N\x00\x00\x00"
    b += struct.pack("<HHII", 2, 5, 3, lat_off)
    b += struct.pack("<HHI", 3, 2, 2) + b"E\x00\x00\x00"
    b += struct.pack("<HHII", 4, 5, 3, lon_off)
    b += struct.pack("<I", 0)
    # data
    b += dt_b + dt_b
    for r in _deg_to_rationals(abs(lat)):
        b += r
    for r in _deg_to_rationals(abs(lon)):
        b += r
    assert len(b) == end, (len(b), end)

    app1_payload = b"Exif\x00\x00" + bytes(b)
    seg = b"\xff\xe1" + struct.pack(">H", len(app1_payload) + 2) + app1_payload
    raw = open(base, "rb").read()
    shutil.move(base, path + ".keep")
    with open(path, "wb") as f:
        f.write(raw[:2] + seg + raw[2:])
    os.remove(path + ".keep")
    return path


def make_photos():
    out = os.path.join("/tmp", "kpm21")
    os.makedirs(out, exist_ok=True)
    return [
        make_exif_jpeg(os.path.join(out, "sokcho.jpg"), (80, 150, 210), "2026-05-03", 38.1902, 128.5926),
        make_exif_jpeg(os.path.join(out, "gangneung.jpg"), (120, 190, 170), "2026-05-03", 37.7519, 128.8761),
        make_exif_jpeg(os.path.join(out, "nogps.jpg"), (220, 170, 120), "2026-05-04"),
    ]


def start_server():
    handler = lambda *a, **kw: http.server.SimpleHTTPRequestHandler(*a, directory=ROOT, **kw)
    socketserver.TCPServer.allow_reuse_address = True
    srv = socketserver.TCPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def wait_visited(page, timeout=25000):
    page.wait_for_function(
        "() => { const el = document.querySelector('#visitedCount'); return el && Number(el.textContent) > 0; }",
        timeout=timeout,
    )


def seed(page):
    page.click("#btnMenu")
    page.click('#menu button[data-act="sample"]')
    wait_visited(page)
    page.wait_for_timeout(700)


def run_desktop(browser, url, photos, errors):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)
    page = ctx.new_page()
    page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
    page.goto(url, wait_until="networkidle")
    page.wait_for_selector("#map .region")
    page.wait_for_timeout(500)

    check("[D] 시·군·구 250개 렌더", page.eval_on_selector_all("#map .region", "e => e.length") == 250)
    check("[D] 발자취 버튼", page.is_visible("#btnTrail"))

    seed(page)
    n_trips = page.eval_on_selector_all(".trip", "e => e.length")
    check("[D] 예시 채우기 후 방문 지역", int(page.inner_text("#visitedCount")) >= 15, page.inner_text("#visitedCount"))

    # ── 발자취 동선 재생 ─────────────────────────────
    page.click("#btnTrail")
    page.wait_for_selector("#trailPanel:not([hidden])")
    page.wait_for_timeout(1200)
    paths = page.eval_on_selector_all("#trail-layer path", "els => els.map(e => e.getAttribute('d'))")
    stops = page.eval_on_selector_all("#trail-layer .trail-stop", "e => e.length")
    km_text = page.inner_text("#trailKm")
    summary = page.inner_text("#trailSummary")
    check("[D] 동선 경로선 2겹(테두리+본선)", len(paths) == 2 and all(p and p.startswith("M") for p in paths), len(paths))
    check("[D] 순서 번호 마커", stops >= 2, stops)
    check("[D] 재생 중 누적 거리 표시", re.match(r"^[\d,]+ km$", km_text or "") and km_text != "0 km", km_text)
    check("[D] 요약(곳·총 km)", "곳" in summary and "km" in summary, summary)
    width = page.eval_on_selector("#trailBarFill", "e => parseFloat(e.style.width) || 0")
    check("[D] 진행 바 재생", width > 0, width)
    page.click("#trailPlay")  # 일시정지
    paused = page.inner_text("#trailPlay")
    check("[D] 일시정지 버튼 상태", "재생" in paused, paused)
    page.click("#trailSpeed")
    check("[D] 속도 1×→2×", page.inner_text("#trailSpeed").startswith("2"), page.inner_text("#trailSpeed"))
    page.click("#trailReset")
    page.wait_for_timeout(6500)  # 동선이 절반쯤 그려진 장면
    page.screenshot(path=os.path.join(SHOT_DIR, "korea-photo-map-v21-desktop.png"))
    check("[D] 데스크톱 스크린샷", os.path.exists(os.path.join(SHOT_DIR, "korea-photo-map-v21-desktop.png")))
    page.click("#trailClose")

    # ── 태그 필터 ────────────────────────────────────
    tags = page.eval_on_selector_all("#filterTag option", "els => els.map(e => e.value).filter(Boolean)")
    check("[D] 태그 필터 옵션", len(tags) > 0, tags[:5])
    if tags:
        page.select_option("#filterTag", tags[0])
        page.wait_for_timeout(600)
        check("[D] 태그 필터 배너", page.is_visible("#filterBanner"), page.inner_text("#filterBannerText"))
        check("[D] 필터 후 방문 수 감소", int(page.inner_text("#visitedCount")) < 20, page.inner_text("#visitedCount"))
        page.click("#filterBannerClear")
        page.wait_for_timeout(400)

    # ── 포스터 ───────────────────────────────────────
    page.click("#btnPoster")
    page.wait_for_selector("#posterOverlay:not([hidden])")
    page.wait_for_timeout(700)
    check("[D] 포스터 미리보기 캔버스", page.eval_on_selector("#posterPreview", "c => c.width") == 800)
    page.click("#posterClose")

    # ── 룰렛 ─────────────────────────────────────────
    page.click("#btnRoulette")
    page.wait_for_selector("#rouletteOverlay:not([hidden])")
    page.click("#rouletteSpin")
    page.wait_for_timeout(1600)
    pick = page.inner_text("#rouletteName")
    check("[D] 룰렛 추첨 결과", pick and pick != "🎲", pick)
    page.click("#rouletteClose")

    # ── 설정(구글 드라이브) 모달 ───────────────────────
    page.click("#btnMenu")
    page.click('#menu button[data-act="cloud"]')
    page.wait_for_selector("#cloudOverlay:not([hidden])")
    check("[D] 드라이브 모달·주소·토큰 입력", page.is_visible("#cloudUrl") and page.is_visible("#cloudToken"))
    page.click("#cloudClose")

    # ── 사진 여러 장 일괄 분류 ─────────────────────────
    before = int(page.inner_text("#visitedCount"))
    page.set_input_files("#quickPhotoInput", photos)
    page.wait_for_selector("#bulkOverlay:not([hidden])", timeout=15000)
    groups = page.eval_on_selector_all("#bulkList .bulk-group", "e => e.length")
    names = page.eval_on_selector_all("#bulkList .bulk-info strong", "els => els.map(e => e.innerText)")
    check("[D] 여러 지역 사진 → 묶음 미리보기", groups >= 2, names)
    check("[D] GPS 없는 사진 안내", page.is_visible("#bulkNote") and "GPS" in page.inner_text("#bulkNote"))
    check("[D] 위치 모르는 묶음은 지역 선택", page.eval_on_selector_all("#bulkList select[data-bulk-region]", "e => e.length") >= 1)
    unknown = page.query_selector("#bulkList select[data-bulk-region]")
    if unknown:
        page.select_option("#bulkList select[data-bulk-region]", index=1)
    page.screenshot(path=os.path.join(SHOT_DIR, "korea-photo-map-v21-bulk.png"))
    page.click("#bulkSave")
    page.wait_for_selector("#bulkOverlay[hidden]", state="attached", timeout=30000)
    page.wait_for_timeout(1200)
    after = int(page.inner_text("#visitedCount"))
    check("[D] 한 번에 저장 후 지역 증가", after > before, f"{before} → {after}")
    page.click('#viewTabs button[data-view="timeline"]')
    page.wait_for_timeout(600)
    tl_cards = page.eval_on_selector_all("#timelineView .tl-card", "e => e.length")
    check("[D] 저장된 묶음이 타임라인에", tl_cards >= n_trips, tl_cards)
    page.click('#viewTabs button[data-view="map"]')

    ctx.close()


def run_mobile(browser, url, errors):
    ctx = browser.new_context(
        viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
        user_agent="Mozilla/5.0 (Linux; Android 14; SM-S921N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Mobile Safari/537.36",
    )
    page = ctx.new_page()
    page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
    page.goto(url, wait_until="networkidle")
    page.wait_for_selector("#map .region")
    page.wait_for_timeout(500)

    check("[M] 지도 렌더", page.eval_on_selector_all("#map .region", "e => e.length") == 250)
    overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    check("[M] 가로 넘침 없음", overflow <= 1, overflow)
    check("[M] 발자취 버튼 보임", page.is_visible("#btnTrail"))

    seed(page)
    page.click("#btnTrail")
    page.wait_for_selector("#trailPanel:not([hidden])")
    page.wait_for_timeout(3800)
    box = page.eval_on_selector("#trailPanel", "e => { const r = e.getBoundingClientRect(); return {x:r.x,y:r.y,w:r.width,h:r.height}; }")
    check("[M] 발자취 패널이 화면 안", box["x"] >= 0 and box["x"] + box["w"] <= 391 and box["y"] + box["h"] <= 845, box)
    check("[M] 누적 거리", page.inner_text("#trailKm") != "0 km", page.inner_text("#trailKm"))
    page.screenshot(path=os.path.join(SHOT_DIR, "korea-photo-map-v21-mobile.png"))
    check("[M] 모바일 스크린샷", os.path.exists(os.path.join(SHOT_DIR, "korea-photo-map-v21-mobile.png")))
    ctx.close()


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "local"
    if mode == "live":
        url = LIVE
        srv = None
    else:
        srv = start_server()
        url = f"http://127.0.0.1:{PORT}/"
    os.makedirs(SHOT_DIR, exist_ok=True)
    photos = make_photos()
    errors = []

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox"])
        run_desktop(browser, url, photos, errors)
        run_mobile(browser, url, errors)
        browser.close()

    check("콘솔 에러 0건", len(errors) == 0, errors[:5])
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} 통과")
    if srv:
        srv.shutdown()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
