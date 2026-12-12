#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""index.html 프론트엔드 검증 (브라우저 없이).

quickjs + tests/dom_stub.js 로 페이지 스크립트를 실제로 실행한다.
  python3 tests/test_page.py

확인하는 것
  * 스크립트 문법 오류·부팅 중 예외 없음
  * window.initialData 가 없을 때 api/load → api/programs 순서로 호출
  * 메타데이터(counts·sources·portal1365) 반영, 카드·필터·상세·찜 렌더링
  * 옛 미니앱 전용 링크(prompt:)가 남아 있지 않음
"""

import json
import os
import re
import sys
import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
failures = []

_TODAY = datetime.date.today()


def _ds(n):
    """오늘 기준 n일 뒤 날짜(픽스처가 날짜에 따라 낡지 않게)."""
    return (_TODAY + datetime.timedelta(days=n)).isoformat()


def check(name, cond, detail=""):
    ok = bool(cond)
    print(("  OK   " if ok else "  FAIL ") + name + (("  — " + str(detail)[:300]) if detail and not ok else ""))
    if not ok:
        failures.append(name)


def main():
    try:
        import quickjs
    except ImportError:
        print("quickjs 가 없어 프론트엔드 실행 검증을 건너뜁니다.")
        return 2

    html = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    m = re.search(r"<script>(.*)</script>", html, re.S)
    check("인라인 <script> 블록 존재", bool(m))
    js = m.group(1)

    print("\n[1] 문법")
    try:
        import esprima
        esprima.parseScript(js)
        check("스크립트 파싱(esprima)", True)
    except ImportError:
        print("  (esprima 없음 — quickjs 실행으로 대체)")

    print("\n[2] 페이지 부팅")
    ctx = quickjs.Context()
    stub = open(os.path.join(ROOT, "tests", "dom_stub.js"), encoding="utf-8").read()
    ctx.eval(stub)
    err = None
    try:
        ctx.eval(js)
    except Exception as e:  # noqa: BLE001
        err = e
    check("부팅 예외 없음", err is None, err)

    fetches = json.loads(ctx.eval("JSON.stringify(window.__fetches)"))
    check("initialData 없이 api/load 먼저 호출", fetches and fetches[0] == "api/load", fetches)
    check("로딩 안내 표시", "불러오는 중" in ctx.eval("document.querySelector('#list').innerHTML"))

    print("\n[3] 메타데이터 반영 (api/load 응답)")
    meta = {
        "fetched_at": "2026-12-10T16:00:00+09:00",
        "counts": {"성남": 20, "용인": 30, "서울": 25, "전국": 2, "total": 77},
        "sources": [
            {"name": "두볼(청소년자원봉사)", "ok": True, "n": 25, "note": "youth.go.kr"},
            {"name": "1365·성남센터", "ok": True, "n": 20, "note": "seongnam"},
            {"name": "1365 포털(브라우저 동기화)", "ok": True, "n": 30, "note": "snapshot"},
        ],
        "p1365": {"count": 30, "collected": 110, "fetched_at": "2026-12-09T20:36:13+09:00", "counts": {}},
        "portal1365": {"ok": True, "note": "1365.go.kr 모집중·청소년 공고를 브라우저로 직접 받아와 합쳤습니다."},
        "stale": False,
        "errors": [],
    }
    ctx.eval("applyMeta(%s)" % json.dumps(meta, ensure_ascii=False))
    stat = ctx.eval("document.querySelector('#statline').innerHTML")
    check("헤더 총 건수 표시", "77" in stat, stat)
    check("지역별 건수 표시", "성남 <b>20</b>" in stat and "용인 <b>30</b>" in stat, stat)
    note = ctx.eval("document.querySelector('#srcnote').innerHTML")
    check("출처 뱃지 표시", "두볼" in note and "1365" in note, note)
    check("1365 동기화 안내 표시", "브라우저로 직접 받아와" in note, note)
    chips = ctx.eval("document.querySelector('#regionChips').innerHTML")
    check("지역 칩 4개", chips.count('class="chip"') == 4, chips)

    print("\n[4] 목록 렌더링·필터")
    progs = [
        {"id": "p:1", "s": "1365", "r": "용인", "t": "용인 공연 봉사", "o": "용인민예총", "d": _ds(0),
         "d2": _ds(0), "st": "13:00", "en": "21:00", "h": 8, "m": 1, "cat": "문화", "lv": 2, "rt": _ds(1), "w": True, "v": True},
        {"id": "d:9", "s": "두볼", "r": "성남", "t": "도서관 서가 정리", "o": "성남시립도서관", "d": _ds(1),
         "st": "10:00", "en": "12:00", "h": 2, "m": 0, "cat": "행정보조", "lv": 1, "rt": None, "w": True, "v": False},
    ]
    ctx.eval("S.all = %s;" % json.dumps(progs, ensure_ascii=False))
    ctx.eval("S.region='all'; S.maleOnly=true; S.period='all'; renderChips(); renderList();")
    lst = ctx.eval("document.querySelector('#list').innerHTML")
    check("카드 렌더링", 'class="card"' in lst, lst[:200])
    check("남학생 필터로 여학생 전용 제외", "용인 공연 봉사" in lst and "도서관 서가 정리" not in lst, lst[:300])
    check("D-day 스탬프", "D-1" in lst, lst[:300])

    ctx.eval("S.maleOnly=false; renderList();")
    lst = ctx.eval("document.querySelector('#list').innerHTML")
    check("필터 해제 시 2건 표시", "도서관 서가 정리" in lst, lst[:300])

    ctx.eval("S.region='성남'; renderList();")
    lst = ctx.eval("document.querySelector('#list').innerHTML")
    check("지역 필터(성남)", "도서관 서가 정리" in lst and "용인 공연 봉사" not in lst, lst[:300])

    print("\n[5] 상세 시트·찜")
    ctx.eval("S.region='all'; S.maleOnly=false; renderList();")
    ctx.eval("openSheet(S.all[0])")
    sheet = ctx.eval("document.querySelector('#sheetBody').innerHTML")
    check("상세 시트에 제목", "용인 공연 봉사" in sheet, sheet[:200])
    check("1365 원문 링크", "progrmRegistNo=1" in sheet, sheet[:400])
    check("미니앱 전용 prompt: 링크 없음", "prompt:" not in sheet, sheet[-300:])

    ctx.eval("addFav(S.all[0]); renderFav();")
    fav = ctx.eval("document.querySelector('#favList').innerHTML")
    check("찜 카드 표시", "용인 공연 봉사" in fav, fav[:200])
    check("신청 방법 안내", "1365 자원봉사포털" in fav, fav[:400])
    check("탭 카운터", ctx.eval("document.querySelector('#favCnt').textContent") == "1")

    print("\n[6] 일정 매칭")
    res = ctx.eval(
        "conflictOf({d:'2026-12-12',st:'09:00',en:'12:00'},[{t:'date',date:'2026-12-12',s:'10:00',e:'13:00'}])")
    check("겹치는 일정 감지", res == "yes", res)
    res = ctx.eval(
        "conflictOf({d:'2026-12-12',st:'13:00',en:'15:00'},[{t:'date',date:'2026-12-12',s:'10:00',e:'12:00'}])")
    check("안 겹치는 일정", res == "no", res)
    res = ctx.eval("conflictOf({dw:[4],st:'10:00',en:'12:00'},[{t:'dow',dw:[4,5],s:'09:00',e:'11:00'}])")
    check("요일 반복 일정 감지", res == "yes", res)

    print("\n[7] 탭 전환")
    for t in ("sched", "fav", "find"):
        ctx.eval("setTab('%s')" % t)
        check("탭 %s 표시" % t, ctx.eval("document.querySelector('#view-%s').hidden" % t) is False,
              ctx.eval("document.querySelector('#view-%s').hidden" % t))
    sched_html = ctx.eval("document.querySelector('#dowPick').innerHTML")
    check("요일 버튼 7개", sched_html.count('class="dow') == 7, sched_html.count('class="dow'))

    print("\n[8] 모집 대상 필터")
    for tg in ("all", "y", "u", "a"):
        check("모집 대상 버튼 data-tg=%s" % tg, ('data-tg="%s"' % tg) in html)
    check("모집 대상 라벨", "모집 대상" in html)

    tgprogs = [
        {"id": "p:11", "s": "1365", "r": "성남", "t": "청소년 환경정화", "o": "성남시", "d": _ds(7),
         "d2": _ds(7), "m": 1, "lv": 2, "rt": _ds(3), "w": True, "v": True, "tg": "y"},
        {"id": "p:12", "s": "1365", "r": "서울", "t": "대학생 멘토링", "o": "서울시", "d": _ds(7),
         "d2": _ds(7), "m": 1, "lv": 2, "rt": _ds(3), "w": True, "v": True, "tg": "ua"},
        {"id": "p:13", "s": "1365", "r": "용인", "t": "성인 대상 박스 포장", "o": "용인시", "d": _ds(7),
         "d2": _ds(7), "m": 1, "lv": 1, "rt": _ds(3), "w": True, "v": True, "tg": "a"},
    ]
    ctx.eval("S.all = %s;" % json.dumps(tgprogs, ensure_ascii=False))

    def cards(k):
        css = "S.region='all'; S.maleOnly=false; S.period='all'; S.freeOnly=false; S.target='%s'; renderList();" % k
        ctx.eval(css)
        return ctx.eval("document.querySelector('#list').innerHTML")

    lst = cards("all")
    check("전체: 3건", lst.count('class="card"') == 3, lst.count('class="card"'))
    check("카드에 모집 대상 배지", 'class="b tg"' in lst and "중고등학생" in lst, lst[:300])
    lst = cards("y")
    check("중고등학생만: 1건(청소년 공고)",
          lst.count('class="card"') == 1 and "청소년 환경정화" in lst and "대학생 멘토링" not in lst, lst[:300])
    lst = cards("u")
    check("대학생만: 1건(대학생·일반 겸 공고)",
          lst.count('class="card"') == 1 and "대학생 멘토링" in lst, lst[:300])
    lst = cards("a")
    check("일반만: 2건(대학생 겸·성인 공고)",
          lst.count('class="card"') == 2 and "성인 대상 박스 포장" in lst and "대학생 멘토링" in lst, lst[:300])
    hint = ctx.eval("document.querySelector('#hintline').innerHTML")
    check("모집 대상 필터 중 안내 버튼", "모집 대상: 일반만 보는 중" in hint, hint)

    ctx.eval("S.target='u'; saveView();")
    check("pref:target 저장", ctx.eval("localStorage.getItem('pref:target')") == '"u"',
          ctx.eval("localStorage.getItem('pref:target')"))

    # 새로 열었을 때 저장한 모집 대상이 되살아나는지(부트 경로)
    ctx2 = quickjs.Context()
    ctx2.eval(stub)
    ctx2.eval("localStorage.setItem('pref:target', '\"a\"');")
    ctx2.eval(js)
    check("부트 시 저장한 모집 대상 복원", ctx2.eval("S.target") == "a", ctx2.eval("S.target"))

    ctx.eval("S.target='y'; S.region='서울'; renderList();")
    empty = ctx.eval("document.querySelector('#list').innerHTML")
    check("빈 결과에 모집 대상 안내", "모집 대상을 ‘전체’로 바꾸면" in empty, empty[:300])

    ctx.eval("S.target='u'; S.region='all'; renderList(); openSheet(S.all[1]);")
    sheet = ctx.eval("document.querySelector('#sheetBody').innerHTML")
    check("상세 시트에 대상 행", "<dt>대상</dt>" in sheet and "대학생·일반" in sheet, sheet[:400])
    check("상세 시트 대상 배지", 'class="b tg"' in sheet, sheet[:300])

    print("\n총 실패 %d건" % len(failures))
    if failures:
        print("실패 항목: " + ", ".join(failures))
        return 1
    print("모든 검사 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
