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
  * 빈 시간만 필터 기본 ON(일정 겹침 제외)과 해제·복원 동작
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

    print("\n[9] 빈 시간만(일정 겹침 제외) 기본 ON")
    check("freeTgl 초기 aria-pressed=true", 'id="freeTgl" aria-pressed="true"' in html)
    check("freeTgl 초기 체크 표시", '<span class="box">✓</span>빈 시간만' in html)
    check("S 기본값 freeOnly: true", re.search(r"freeOnly:\s*true", html) is not None)

    # 일정이 없는 새 탭: 기본 ON이지만 아무것도 숨기지 않고, 찾기 탭 그대로
    ctx3 = quickjs.Context()
    ctx3.eval(stub)
    ctx3.eval(js)
    check("부팅 후 freeOnly 기본 true", ctx3.eval("S.freeOnly") is True, ctx3.eval("S.freeOnly"))
    check("부팅 후 탭은 find(강제 이동 없음)", ctx3.eval("S.tab") == "find", ctx3.eval("S.tab"))
    check("freeTgl aria-pressed=true 반영",
          ctx3.eval("document.querySelector('#freeTgl').getAttribute('aria-pressed')") == "true",
          ctx3.eval("document.querySelector('#freeTgl').getAttribute('aria-pressed')"))
    check("freeTgl 체크 표시 반영",
          ctx3.eval("document.querySelector('#freeTgl .box').textContent") == "✓",
          ctx3.eval("document.querySelector('#freeTgl .box').textContent"))

    ctx3.eval("S.all = %s;" % json.dumps(tgprogs, ensure_ascii=False))
    ctx3.eval("S.region='all'; S.maleOnly=false; S.period='all'; S.target='all'; renderList();")
    lst = ctx3.eval("document.querySelector('#list').innerHTML")
    hint = ctx3.eval("document.querySelector('#hintline').innerHTML")
    check("일정 미등록 시 전체 표시(기본 ON이어도 숨김 없음)", lst.count('class="card"') == 3, lst.count('class="card"'))
    check("일정 미등록 시 제외 안내 없음", "일정 겹침" not in hint and "내 일정 기준" not in hint, hint)

    ctx3.eval("document.querySelector('#freeTgl').onclick()")   # 끄기
    ctx3.eval("document.querySelector('#freeTgl').onclick()")   # 다시 켜기(일정 없음)
    check("일정 없이 빈 시간만 켜면 일정 탭으로 이동(기존 동작)",
          ctx3.eval("S.tab") == "sched" and ctx3.eval("S.freeOnly") is True, ctx3.eval("S.tab"))

    # 일정이 있는 새 탭: 겹치는 봉사는 기본으로 숨기고, 해제하면 다시 보인다
    cfprogs = [
        {"id": "p:21", "s": "1365", "r": "성남", "t": "겹치는 환경정화", "o": "성남시", "d": _ds(7),
         "d2": _ds(7), "st": "11:00", "en": "14:00", "h": 3, "m": 1, "lv": 2, "rt": _ds(3), "w": True, "v": True, "tg": "y"},
        {"id": "p:22", "s": "1365", "r": "성남", "t": "오후 도서관 정리", "o": "성남시", "d": _ds(7),
         "d2": _ds(7), "st": "15:00", "en": "17:00", "h": 2, "m": 1, "lv": 1, "rt": _ds(3), "w": True, "v": True, "tg": "y"},
        {"id": "p:23", "s": "1365", "r": "성남", "t": "다른 날 박스 포장", "o": "성남시", "d": _ds(14),
         "st": "10:00", "en": "12:00", "h": 2, "m": 1, "lv": 1, "rt": _ds(3), "w": True, "v": True, "tg": "y"},
    ]
    ctx4 = quickjs.Context()
    ctx4.eval(stub)
    ctx4.eval("localStorage.setItem('sched:test1', JSON.stringify({k:'sched:test1', t:'date', date:'%s', s:'10:00', e:'13:00', n:'학원', ts:1}));" % _ds(7))
    ctx4.eval(js)
    check("일정이 있어도 부팅 후 freeOnly true·찾기 탭 유지",
          ctx4.eval("S.freeOnly") is True and ctx4.eval("S.tab") == "find", ctx4.eval("S.tab"))
    ctx4.eval("S.all = %s;" % json.dumps(cfprogs, ensure_ascii=False))
    ctx4.eval("S.region='all'; S.maleOnly=false; S.period='all'; S.target='all'; renderList();")
    lst = ctx4.eval("document.querySelector('#list').innerHTML")
    hint = ctx4.eval("document.querySelector('#hintline').innerHTML")
    check("겹치는 봉사 숨김", "겹치는 환경정화" not in lst, lst[:300])
    check("겹치지 않는 봉사는 표시", "오후 도서관 정리" in lst and "다른 날 박스 포장" in lst, lst[:300])
    check("카드 2건", lst.count('class="card"') == 2, lst.count('class="card"'))
    check("안내: 일정 겹침 1건 제외됨",
          "일정 겹침 1건 제외됨" in hint and 'id="clearSchedHint"' in hint, hint)
    check("passFilter 직접 검증",
          ctx4.eval("passFilter({d:'%s',st:'11:00',en:'14:00'}, scheds())" % _ds(7)) is False
          and ctx4.eval("passFilter({d:'%s',st:'15:00',en:'17:00'}, scheds())" % _ds(7)) is True)

    ctx4.eval("document.querySelector('#clearSchedHint').onclick()")
    lst = ctx4.eval("document.querySelector('#list').innerHTML")
    hint = ctx4.eval("document.querySelector('#hintline').innerHTML")
    check("제외 안내 클릭 → freeOnly false", ctx4.eval("S.freeOnly") is False)
    check("해제하면 겹치는 봉사 다시 표시", "겹치는 환경정화" in lst and lst.count('class="card"') == 3, lst.count('class="card"'))
    check("해제 시 제외 안내 사라짐", "일정 겹침" not in hint, hint)
    check("freeTgl aria-pressed=false 반영",
          ctx4.eval("document.querySelector('#freeTgl').getAttribute('aria-pressed')") == "false",
          ctx4.eval("document.querySelector('#freeTgl').getAttribute('aria-pressed')"))
    check("해제 상태가 sessionStorage view에 저장",
          ctx4.eval("JSON.parse(sessionStorage.getItem('view')).freeOnly") is False)

    ctx4.eval("document.querySelector('#freeTgl').onclick()")
    lst = ctx4.eval("document.querySelector('#list').innerHTML")
    check("다시 켜면 겹치는 봉사 숨김",
          ctx4.eval("S.freeOnly") is True and "겹치는 환경정화" not in lst, lst[:200])
    check("다시 켤 때 탭 유지(일정 있음)", ctx4.eval("S.tab") == "find", ctx4.eval("S.tab"))

    ctx5 = quickjs.Context()
    ctx5.eval(stub)
    ctx5.eval("sessionStorage.setItem('view', JSON.stringify({freeOnly:false, tab:'find'}));")
    ctx5.eval(js)
    check("sessionStorage view의 freeOnly=false 복원", ctx5.eval("S.freeOnly") is False, ctx5.eval("S.freeOnly"))

    ctx6 = quickjs.Context()
    ctx6.eval(stub)
    ctx6.eval("localStorage.setItem('sched:far', JSON.stringify({k:'sched:far', t:'date', date:'%s', s:'09:00', e:'12:00', n:'먼 일정', ts:1}));" % _ds(120))
    ctx6.eval(js)
    ctx6.eval("S.all = %s;" % json.dumps(cfprogs, ensure_ascii=False))
    ctx6.eval("S.region='all'; S.maleOnly=false; S.period='all'; S.target='all'; renderList();")
    hint = ctx6.eval("document.querySelector('#hintline').innerHTML")
    lst = ctx6.eval("document.querySelector('#list').innerHTML")
    check("일정은 있으나 겹침 0건: 기존 안내 유지",
          "내 일정 기준으로 거르는 중" in hint and "일정 겹침" not in hint, hint)
    check("겹침 0건: 3건 모두 표시", lst.count('class="card"') == 3, lst.count('class="card"'))

    print("\n총 실패 %d건" % len(failures))
    if failures:
        print("실패 항목: " + ", ".join(failures))
        return 1
    print("모든 검사 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
