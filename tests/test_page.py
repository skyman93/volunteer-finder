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
  * 일정 내보내기·가져오기(JSON 파일 다운로드·병합·중복 건너뜀·오류 시 보존)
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


def drain(ctx, limit=300):
    """quickjs 마이크로태스크(Promise .then)를 끝까지 실행한다."""
    n = 0
    while n < limit:
        try:
            if not ctx.execute_pending_job():
                break
        except Exception as e:  # noqa: BLE001
            print("  (pending job error: %r)" % (e,))
            break
        n += 1
    return n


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

    print("\n[10] 등록된 일정 바로 수정")
    ctx7 = quickjs.Context()
    ctx7.eval(stub)
    ctx7.eval("localStorage.setItem('sched:a', JSON.stringify({k:'sched:a', t:'dow', dw:[0,1,2,3,4], s:'08:30', e:'16:30', n:'학교', ts:100}));")
    ctx7.eval("localStorage.setItem('sched:b', JSON.stringify({k:'sched:b', t:'date', date:'%s', s:'10:00', e:'13:00', n:'학원', ts:200}));" % _ds(7))
    ctx7.eval(js)
    ctx7.eval("setTab('sched');")
    rows = ctx7.eval("document.querySelector('#schedList').innerHTML")
    check("일정 행마다 수정 버튼", rows.count('class="ebtn"') == 2 and 'data-edit="sched:a"' in rows, rows[:300])
    check("일정 행에 삭제 버튼 유지", rows.count('data-del=') == 2, rows.count('data-del='))

    ctx7.eval("startEditSched('sched:a');")
    check("수정 모드 진입: editSchedKey", ctx7.eval("S.editSchedKey") == "sched:a", ctx7.eval("S.editSchedKey"))
    check("폼 제목 '일정 수정'", ctx7.eval("document.querySelector('#schedFormTitle').textContent") == "일정 수정")
    check("저장 버튼 '수정 저장'", ctx7.eval("document.querySelector('#addSched').textContent") == "수정 저장")
    check("옆에 '수정 취소' 버튼 표시", ctx7.eval("document.querySelector('#cancelEdit').hidden") is False
          and 'id="cancelEdit" hidden>수정 취소</button>' in html)
    check("수정 모드 안내 문구", "원래 일정 자리" in ctx7.eval("document.querySelector('#schedFormLead').textContent"))
    check("반복 일정: 유형·요일 복원", ctx7.eval("S.schedType") == "dow"
          and ctx7.eval("JSON.stringify(S.dowPick)") == "[0,1,2,3,4]", ctx7.eval("JSON.stringify(S.dowPick)"))
    check("반복 일정: 시간·이름 복원",
          [ctx7.eval("document.querySelector('%s').value" % s) for s in ("#schedStart", "#schedEnd", "#schedName")]
          == ["08:30", "16:30", "학교"])
    check("반복 일정: 요일 필드 표시·날짜 필드 숨김",
          ctx7.eval("document.querySelector('#dowField').hidden") is False
          and ctx7.eval("document.querySelector('#dateField').hidden") is True)
    check("편집 중인 행 하이라이트", 'class="srow editing"' in ctx7.eval("document.querySelector('#schedList').innerHTML"))
    check("수정 누르면 폼으로 스크롤", ctx7.eval("document.querySelector('#schedFormPanel')._scrolled") is True)

    # 겹침 필터 즉시 재계산 확인용 봉사 (D+7 11:00–14:00, 지금은 학원 10:00–13:00 과 겹침)
    fixprogs = [
        {"id": "p:71", "s": "1365", "r": "성남", "t": "겹치는 환경정화", "o": "성남시", "d": _ds(7),
         "d2": _ds(7), "st": "11:00", "en": "14:00", "h": 3, "m": 1, "lv": 2, "rt": _ds(3),
         "w": True, "v": True, "tg": "y"},
    ]
    ctx7.eval("S.all = %s;" % json.dumps(fixprogs, ensure_ascii=False))
    ctx7.eval("S.region='all'; S.maleOnly=false; S.period='all'; S.target='all'; S.freeOnly=true; renderList();")
    lst = ctx7.eval("document.querySelector('#list').innerHTML")
    check("수정 전: 겹치는 봉사 숨김", "겹치는 환경정화" not in lst, lst[:200])

    ctx7.eval("startEditSched('sched:b');")
    check("특정 날짜 일정 복원", ctx7.eval("S.schedType") == "date"
          and ctx7.eval("document.querySelector('#schedDate').value") == _ds(7)
          and ctx7.eval("document.querySelector('#dowField').hidden") is True
          and ctx7.eval("document.querySelector('#dateField').hidden") is False)
    check("특정 날짜 일정 시간 복원",
          [ctx7.eval("document.querySelector('%s').value" % s) for s in ("#schedStart", "#schedEnd")]
          == ["10:00", "13:00"])

    # 학원 시간을 15:00–17:00 으로 바꿔 '수정 저장'
    ctx7.eval("document.querySelector('#schedStart').value='15:00';"
              "document.querySelector('#schedEnd').value='17:00';"
              "document.querySelector('#schedName').value='학원(변경)';"
              "document.querySelector('#addSched').onclick();")
    saved = json.loads(ctx7.eval("localStorage.getItem('sched:b')") or "{}")
    check("같은 키에 덮어쓰기(키 유지)", saved.get("k") == "sched:b", saved)
    check("원래 ts 유지", saved.get("ts") == 200, saved.get("ts"))
    check("고친 값 저장", saved.get("t") == "date" and saved.get("date") == _ds(7)
          and saved.get("s") == "15:00" and saved.get("e") == "17:00" and saved.get("n") == "학원(변경)", saved)
    check("일정 키 개수 유지(새 키 안 생김)",
          json.loads(ctx7.eval("JSON.stringify(LSK.keys('sched:').sort())")) == ["sched:a", "sched:b"],
          ctx7.eval("JSON.stringify(LSK.keys('sched:'))"))
    check("ts 순서 유지",
          ctx7.eval("scheds().sort((a,b)=>(a.ts||0)-(b.ts||0)).map(s=>s.k).join(',')") == "sched:a,sched:b")
    check("저장 후 편집 모드 해제", ctx7.eval("S.editSchedKey") is None, ctx7.eval("S.editSchedKey"))
    check("저장 후 폼 추가 모드 복귀",
          ctx7.eval("document.querySelector('#addSched').textContent") == "일정 추가"
          and ctx7.eval("document.querySelector('#cancelEdit').hidden") is True
          and ctx7.eval("document.querySelector('#schedFormTitle').textContent") == "내 일정 넣기")
    check("저장 후 폼 초기화",
          ctx7.eval("document.querySelector('#schedName').value") == ""
          and ctx7.eval("document.querySelector('#schedStart').value") == "09:00"
          and ctx7.eval("document.querySelector('#schedEnd').value") == "12:00")
    check("토스트 '일정을 수정했습니다'",
          ctx7.eval("document.querySelector('#toast').textContent") == "일정을 수정했습니다",
          ctx7.eval("document.querySelector('#toast').textContent"))
    rows = ctx7.eval("document.querySelector('#schedList').innerHTML")
    check("목록에 고친 이름·시간 반영·하이라이트 해제",
          "학원(변경)" in rows and "15:00–17:00" in rows and 'class="srow editing"' not in rows, rows[:300])
    lst = ctx7.eval("document.querySelector('#list').innerHTML")
    hint = ctx7.eval("document.querySelector('#hintline').innerHTML")
    check("겹침 필터 즉시 재계산: 이제 표시", "겹치는 환경정화" in lst, lst[:200])
    check("겹침 안내 사라짐", "일정 겹침" not in hint, hint)

    # 반복 일정을 특정 날짜(겹치는 시간)로 바꿔 저장하면 같은 키로 내용만 바뀌고 다시 걸러진다
    ctx7.eval("startEditSched('sched:a'); S.schedType='date'; syncSchedTypeUI();"
              "document.querySelector('#schedDate').value='%s';"
              "document.querySelector('#schedStart').value='11:00';"
              "document.querySelector('#schedEnd').value='14:00';"
              "document.querySelector('#schedName').value='겹치게'; addSched();" % _ds(7))
    saved_a = json.loads(ctx7.eval("localStorage.getItem('sched:a')") or "{}")
    check("유형 전환 저장도 같은 키·ts 유지", saved_a.get("k") == "sched:a" and saved_a.get("ts") == 100
          and saved_a.get("t") == "date" and saved_a.get("date") == _ds(7), saved_a)
    lst = ctx7.eval("document.querySelector('#list').innerHTML")
    hint = ctx7.eval("document.querySelector('#hintline').innerHTML")
    check("겹침 필터 즉시 재계산: 다시 숨김", "겹치는 환경정화" not in lst, lst[:200])
    check("겹침 안내 다시 표시", "일정 겹침 1건 제외됨" in hint, hint)

    # 수정 취소
    ctx7.eval("startEditSched('sched:b');")
    ctx7.eval("document.querySelector('#schedName').value='저장 안 될 값';"
              "document.querySelector('#cancelEdit').onclick();")
    check("수정 취소: 저장값 그대로",
          json.loads(ctx7.eval("localStorage.getItem('sched:b')")).get("n") == "학원(변경)")
    check("수정 취소 후 추가 모드 복귀",
          ctx7.eval("S.editSchedKey") is None
          and ctx7.eval("document.querySelector('#addSched').textContent") == "일정 추가"
          and ctx7.eval("document.querySelector('#schedFormTitle').textContent") == "내 일정 넣기"
          and ctx7.eval("document.querySelector('#cancelEdit').hidden") is True)
    check("수정 취소 후 하이라이트 해제",
          'class="srow editing"' not in ctx7.eval("document.querySelector('#schedList').innerHTML"))

    # 수정 중인 일정의 ✕ 삭제 → 편집 모드 해제 + 항목 삭제
    ctx7.eval("startEditSched('sched:a');")
    check("삭제 전 편집 중", ctx7.eval("S.editSchedKey") == "sched:a")
    ctx7.eval("deleteSched('sched:a');")
    check("편집 중 일정 삭제 → 키 제거", ctx7.eval("localStorage.getItem('sched:a')") is None)
    check("편집 중 일정 삭제 → 편집 모드 해제·폼 추가 모드",
          ctx7.eval("S.editSchedKey") is None
          and ctx7.eval("document.querySelector('#schedFormTitle').textContent") == "내 일정 넣기"
          and ctx7.eval("document.querySelector('#addSched').textContent") == "일정 추가")
    check("삭제 후 토스트", ctx7.eval("document.querySelector('#toast').textContent") == "일정을 지웠습니다")

    # 추가 모드는 그대로 동작(새 키 생성)
    ctx7.eval("document.querySelector('#schedName').value='새 일정'; document.querySelector('#addSched').onclick();")
    check("추가 모드로 새 일정 생성",
          ctx7.eval("LSK.keys('sched:').length") == 2
          and "새 일정" in ctx7.eval("document.querySelector('#schedList').innerHTML")
          and ctx7.eval("document.querySelector('#toast').textContent") == "일정을 넣었습니다",
          ctx7.eval("JSON.stringify(LSK.keys('sched:'))"))

    print("\n[11] 진입 시 자동 동기화 (api/refresh 백그라운드 1회)")
    old_meta = {
        "fetched_at": "2026-12-19T09:00:00+09:00",
        "counts": {"성남": 20, "용인": 30, "서울": 25, "전국": 2, "total": 77},
        "sources": [
            {"name": "두볼(청소년자원봉사)", "ok": True, "n": 25},
            {"name": "1365·성남센터", "ok": True, "n": 20},
            {"name": "1365 포털(브라우저 동기화)", "ok": True, "n": 30},
        ],
        "p1365": {"count": 30, "collected": 110, "fetched_at": "2026-12-09T20:36:13+09:00"},
        "portal1365": {"ok": True, "note": "1365.go.kr 모집중·청소년 공고를 브라우저로 직접 받아와 합쳤습니다 · 동기화 2026-12-09 20:36."},
        "stale": False, "errors": [],
    }
    new_meta = json.loads(json.dumps(old_meta, ensure_ascii=False))
    new_meta["fetched_at"] = "2026-12-19T10:05:00+09:00"
    new_meta["counts"] = {"성남": 21, "용인": 30, "서울": 25, "전국": 2, "total": 78}
    new_meta["portal1365"] = {
        "ok": True, "direct": False, "why": "TimeoutError",
        "note": "1365.go.kr 모집중·청소년 공고는 브라우저로 직접 받아 둔 스냅샷(2026-12-09 20:36 동기화) 기준입니다. "
                "1365.go.kr 본사는 이 백엔드에서 직접 연결할 수 없어(TimeoutError) 열 때마다 새로 받아오지는 못합니다.",
    }
    old_progs = [
        {"id": "p:81", "s": "1365", "r": "성남", "t": "이전 목록 봉사", "o": "성남시", "d": _ds(5),
         "d2": _ds(5), "st": "10:00", "en": "12:00", "h": 2, "m": 1, "lv": 2, "rt": _ds(3),
         "w": True, "v": True, "tg": "y"},
    ]
    new_progs = old_progs + [
        {"id": "p:82", "s": "1365", "r": "성남", "t": "새로 받은 봉사", "o": "성남시", "d": _ds(6),
         "d2": _ds(6), "st": "10:00", "en": "12:00", "h": 2, "m": 1, "lv": 1, "rt": _ds(4),
         "w": True, "v": True, "tg": "y"},
    ]
    fix = {
        "load_old": old_meta, "load_new": new_meta,
        "prog_old": {"programs": old_progs, "fetched_at": old_meta["fetched_at"], "counts": old_meta["counts"], "errors": [], "stale": False},
        "prog_new": {"programs": new_progs, "fetched_at": new_meta["fetched_at"], "counts": new_meta["counts"], "errors": [], "stale": False},
        "refresh": {"ok": True, "fetched_at": new_meta["fetched_at"], "counts": new_meta["counts"]},
    }
    handler_js = """
    window.__phase = 0;
    window.__refreshReady = false;
    window.__pending = [];
    window.__fetchHandler = function (url) {
      var u = String(url);
      function resp(body) { return Promise.resolve({ ok: true, status: 200, json: function () { return Promise.resolve(body); } }); }
      if (u.indexOf('api/refresh') === 0) {
        if (!window.__refreshReady) return new Promise(function (res) { window.__pending.push(res); });
        return resp(window.__fix.refresh);
      }
      if (u.indexOf('api/load') === 0) return resp(window.__phase === 0 ? window.__fix.load_old : window.__fix.load_new);
      if (u.indexOf('api/programs') === 0) return resp(window.__phase === 0 ? window.__fix.prog_old : window.__fix.prog_new);
      if (u.indexOf('api/details') === 0) return resp({ details: {} });
      return resp({});
    };
    """
    ctx8 = quickjs.Context()
    ctx8.eval(stub)
    ctx8.eval("sessionStorage.setItem('view', JSON.stringify({tab:'sched'}));")
    ctx8.eval("window.__fix = %s;" % json.dumps(fix, ensure_ascii=False))
    ctx8.eval(handler_js)
    ctx8.eval(js)
    drain(ctx8)
    fetches = json.loads(ctx8.eval("JSON.stringify(window.__fetches)"))
    check("부팅: api/load → api/programs 먼저", fetches[:2] == ["api/load", "api/programs"], fetches)
    check("이어서 api/refresh 1회 호출", len(fetches) >= 3 and fetches[2] == "api/refresh" and fetches.count("api/refresh") == 1, fetches)
    check("동기화 진행 중 S.syncing=true", ctx8.eval("S.syncing") is True)
    check("진행 중 헤더에 동기화 상태 표시",
          "다시 받아오는 중" in ctx8.eval("document.querySelector('#srcnote').innerHTML"),
          ctx8.eval("document.querySelector('#srcnote').innerHTML"))
    lst = ctx8.eval("document.querySelector('#list').innerHTML")
    check("동기화 전 캐시 목록 먼저 표시", "이전 목록 봉사" in lst, lst[:200])
    ctx8.eval("syncOnEntry(); syncOnEntry();")
    drain(ctx8)
    fetches2 = json.loads(ctx8.eval("JSON.stringify(window.__fetches)"))
    check("진행 중 중복 api/refresh 없음 (S.syncing 가드)", fetches2.count("api/refresh") == 1, fetches2)
    ctx8.eval("window.__refreshReady = true; window.__phase = 1;"
              "var res = window.__pending.shift();"
              "res({ok:true, status:200, json:function(){ return Promise.resolve(window.__fix.refresh); }});")
    drain(ctx8)
    fetches3 = json.loads(ctx8.eval("JSON.stringify(window.__fetches)"))
    check("리프레시 후 api/load·api/programs 재조회",
          fetches3[3:5] == ["api/load", "api/programs"] and fetches3.count("api/refresh") == 1, fetches3)
    check("동기화 완료 후 S.syncing=false·syncFailed=false",
          ctx8.eval("S.syncing") is False and ctx8.eval("S.syncFailed") is False)
    lst = ctx8.eval("document.querySelector('#list').innerHTML")
    check("새 목록으로 조용히 갱신", "새로 받은 봉사" in lst, lst[:300])
    stat = ctx8.eval("document.querySelector('#statline').innerHTML")
    check("헤더 건수 갱신", "78" in stat, stat)
    note = ctx8.eval("document.querySelector('#srcnote').innerHTML")
    check("헤더 기준 시각 갱신", "12-19 10:05" in note, note)
    check("1365 스냅샷 시각·직접 연결 불가 안내 표시",
          "2026-12-09 20:36" in note and "직접 연결할 수 없어" in note, note)
    check("동기화 완료 후 진행 문구 사라짐", "다시 받아오는 중" not in note, note)
    check("동기화가 보고 있던 탭을 바꾸지 않음", ctx8.eval("S.tab") == "sched", ctx8.eval("S.tab"))

    print("\n[12] 동기화 실패 시 조용히 캐시 유지")
    ctx9 = quickjs.Context()
    ctx9.eval(stub)
    ctx9.eval("window.__fix = %s;" % json.dumps(fix, ensure_ascii=False))
    ctx9.eval("""
    window.__fetchHandler = function (url) {
      var u = String(url);
      function resp(body) { return Promise.resolve({ ok: true, status: 200, json: function () { return Promise.resolve(body); } }); }
      if (u.indexOf('api/refresh') === 0) return Promise.reject(new Error('HTTP 500'));
      if (u.indexOf('api/load') === 0) return resp(window.__fix.load_old);
      if (u.indexOf('api/programs') === 0) return resp(window.__fix.prog_old);
      return resp({ details: {} });
    };
    """)
    ctx9.eval(js)
    drain(ctx9)
    fetches = json.loads(ctx9.eval("JSON.stringify(window.__fetches)"))
    check("실패해도 api/refresh 는 1회 시도", fetches.count("api/refresh") == 1, fetches)
    check("실패 시 S.syncing=false·syncFailed=true",
          ctx9.eval("S.syncing") is False and ctx9.eval("S.syncFailed") is True,
          (ctx9.eval("S.syncing"), ctx9.eval("S.syncFailed")))
    lst = ctx9.eval("document.querySelector('#list').innerHTML")
    check("실패해도 캐시 목록 유지", "이전 목록 봉사" in lst, lst[:200])
    note = ctx9.eval("document.querySelector('#srcnote').innerHTML")
    check("실패 상태를 헤더에 표시", "최신 동기화에 실패" in note, note)

    print("\n[13] 미니앱 initialData 부팅 + 진입 동기화")
    ctx10 = quickjs.Context()
    ctx10.eval(stub)
    ctx10.eval("window.initialData = %s;" % json.dumps(old_meta, ensure_ascii=False))
    ctx10.eval("window.__fix = %s;" % json.dumps(fix, ensure_ascii=False))
    ctx10.eval(handler_js)
    ctx10.eval("window.__phase = 1; window.__refreshReady = true;")
    ctx10.eval(js)
    note0 = ctx10.eval("document.querySelector('#srcnote').innerHTML")
    check("initialData의 1365 안내 즉시 표시", "2026-12-09 20:36" in note0, note0)
    drain(ctx10)
    fetches = json.loads(ctx10.eval("JSON.stringify(window.__fetches)"))
    check("initialData 있으면 api/programs 먼저", fetches[:1] == ["api/programs"], fetches)
    check("이어서 api/refresh 1회", fetches.count("api/refresh") == 1 and "api/load" in fetches, fetches)
    check("미니앱도 동기화 후 새 목록", "새로 받은 봉사" in ctx10.eval("document.querySelector('#list').innerHTML"))
    note = ctx10.eval("document.querySelector('#srcnote').innerHTML")
    check("미니앱 헤더에 갱신된 동기화 상태", "12-19 10:05" in note and "직접 연결할 수 없어" in note, note)

    print("\n[14] 일정 내보내기·가져오기")
    check("내보내기 버튼 #exportSched", 'id="exportSched"' in html)
    check("가져오기 버튼 #importSched", 'id="importSched"' in html)
    check("파일 입력 #importSchedFile (json accept·hidden)",
          'id="importSchedFile"' in html and 'accept=".json,application/json"' in html
          and re.search(r'<input[^>]*id="importSchedFile"[^>]*hidden', html) is not None)
    check("저장 안내 한 줄", "이 브라우저에만 저장됩니다. 다른 기기로 옮길 때 파일로 내보내고 가져오세요." in html)
    check("내보내기·가져오기 버튼 터치 높이 44px 이상 CSS", ".schedio .btn{" in html and "min-height:44px" in html)

    # 14-1 내보내기: 일정 0건 가드
    ctx11 = quickjs.Context()
    ctx11.eval(stub)
    ctx11.eval(js)
    created_before = ctx11.eval("window.__created.length")
    ctx11.eval("document.querySelector('#exportSched').onclick()")
    check("빈 목록 내보내기 토스트", ctx11.eval("document.querySelector('#toast').textContent") == "내보낼 일정이 없습니다",
          ctx11.eval("document.querySelector('#toast').textContent"))
    check("빈 목록이면 다운로드 안 함", ctx11.eval("window.__created.length") == created_before)

    # 14-2 내보내기: JSON 포맷·내용·파일 이름·revoke
    ctx12 = quickjs.Context()
    ctx12.eval(stub)
    ctx12.eval("localStorage.setItem('sched:b', JSON.stringify({k:'sched:b', t:'date', date:'2026-12-24', s:'10:00', e:'13:00', n:'학원', ts:200}));")
    ctx12.eval("localStorage.setItem('sched:a', JSON.stringify({k:'sched:a', t:'dow', dw:[4,0,2,1,3], s:'08:30', e:'16:30', n:'학교', ts:100}));")
    ctx12.eval(js)
    ctx12.eval("document.querySelector('#exportSched').onclick()")
    check("내보내기 토스트 2건", ctx12.eval("document.querySelector('#toast').textContent") == "2개 일정을 내보냈습니다",
          ctx12.eval("document.querySelector('#toast').textContent"))
    exp = json.loads(ctx12.eval("""(function(){
      var a = window.__created[window.__created.length - 1];
      var blob = window.__blobUrls[a.href];
      return JSON.stringify({clicked: a._clicked || 0, download: a.download, href: a.href,
        type: blob ? blob.type : null, text: blob ? blob.parts.join('') : null,
        revoked: window.__revoked.slice()});
    })()"""))
    check("다운로드 링크 클릭", exp["clicked"] == 1, exp["clicked"])
    check("파일 이름 volunteer-schedules-YYYY-MM-DD.json",
          exp["download"] == "volunteer-schedules-%s.json" % _TODAY.isoformat(), exp["download"])
    check("Blob MIME application/json", exp["type"] == "application/json", exp["type"])
    payload = json.loads(exp["text"] or "{}")
    check("format·version", payload.get("format") == "volunteer-finder-schedules" and payload.get("version") == 1,
          list(payload.keys()))
    check("exported_at ISO 시각", isinstance(payload.get("exported_at"), str) and "T" in payload["exported_at"]
          and payload["exported_at"].endswith("Z"), payload.get("exported_at"))
    sch = payload.get("schedules") or []
    check("일정 2건 ts 순", [x.get("n") for x in sch] == ["학교", "학원"], sch)
    check("반복 일정: 요일 정렬 배열·내용", len(sch) > 0 and sch[0].get("t") == "dow" and sch[0].get("dw") == [0, 1, 2, 3, 4]
          and sch[0].get("s") == "08:30" and sch[0].get("e") == "16:30", sch[:1])
    check("날짜 일정: date·내용", len(sch) > 1 and sch[1].get("t") == "date" and sch[1].get("date") == "2026-12-24"
          and sch[1].get("s") == "10:00" and sch[1].get("e") == "13:00", sch[1:2])
    check("내보낸 일정에 k·ts 포함", len(sch) > 0 and sch[0].get("k") == "sched:a" and sch[0].get("ts") == 100, sch[:1])
    check("revoke 전에는 URL 유지", exp["revoked"] == [] and exp["href"].startswith("blob:"), exp["revoked"])
    ctx12.eval("window.__flushTimers()")
    check("URL.revokeObjectURL 호출", json.loads(ctx12.eval("JSON.stringify(window.__revoked)")) == [exp["href"]])
    check("revoke 후 URL 정리", ctx12.eval("Object.keys(window.__blobUrls).length") == 0)

    # 14-3 가져오기: 병합(기존 보존·중복 건너뜀·키 재사용/생성)
    ctx13 = quickjs.Context()
    ctx13.eval(stub)
    ctx13.eval("localStorage.setItem('sched:a', JSON.stringify({k:'sched:a', t:'dow', dw:[0,1,2,3,4], s:'08:30', e:'16:30', n:'학교', ts:100}));")
    ctx13.eval(js)
    imp_doc = {
        "format": "volunteer-finder-schedules",
        "version": 1,
        "exported_at": "2026-12-19T01:00:00.000Z",
        "schedules": [
            {"t": "dow", "dw": [4, 3, 2, 1, 0], "s": "08:30", "e": "16:30", "n": "학교", "k": "sched:dup", "ts": 50},
            {"t": "dow", "dw": [5], "s": "10:00", "e": "13:00", "n": "토요 학원", "k": "sched:imp1", "ts": 300},
            {"t": "date", "date": "2026-12-31", "s": "14:00", "e": "16:00", "n": "봉사 준비", "k": "sched:a", "ts": 400},
            {"t": "date", "date": "2027-01-05", "s": "09:00", "e": "11:00", "n": "시험"},
        ],
    }
    imp_text = json.dumps(imp_doc, ensure_ascii=False)
    ctx13.eval("sessionStorage.removeItem('view');")
    ctx13.eval("importSchedText(%s)" % json.dumps(imp_text))
    check("병합 가져오기 토스트(중복 표시)",
          ctx13.eval("document.querySelector('#toast').textContent") == "3개 일정을 가져왔습니다 (중복 1건 건너뜀)",
          ctx13.eval("document.querySelector('#toast').textContent"))
    snap = json.loads(ctx13.eval("JSON.stringify(LSK.keys('sched:').slice().sort().map(k => LSK.get(k)))"))
    check("가져온 뒤 4건", len(snap) == 4, [s.get("n") for s in snap])
    by_name = {s.get("n"): s for s in snap}
    check("기존 일정 보존(같은 키·내용)", by_name["학교"]["k"] == "sched:a" and by_name["학교"]["s"] == "08:30"
          and by_name["학교"]["ts"] == 100, by_name.get("학교"))
    check("중복 항목의 키 sched:dup 는 저장 안 함",
          "sched:dup" not in json.loads(ctx13.eval("JSON.stringify(LSK.keys('sched:'))")))
    check("충돌 없는 k 그대로 사용(k·ts 유지)", by_name["토요 학원"]["k"] == "sched:imp1"
          and by_name["토요 학원"]["ts"] == 300 and by_name["토요 학원"]["dw"] == [5], by_name.get("토요 학원"))
    check("기존 키와 겹치면 새 키 생성", by_name["봉사 준비"]["k"].startswith("sched:")
          and by_name["봉사 준비"]["k"] != "sched:a" and by_name["봉사 준비"]["date"] == "2026-12-31",
          by_name.get("봉사 준비"))
    now_ms = ctx13.eval("Date.now()")
    sy = by_name.get("시험", {})
    check("k·ts 없으면 새 키·ts 생성", isinstance(sy.get("k"), str) and sy["k"].startswith("sched:")
          and isinstance(sy.get("ts"), (int, float)) and abs(sy["ts"] - now_ms) < 60000, sy)
    check("키 중복 없음", len({s.get("k") for s in snap}) == 4)
    rows = ctx13.eval("document.querySelector('#schedList').innerHTML")
    check("가져오기 후 등록 일정 목록 즉시 갱신",
          all(x in rows for x in ("토요 학원", "봉사 준비", "시험"))
          and "4개" in ctx13.eval("document.querySelector('#schedCount').textContent"),
          ctx13.eval("document.querySelector('#schedCount').textContent"))
    check("가져오기 후 saveView 호출(view 저장)", ctx13.eval("sessionStorage.getItem('view')") is not None)

    arr_text = json.dumps([{"t": "dow", "dw": [6], "s": "13:00", "e": "15:00", "n": "일요일 봉사"}], ensure_ascii=False)
    ctx13.eval("importSchedText(%s)" % json.dumps(arr_text))
    check("최상위 배열도 허용",
          ctx13.eval("document.querySelector('#toast').textContent") == "1개 일정을 가져왔습니다"
          and ctx13.eval("LSK.keys('sched:').length") == 5,
          (ctx13.eval("document.querySelector('#toast').textContent"), ctx13.eval("LSK.keys('sched:').length")))

    ctx13.eval("importSchedText(%s)" % json.dumps(imp_text))
    check("모두 중복이면 안내",
          ctx13.eval("document.querySelector('#toast').textContent") == "새로 추가할 일정이 없습니다 (중복 4건)",
          ctx13.eval("document.querySelector('#toast').textContent"))
    check("모두 중복이면 건수 유지", ctx13.eval("LSK.keys('sched:').length") == 5)

    # 잘못된 JSON·구조·형식: 기존 일정 그대로, 오류 토스트
    bad_cases = [
        ("JSON 아님", "{not json"),
        ("schedules 없는 객체", json.dumps({"foo": 1})),
        ("schedules가 배열 아님", json.dumps({"schedules": {"a": 1}})),
        ("빈 schedules", json.dumps({"format": "volunteer-finder-schedules", "version": 1, "schedules": []})),
        ("dw 비어 있음", json.dumps({"schedules": [{"t": "dow", "dw": [], "s": "09:00", "e": "10:00", "n": "x"}]})),
        ("dw 정수 아님", json.dumps({"schedules": [{"t": "dow", "dw": [0, "1"], "s": "09:00", "e": "10:00"}]})),
        ("dw 범위 밖", json.dumps({"schedules": [{"t": "dow", "dw": [0, 7], "s": "09:00", "e": "10:00"}]})),
        ("시작 시간 형식", json.dumps({"schedules": [{"t": "dow", "dw": [0], "s": "9:00", "e": "10:00"}]})),
        ("종료 시간 형식", json.dumps({"schedules": [{"t": "date", "date": "2026-12-24", "s": "09:00", "e": "24:00"}]})),
        ("날짜 형식", json.dumps({"schedules": [{"t": "date", "date": "2026-13-40", "s": "09:00", "e": "10:00"}]})),
        ("날짜 형식(슬래시)", json.dumps({"schedules": [{"t": "date", "date": "2026/12/24", "s": "09:00", "e": "10:00"}]})),
        ("t 없음", json.dumps({"schedules": [{"dw": [0], "s": "09:00", "e": "10:00"}]})),
        ("항목이 객체 아님", json.dumps({"schedules": ["abc", 1, None]})),
    ]
    before_count = ctx13.eval("LSK.keys('sched:').length")
    before_keys = ctx13.eval("JSON.stringify(LSK.keys('sched:').sort())")
    for label, text in bad_cases:
        ctx13.eval("importSchedText(%s)" % json.dumps(text))
        t = ctx13.eval("document.querySelector('#toast').textContent")
        check("잘못된 파일 거부: " + label,
              t == "올바른 일정 파일이 아닙니다"
              and ctx13.eval("LSK.keys('sched:').length") == before_count
              and ctx13.eval("JSON.stringify(LSK.keys('sched:').sort())") == before_keys,
              (t, ctx13.eval("LSK.keys('sched:').length")))

    # 14-4 파일 선택(input change) · 가져오기 후 겹침 필터 즉시 재계산 · value 초기화
    ctx14 = quickjs.Context()
    ctx14.eval(stub)
    ctx14.eval(js)
    of_progs = [
        {"id": "p:91", "s": "1365", "r": "성남", "t": "겹치는 환경정화", "o": "성남시", "d": _ds(7),
         "d2": _ds(7), "st": "11:00", "en": "14:00", "h": 3, "m": 1, "lv": 2, "rt": _ds(3), "w": True, "v": True, "tg": "y"},
        {"id": "p:92", "s": "1365", "r": "성남", "t": "오후 도서관 정리", "o": "성남시", "d": _ds(7),
         "d2": _ds(7), "st": "15:00", "en": "17:00", "h": 2, "m": 1, "lv": 1, "rt": _ds(3), "w": True, "v": True, "tg": "y"},
    ]
    ctx14.eval("S.all = %s;" % json.dumps(of_progs, ensure_ascii=False))
    ctx14.eval("S.region='all'; S.maleOnly=false; S.period='all'; S.target='all'; S.freeOnly=true; renderList();")
    lst0 = ctx14.eval("document.querySelector('#list').innerHTML")
    check("가져오기 전: 두 봉사 모두 표시", "겹치는 환경정화" in lst0 and "오후 도서관 정리" in lst0)
    check("가져오기 전: 일정 0건", ctx14.eval("LSK.keys('sched:').length") == 0)

    ctx14.eval("document.querySelector('#importSched').onclick()")
    check("가져오기 버튼 → 숨긴 파일 입력 클릭",
          ctx14.eval("document.querySelector('#importSchedFile')._clicked") == 1,
          ctx14.eval("document.querySelector('#importSchedFile')._clicked"))

    file_doc = {"format": "volunteer-finder-schedules", "version": 1,
                "exported_at": "2026-12-19T01:00:00.000Z",
                "schedules": [{"t": "date", "date": _ds(7), "s": "10:00", "e": "13:00", "n": "학원", "k": "sched:in", "ts": 10}]}
    ctx14.eval("""
      var inp = document.querySelector('#importSchedFile');
      inp.value = 'C:\\\\fakepath\\\\volunteer-schedules.json';
      inp.files = [{ name: 'volunteer-schedules.json', text: function () { return Promise.resolve(%s); } }];
      inp.onchange();
    """ % json.dumps(json.dumps(file_doc, ensure_ascii=False)))
    drain(ctx14)
    check("파일 선택 후 일정 저장",
          ctx14.eval("LSK.keys('sched:').length") == 1
          and json.loads(ctx14.eval("localStorage.getItem('sched:in')") or "{}").get("n") == "학원",
          ctx14.eval("localStorage.getItem('sched:in')"))
    check("파일 선택 후 input.value 초기화",
          ctx14.eval("document.querySelector('#importSchedFile').value") == "",
          ctx14.eval("document.querySelector('#importSchedFile').value"))
    lst = ctx14.eval("document.querySelector('#list').innerHTML")
    hint = ctx14.eval("document.querySelector('#hintline').innerHTML")
    check("가져오기 후 겹침 필터 즉시 재계산: 겹치는 봉사 숨김",
          "겹치는 환경정화" not in lst and "오후 도서관 정리" in lst, lst[:200])
    check("가져오기 후 안내: 일정 겹침 1건 제외됨", "일정 겹침 1건 제외됨" in hint, hint)
    check("가져오기 후 등록 일정 목록 갱신", "학원" in ctx14.eval("document.querySelector('#schedList').innerHTML"))
    check("가져오기 토스트",
          ctx14.eval("document.querySelector('#toast').textContent") == "1개 일정을 가져왔습니다",
          ctx14.eval("document.querySelector('#toast').textContent"))

    # 같은 파일을 다시 골라도 change 동작(value 초기화 확인)
    ctx14.eval("""
      var inp2 = document.querySelector('#importSchedFile');
      inp2.value = 'C:\\\\fakepath\\\\volunteer-schedules.json';
      inp2.files = [{ name: 'volunteer-schedules.json', text: function () { return Promise.resolve(%s); } }];
      inp2.onchange();
    """ % json.dumps(json.dumps(file_doc, ensure_ascii=False)))
    drain(ctx14)
    check("같은 파일 다시 선택: 중복 안내·value 초기화·건수 유지",
          ctx14.eval("document.querySelector('#toast').textContent") == "새로 추가할 일정이 없습니다 (중복 1건)"
          and ctx14.eval("document.querySelector('#importSchedFile').value") == ""
          and ctx14.eval("LSK.keys('sched:').length") == 1,
          (ctx14.eval("document.querySelector('#toast').textContent"),
           ctx14.eval("document.querySelector('#importSchedFile').value")))

    ctx14.eval("""
      var inp3 = document.querySelector('#importSchedFile');
      inp3.value = 'C:\\\\fakepath\\\\bad.json';
      inp3.files = [{ name: 'bad.json', text: function () { return Promise.resolve('{broken'); } }];
      inp3.onchange();
    """)
    drain(ctx14)
    check("잘못된 파일: 토스트·기존 일정 보존·value 초기화",
          ctx14.eval("document.querySelector('#toast').textContent") == "올바른 일정 파일이 아닙니다"
          and ctx14.eval("LSK.keys('sched:').length") == 1
          and ctx14.eval("document.querySelector('#importSchedFile').value") == "",
          (ctx14.eval("document.querySelector('#toast').textContent"),
           ctx14.eval("document.querySelector('#importSchedFile').value")))

    # 14-5 편집 모드와 충돌 없음: 편집 중인 키와 같은 k 를 가져와도 덮어쓰지 않고 새 키로 추가
    ctx15 = quickjs.Context()
    ctx15.eval(stub)
    ctx15.eval("localStorage.setItem('sched:a', JSON.stringify({k:'sched:a', t:'dow', dw:[0,1], s:'08:00', e:'09:00', n:'기존', ts:10}));")
    ctx15.eval(js)
    ctx15.eval("startEditSched('sched:a');")
    edit_text = json.dumps({"schedules": [{"t": "dow", "dw": [3], "s": "10:00", "e": "12:00", "n": "새것", "k": "sched:a", "ts": 20}]},
                           ensure_ascii=False)
    ctx15.eval("importSchedText(%s)" % json.dumps(edit_text))
    old = json.loads(ctx15.eval("localStorage.getItem('sched:a')") or "{}")
    new_list = json.loads(ctx15.eval("JSON.stringify(LSK.keys('sched:').sort().map(k => LSK.get(k)))"))
    new_item = [x for x in new_list if x.get("n") == "새것"]
    check("편집 중 가져오기: 편집 키·기존 일정 유지",
          ctx15.eval("S.editSchedKey") == "sched:a"
          and old.get("n") == "기존" and old.get("s") == "08:00"
          and ctx15.eval("document.querySelector('#schedFormTitle').textContent") == "일정 수정", old)
    check("편집 중 가져오기: 새 일정은 다른 키로 추가",
          len(new_item) == 1 and new_item[0].get("k") != "sched:a", new_item)

    print("\n총 실패 %d건" % len(failures))
    if failures:
        print("실패 항목: " + ", ".join(failures))
        return 1
    print("모든 검사 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
