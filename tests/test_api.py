#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""volunteer-finder-web 로컬 검증.

Vercel 없이 Flask 테스트 클라이언트로 api/index.py 의 라우트를 확인한다.
  python3 tests/test_api.py

캐시 DB 는 임시 폴더(DATA_DIR)에 만든다. 외부 사이트(두볼·성남센터)가
이 환경에서 막혀 있어도 스냅샷(1365) 병합 데이터로 응답해야 한다.
"""

import importlib.util
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENTRY = os.path.join(ROOT, "api", "index.py")

failures = []


def check(name, cond, detail=""):
    ok = bool(cond)
    print(("  OK   " if ok else "  FAIL ") + name + (("  — " + str(detail)) if detail and not ok else ""))
    if not ok:
        failures.append(name)


def load_module(db_dir):
    os.environ["DATA_DIR"] = db_dir
    os.environ.pop("VERCEL", None)
    spec = importlib.util.spec_from_file_location("volunteer_api_index", ENTRY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["volunteer_api_index"] = mod
    spec.loader.exec_module(mod)
    return mod


def main():
    db_dir = tempfile.mkdtemp(prefix="vf-web-test-")
    t0 = time.time()
    mod = load_module(db_dir)
    app = mod.app
    app.config.update(TESTING=True)
    client = app.test_client()

    print("\n[1] /api/health")
    r = client.get("/api/health")
    body = r.get_json()
    check("status 200", r.status_code == 200, r.status_code)
    check("JSON ok=true", body and body.get("ok") is True, body)
    check("today 값 존재", bool(body and body.get("today")), body)

    print("\n[2] /api/load (메타데이터)")
    r = client.get("/api/load")
    meta = r.get_json()
    check("status 200", r.status_code == 200, r.status_code)
    check("본문이 JSON dict", isinstance(meta, dict), type(meta))
    for key in ("fetched_at", "counts", "sources", "p1365", "portal1365"):
        check("키 %s 존재" % key, key in (meta or {}), sorted((meta or {}).keys()))
    counts = (meta or {}).get("counts") or {}
    check("counts.total > 0", counts.get("total", 0) > 0, counts)
    check("p1365.count > 0 (스냅샷 병합)", ((meta or {}).get("p1365") or {}).get("count", 0) > 0,
          (meta or {}).get("p1365"))
    targets = (meta or {}).get("targets") or {}
    check("targets 키 y/u/a", all(k in targets for k in ("y", "u", "a")), targets)
    check("targets 합 >= counts.total", sum(targets.get(k, 0) for k in ("y", "u", "a")) >= counts.get("total", 0), targets)
    check("target_labels 한글 라벨", ((meta or {}).get("target_labels") or {}).get("y") == "중고등학생",
          (meta or {}).get("target_labels"))
    check("portal1365.note 있음", bool(((meta or {}).get("portal1365") or {}).get("note")),
          (meta or {}).get("portal1365"))
    check("sources 3개(두볼·성남센터·1365)", len((meta or {}).get("sources") or []) == 3,
          (meta or {}).get("sources"))
    check("/api/load 응답시간 < 30s", time.time() - t0 < 30, round(time.time() - t0, 1))
    pmeta = (meta or {}).get("portal1365") or {}
    check("portal1365.direct 는 bool", isinstance(pmeta.get("direct"), bool), pmeta)
    snap_fetched = ((meta or {}).get("p1365") or {}).get("fetched_at")
    check("portal1365.snapshot_fetched_at == p1365.fetched_at", pmeta.get("snapshot_fetched_at") == snap_fetched,
          (pmeta.get("snapshot_fetched_at"), snap_fetched))
    check("portal1365.note 에 스냅샷 시각 포함", bool(snap_fetched) and
          (snap_fetched.replace("T", " ")[:16] in (pmeta.get("note") or "")), pmeta.get("note"))

    print("\n[3] /api/programs")
    t1 = time.time()
    r = client.get("/api/programs")
    data = r.get_json()
    progs = (data or {}).get("programs") or []
    check("status 200", r.status_code == 200, r.status_code)
    check("programs 비어 있지 않음", len(progs) > 0, len(progs))
    check("2번째 호출은 캐시로 빠름(<5s)", time.time() - t1 < 5, round(time.time() - t1, 2))
    ids = [p.get("id") for p in progs]
    snap_ids = [i for i in ids if str(i).startswith("p:")]
    src_ok = any(str(i).startswith("d:") for i in ids)
    sn_ok = any(str(i).startswith("s:") for i in ids)
    check("1365 스냅샷 항목(p:*) 포함", len(snap_ids) > 0, len(snap_ids))
    print("       두볼(d:*) %s · 성남센터(s:*) %s · 1365(p:*) %d" %
          ("포함" if src_ok else "없음(외부 사이트 응답 없음)", "포함" if sn_ok else "없음", len(snap_ids)))
    p0 = next(p for p in progs if str(p.get("id")).startswith("p:"))
    for f in ("s", "r", "t", "d", "lv"):
        check("스냅샷 항목 필드 %s" % f, p0.get(f) not in (None, ""), p0)

    # 스냅샷과 값 대조
    snap = json.load(open(os.path.join(ROOT, "api", "1365_snapshot.json"), encoding="utf-8"))
    snap_pair = {(str(it["id"]), it["t"]) for it in snap["items"]}
    paired = sum(1 for p in progs if str(p.get("id"))[2:] in {s[0] for s in snap_pair})
    check("스냅샷 원본 id 대응 항목 존재", paired > 0, paired)

    r = client.get("/api/programs?region=용인")
    yongin = (r.get_json() or {}).get("programs") or []
    check("지역 필터(용인) 200 + 전 항목 용인/전국",
          r.status_code == 200 and all(p.get("r") in ("용인", "전국") for p in yongin), len(yongin))

    r = client.get("/api/programs?male=1")
    male = (r.get_json() or {}).get("programs") or []
    check("남학생 가능 필터(m=0 제외)", r.status_code == 200 and all(p.get("m") != 0 for p in male), len(male))

    print("\n[3-1] 모집 대상 필터")
    tg_counts = {}
    for k in ("y", "u", "a"):
        r = client.get("/api/programs?target=" + k)
        body = r.get_json() or {}
        sel = body.get("programs") or []
        tg_counts[k] = len(sel)
        check("target=%s 200 + 전 항목 tg 포함" % k,
              r.status_code == 200 and all(k in (p.get("tg") or "") for p in sel), len(sel))
        check("target=%s 건수 == meta.targets" % k, len(sel) == targets.get(k), (len(sel), targets.get(k)))
        check("target=%s 응답에 targets 동봉" % k, (body.get("targets") or {}) == targets, body.get("targets"))
    print("       중고등학생 %d · 대학생 %d · 일반 %d" % (tg_counts["y"], tg_counts["u"], tg_counts["a"]))
    r = client.get("/api/programs?target=u&region=성남&male=1")
    combo = (r.get_json() or {}).get("programs") or []
    check("target+region+male 조합",
          r.status_code == 200 and all("u" in (p.get("tg") or "") and p.get("r") in ("성남", "전국")
                                       and p.get("m") != 0 for p in combo), len(combo))
    r = client.get("/api/programs?target=zzz")
    check("알 수 없는 target 은 거르지 않음",
          r.status_code == 200 and len((r.get_json() or {}).get("programs") or []) == len(progs))

    print("\n[3-2] 모집 대상 매핑 로직")
    check("'고등학교(남),고등학교(여)' → y", mod.tg_from_grades("고등학교(남),고등학교(여)") == "y")
    check("'대학교(남),대학교(여)' → u", mod.tg_from_grades("대학교(남),대학교(여)") == "u")
    check("'일반(남),일반(여)' → ua", mod.tg_from_grades("일반(남),일반(여)") == "ua")
    check("'학교밖(남)' → y", mod.tg_from_grades("학교밖(남)") == "y")
    check("1365 '청소년' → y", mod.tg_from_target("청소년") == "y")
    check("1365 '성인·청소년' → yua", mod.tg_from_target("성인·청소년") == "yua")
    check("1365 '성인' → ua", mod.tg_from_target("성인") == "ua")
    check("제목 단서 '대학생' → u", mod.tg_default("대학생 봉사단 모집") == "yu")
    check("기본 대상은 중고등학생(y)", mod.tg_default("도서관 정리") == "y")

    print("\n[4] /api/details")
    r = client.get("/api/details?ids=" + ",".join(snap_ids[:2]))
    det = (r.get_json() or {}).get("details") or {}
    check("status 200", r.status_code == 200, r.status_code)
    check("요청 id 모두 키로 반환", all(i in det for i in snap_ids[:2]), list(det.keys()))
    check("1365 공고 안내문 포함", any("1365" in (v.get("note") or "") for v in det.values()), det)

    r = client.get("/api/details?ids=nope:123")
    check("없는 id 도 200 + 빈 dict", r.status_code == 200 and (r.get_json() or {}).get("details", {}).get("nope:123") == {})
    check("ids 없이 호출도 200", client.get("/api/details").status_code == 200)

    print("\n[5] 캐시 DB 위치")
    db_path = mod.DB_PATH
    check("DB 가 DATA_DIR 안에 생성", os.path.abspath(db_path).startswith(os.path.abspath(db_dir)), db_path)
    check("DB 파일 존재", os.path.exists(db_path), db_path)

    print("\n[6] 스냅샷 로더")
    snap_loaded = mod.load_1365_snapshot()
    check("api/ 사본에서 스냅샷 로드", bool(snap_loaded.get("items")), list(snap_loaded.keys()))

    print("\n[7] Vercel 리라이트 경로 보정")
    # Vercel 이 PATH_INFO 를 함수 경로(/api/index)로 넘겨도 원래 경로로 되돌리는지
    r = client.get("/api/index", environ_overrides={"REQUEST_URI": "/api/health"})
    check("PATH_INFO=/api/index → /api/health 로 복원", r.status_code == 200 and (r.get_json() or {}).get("ok") is True,
          (r.status_code, r.get_data(as_text=True)[:120]))
    check("보정 없이 /api/index 자체는 404", client.get("/api/index").status_code == 404)

    print("\n[8] /api/refresh (진입 시 동기화)")
    prev_fetched = (client.get("/api/programs").get_json() or {}).get("fetched_at")
    time.sleep(1.1)
    t2 = time.time()
    r = client.get("/api/refresh")
    rf = r.get_json() or {}
    check("refresh 200", r.status_code == 200, r.status_code)
    check("refresh ok=true", rf.get("ok") is True, rf)
    check("refresh 가 캐시를 건너뛰고 새로 만듬", bool(rf.get("fetched_at")) and rf.get("fetched_at") != prev_fetched,
          (prev_fetched, rf.get("fetched_at")))
    for key in ("fetched_at", "counts", "sources", "p1365", "portal1365", "stale", "errors"):
        check("refresh 응답 키 %s" % key, key in rf, sorted(rf.keys()))
    check("refresh counts.total > 0", (rf.get("counts") or {}).get("total", 0) > 0, rf.get("counts"))
    check("refresh portal1365.direct 는 bool", isinstance((rf.get("portal1365") or {}).get("direct"), bool),
          rf.get("portal1365"))
    # refresh 뒤 api/load·api/programs 가 새 목록을 돌려준다
    meta2 = client.get("/api/load").get_json() or {}
    check("refresh 후 api/load fetched_at 일치", meta2.get("fetched_at") == rf.get("fetched_at"),
          (meta2.get("fetched_at"), rf.get("fetched_at")))
    prog2 = client.get("/api/programs").get_json() or {}
    check("refresh 후 api/programs 비어 있지 않음", len(prog2.get("programs") or []) > 0, len(prog2.get("programs") or []))
    check("refresh 응답시간 < 10s", time.time() - t2 < 10, round(time.time() - t2, 1))

    print("\n[9] 1365 실시간 수집 파싱(원문 HTML 구조)")
    check("build_list p1365.live 필드 존재", "live" in ((meta or {}).get("p1365") or {}), (meta or {}).get("p1365"))
    sample_html = """
    <ul class="list_wrap wrap2">
    <li><input type="hidden" id="progrmRegistNo_111111" name="progrmRegistNo" value="111111">
    <a href="javascript:show(111111)" class="list">
    <div class="tag_g vols-tag"><div class="tagWrap"><div>
      <div class="ing blue"><!-- 봉사 분야 --><ul><li>시간인증</li><li>오프라인</li><li>환경ㆍ생태계보호</li></ul></div>
      <div class="txts"><div class="tit_board_list"> 용인 환경정화 봉사 </div></div>
    </div>
    <div class="vols-location"><div><span> 경기도 용인시 </span></div><!-- <span class="divider"></span> --><div><!-- 모집기관 --><span> 용인환경센터 </span></div></div>
    </div>
    <div class="close_dDay vols-Dday"><div class="end">모집중</div><div class="tit">금일<span>마감</span></div></div>
    </div>
    <div class="txts txts_pc_ver"><div class="board_data normal time_cptn vols-table-wrap"><ul class="vols-table">
    <li><ul><li><div><p>봉사기간</p><span> 2026.12.20 ~ 2026.12.20 </span></div></li>
    <li><div><p>봉사시간</p><span> 9 : 00 ~ 12 : 00 </span></div></li></ul></li>
    <li><div><p>모집기간</p><span> 2026.12.01 ~ 2026.12.19 </span></div></li></ul>
    <div style="display:flex; gap:1.5em;"><div><p>인정시간</p><span>최대 3시간</span></div><div><p>신청대상</p><span> 성인·청소년 </span></div></div>
    </div></div>
    </a></li>
    </ul>
    """
    items = mod.parse_1365_page(sample_html, "용인")
    check("항목 1건 파싱", len(items) == 1, len(items))
    it = items[0] if items else {}
    check("id·제목·지역", it.get("id") == "111111" and it.get("t") == "용인 환경정화 봉사" and it.get("r") == "용인", it)
    check("기관·분야·방식(주석 건너뜀)", it.get("o") == "용인환경센터" and it.get("cat") == "환경ㆍ생태계보호"
          and it.get("mode") == "오프라인", (it.get("o"), it.get("cat"), it.get("mode")))
    check("날짜·시간·시간수", (it.get("d"), it.get("d2"), it.get("st"), it.get("en"), it.get("h"))
          == ("2026-12-20", "2026-12-20", "09:00", "12:00", 3), it)
    check("모집기간·대상·남학생 가능", (it.get("rf"), it.get("rt"), it.get("target"), it.get("m"))
          == ("2026-12-01", "2026-12-19", "성인·청소년", 1), it)
    check("요일(2026-12-20 일요일=6)", it.get("dw") == [6], it.get("dw"))

    # 1365.go.kr에 망이 막힌 환경: 실시간 수집은 None을 돌려주고 스냅샷으로 폴백해야 한다
    class _DeadSession:
        def __init__(self):
            self.headers = {}
            self.cookies = type("C", (), {"get_dict": lambda self: {}})()
        def get(self, *a, **k):
            raise OSError("blocked")
    old_session = mod.requests.Session
    mod.requests.Session = _DeadSession
    try:
        check("막힌 환경에서 scrape_1365_live → None", mod.scrape_1365_live(time.time() + 2) is None)
    finally:
        mod.requests.Session = old_session
    check("스냅샷 폴백 데이터 유지(p:* 항목)", any(str(p.get("id")).startswith("p:") for p in progs))

    # 미니앱 백엔드가 가져가는 1365 단독 라우트 — 막힌 환경에서는 스냅샷으로 폴백
    r = client.get("/api/src1365")
    s13 = r.get_json() or {}
    check("/api/src1365 200", r.status_code == 200, r.status_code)
    check("/api/src1365 ok·items", s13.get("ok") is True and len(s13.get("items") or []) >= 100, len(s13.get("items") or []))
    check("/api/src1365 스냅샷 폴백(live=false) + fetched_at", s13.get("live") is False
          and s13.get("fetched_at") == mod.load_1365_snapshot().get("fetched_at"), s13.get("fetched_at"))

    print("\n총 %.1fs · 실패 %d건" % (time.time() - t0, len(failures)))
    if failures:
        print("실패 항목: " + ", ".join(failures))
        return 1
    print("모든 검사 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
