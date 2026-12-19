#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""청소년 봉사 찾기 — 백엔드 (Vercel Python Serverless 진입점)

Vercel에서는 프로젝트 디렉토리가 읽기 전용이고 /tmp 만 쓸 수 있으므로
SQLite 목록 캐시는 /tmp/volunteer-cache.db 에 저장한다(웜 인스턴스 안에서만 유지).
1365_snapshot.json / data_1365.py 는 배포 번들에 포함된 이 폴더(api/)에서 읽는다.

공개 목록을 실제로 긁어와 30분 캐시로 제공한다.
  * 두볼(e청소년 청소년자원봉사) 봉사활동 모집 목록 — youth.go.kr
  * 성남시자원봉사센터 '신청하기' 목록 (1365 자원봉사포털 연계 공고) — volunteer.seongnam.go.kr
1365.go.kr 본사는 이 백엔드가 돌아가는 네트워크에서 TCP 연결이 막혀 있다(연결 타임아웃).
그래서 1365 포털 공고(용인·성남·서울, 모집중·청소년)는 브라우저로 직접 받아
같은 폴더의 1365_snapshot.json 에 저장해 두고, 이 파일을 위 두 목록과 병합한다.
"""

import os
import re
import json
import time
import sqlite3
import datetime
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, wait

import requests
from flask import Flask, jsonify, request

app = Flask(__name__)

# ---------------------------------------------------------------- 기본 설정
KST = datetime.timezone(datetime.timedelta(hours=9))
HERE = os.path.dirname(os.path.abspath(__file__))


def _writable_dir(candidates):
    """쓸 수 있는 첫 디렉토리. Vercel 은 프로젝트 폴더가 읽기 전용이라 늘 /tmp 로 떨어진다."""
    for d in candidates:
        if not d:
            continue
        try:
            os.makedirs(d, exist_ok=True)
            probe = os.path.join(d, ".write-probe")
            with open(probe, "w") as f:
                f.write("ok")
            os.remove(probe)
            return d
        except Exception:
            continue
    return "/tmp"


DATA_DIR = _writable_dir([os.environ.get("DATA_DIR"),
                          "/tmp" if os.environ.get("VERCEL") else None,
                          HERE])
DB_PATH = os.path.join(DATA_DIR, "volunteer-cache.db")

LIST_TTL = 30 * 60          # 목록 캐시 30분
DETAIL_TTL = 6 * 60 * 60    # 상세 캐시 6시간
SCRAPE_BUDGET = 6.8         # 한 요청에 쓸 스크래핑 예산(초). 백엔드 요청 제한은 10초.
TIMEOUT = 12

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"}

DOVOL_BASE = "https://www.youth.go.kr/youth/dvl/ey/vlntwkAct/"
DOVOL_LIST = DOVOL_BASE + "vlntwkActRcritLstForm.yt"
DOVOL_DTL = DOVOL_BASE + "vlntwkActRcritDtl.yt"
DOVOL_FORM = DOVOL_LIST + "?curMenuSn=434"
SN_BASE = "https://volunteer.seongnam.go.kr/main.php"

# 1365 자원봉사포털(브라우저 동기화 스냅샷)
SNAP1365_FILE = "1365_snapshot.json"
SNAP1365_URL = ("https://www.1365.go.kr/vols/1572247904127/partcptn/timeCptn.do"
                "?type=show&progrmRegistNo=")

_DB_LOCK = threading.Lock()


# ---------------------------------------------------------------- 캐시(sqlite)
def _db():
    global DB_PATH
    try:
        con = sqlite3.connect(DB_PATH, timeout=8)
    except Exception:
        DB_PATH = os.path.join("/tmp", "volunteer-cache.db")
        con = sqlite3.connect(DB_PATH, timeout=8)
    con.execute("CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, ts REAL, v TEXT)")
    return con


def cache_get(key, ttl):
    try:
        with _DB_LOCK:
            con = _db()
            row = con.execute("SELECT ts, v FROM cache WHERE k=?", (key,)).fetchone()
            con.close()
        if not row:
            return None
        ts, v = row
        if ttl is not None and time.time() - ts > ttl:
            return None
        return json.loads(v)
    except Exception:
        return None


def cache_peek(key):
    """TTL과 상관없이 마지막으로 저장된 값(장애 시 폴백)."""
    try:
        with _DB_LOCK:
            con = _db()
            row = con.execute("SELECT ts, v FROM cache WHERE k=?", (key,)).fetchone()
            con.close()
        if not row:
            return None, None
        return json.loads(row[1]), row[0]
    except Exception:
        return None, None


def cache_set(key, obj):
    try:
        with _DB_LOCK:
            con = _db()
            con.execute("INSERT OR REPLACE INTO cache (k, ts, v) VALUES (?,?,?)",
                        (key, time.time(), json.dumps(obj, ensure_ascii=False)))
            con.commit()
            con.close()
    except Exception:
        pass


# ---------------------------------------------------------------- 공통 유틸
def today_kst():
    return datetime.datetime.now(KST).date()


def clean(s):
    if not s:
        return ""
    s = re.sub(r"<br\s*/?>", " ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&#39;", "'")
    return re.sub(r"\s+", " ", s).strip()


def get(url, params=None, session=None, timeout=TIMEOUT):
    s = session or requests
    r = s.get(url, params=params, headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    r.encoding = "utf-8"
    return r.text


def parse_range(text):
    """'2026-12-11 ~ 2026-12-20' -> ('2026-12-11', '2026-12-20')"""
    m = re.findall(r"(\d{4}-\d{2}-\d{2})", text or "")
    if not m:
        return None, None
    return m[0], (m[1] if len(m) > 1 else m[0])


def dows_between(a, b, cap=70):
    """기간에 포함된 요일(0=월 … 6=일). 기간이 길면 cap일까지만."""
    try:
        d0 = datetime.date.fromisoformat(a)
        d1 = datetime.date.fromisoformat(b)
    except Exception:
        return []
    if d1 < d0:
        d0, d1 = d1, d0
    out = set()
    d = d0
    n = 0
    while d <= d1 and n < cap:
        out.add(d.weekday())
        d += datetime.timedelta(days=1)
        n += 1
    return sorted(out)


def is_vacation(iso):
    """방학 기간(12월 중순~2월말, 7~8월) 여부."""
    try:
        d = datetime.date.fromisoformat(iso)
    except Exception:
        return False
    if d.month in (7, 8):
        return True
    if d.month == 12 and d.day >= 15:
        return True
    if d.month in (1, 2):
        return True
    return False


# ---------------------------------------------------------------- 난이도 판정
HARD_WORDS = ["환경정화", "플로깅", "쓰레기", "줍기", "텃밭", "농촌", "농사", "벽화", "목공", "철거",
              "운반", "이사", "무거운", "야외", "등산", "산행", "보수", "수리", "단체활동", "봉사단",
              "학습지도", "멘토링", "교과", "코딩", "프로그래밍", "번역", "통역", "진로", "상담",
              "의료", "간호", "치료", "재활", "장애", "악기", "공연", "미술", "사진", "영상", "편집",
              "디자인", "강연", "강사", "교육봉사", "캠프"]
EASY_WORDS = ["도서관", "서가", "접수", "안내", "말벗", "만들기", "캠페인", "모니터링",
              "비대면", "온라인", "서류", "사무", "분류", "포장", "책읽어", "그림책"]
CAT_LV = {"헌혈봉사": 2, "노력봉사": 2, "환경봉사": 3, "재능봉사": 3, "문화봉사": 1,
          "교육봉사": 3, "멘토링": 3, "행정보조": 1}


def difficulty(title, body, cat):
    text = (title or "") + " " + (body or "")
    lv = CAT_LV.get(cat, 2)
    reason = ""
    for w in HARD_WORDS:
        if w in text:
            lv = 3
            reason = w
            break
    if lv != 3:
        for w in EASY_WORDS:
            if w in text:
                lv = 1
                reason = w
                break
    return lv, reason


# ---------------------------------------------------------------- 모집 대상
# y=중고등학생, u=대학생, a=일반(성인). 한 공고가 여러 대상에 걸릴 수 있어 문자열 코드로 둔다.
TG_ORDER = ("y", "u", "a")
TG_LABEL = {"y": "중고등학생", "u": "대학생", "a": "일반"}


def _tg_join(out):
    return "".join(k for k in TG_ORDER if k in out)


def tg_from_grades(grades):
    """두볼 '모집교급' 필드 -> 대상 코드.

    예) '고등학교(남),고등학교(여)' -> y / '대학교(남),대학교(여),일반(남),일반(여)' -> u a
    '학교밖(남),학교밖(여)'는 학교 밖 청소년이라 청소년(y)으로 본다.
    일반(성인) 대상 공고는 대학생도 신청할 수 있으므로 u를 함께 넣는다.
    """
    g = (grades or "").replace(" ", "")
    out = set()
    if any(k in g for k in ("중학교", "고등학교", "중고등", "학교밖")):
        out.add("y")
    if "대학교" in g or "대학생" in g:
        out.add("u")
    if "일반" in g or "성인" in g:
        out.update(("u", "a"))
    if "누구나" in g:
        out.update(TG_ORDER)
    return _tg_join(out)


def tg_from_target(target):
    """1365 포털 '대상' 필드 -> 대상 코드.

    '청소년' -> y / '성인·청소년' -> y u a / '성인' -> u a / '대학생' -> u
    """
    t = (target or "").replace(" ", "")
    out = set()
    if any(k in t for k in ("청소년", "중고등", "중·고", "학생", "어린이")):
        out.add("y")
    if "대학" in t:
        out.add("u")
    if any(k in t for k in ("성인", "일반", "누구나", "가족", "직장", "주부", "동아리")):
        out.update(("u", "a"))
    if "누구나" in t:
        out.update(TG_ORDER)
    return _tg_join(out)


def tg_title_hint(title):
    """대상 필드가 없는 공고에서 제목 단서만으로 보태는 값."""
    out = set()
    if "대학생" in (title or ""):
        out.add("u")
    if any(k in (title or "") for k in ("성인", "일반인", "누구나", "직장인", "주부")):
        out.update(("u", "a"))
    return out


def tg_default(title, base="y"):
    """필드가 없을 때: 출처의 성격상 기본값(base)에 제목 단서를 더한다."""
    out = set(base)
    out |= tg_title_hint(title)
    return _tg_join(out)


# ---------------------------------------------------------------- 성별 판정
FEMALE_ONLY = ["여학생 전용", "여학생만", "여학생", "여고생", "여자 청소년", "여자청소년",
               "여성만", "여성 전용", "여성전용", "여성 참여자", "여성 대상", "여자만"]
MALE_WORDS = ["남학생", "남고생", "남자 청소년", "남자청소년"]


def male_ok(title, body, grades):
    """1=남학생 가능, 0=남학생 불가(여성 전용), -1=확인 필요."""
    text = (title or "") + " " + (body or "")
    for w in FEMALE_ONLY:
        if w in text:
            return 0
    if grades:
        if "고등학교(남)" in grades:
            return 1
        if "고등학교" in grades and "고등학교(남)" not in grades:
            return 0
    for w in MALE_WORDS:
        if w in text:
            return 1
    return -1


# ---------------------------------------------------------------- 두볼
def _dovol_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    html = get(DOVOL_FORM, session=s, timeout=20)
    m = re.search(r'name="nas\.cmm\.token\.html\.TOKEN" value="([^"]+)"', html)
    return s, (m.group(1) if m else "")


def _dovol_query(args, token=""):
    """(시도, 시군구, 터전검색어, 지역라벨) -> 프로그램 목록"""
    ctprvn, signgu, grp, region = args
    params = {
        "curMenuSn": "434", "nas.cmm.token.html.TOKEN": token,
        "page": "1", "rows": "100", "sort": "actDe", "order": "asc",
        "dovolState": "1", "sActCtprvnCode": ctprvn, "sActSignguCode": signgu,
        "sAcdmcrCode": "", "sActDateSeCode": "", "sActStartDate": "", "sActEndDate": "",
        "sDetailcnCode": "", "sActTypeCode": "", "sFcltyGrpAt": "Y",
        "sProgrmNm": "", "sGrpNm": grp,
    }
    for attempt in range(2):
        try:
            html = get(DOVOL_LIST, params=params, timeout=20)
            items = _parse_dovol(html, region)
            if items:
                return items
        except Exception:
            pass
    return []


def _parse_dovol(html, region):
    out = []
    start = html.find('class="actlist-ul"')
    if start < 0:
        return out
    body = html[start:]
    for block in re.split(r"<li>\s*<div class=\"act-area-box\">", body)[1:]:
        block = block.split("</li>")[0]
        m_id = re.search(r"fnDtl\('(\d+)'\)", block)
        if not m_id:
            continue
        pid = m_id.group(1)
        title = ""
        for m in re.finditer(r"fnDtl\('" + pid + r"'\);return false;\">(.*?)</a>", block, re.S):
            t = clean(m.group(1))
            if t:
                title = t
                break
        if not title:
            continue
        m_area = re.search(r'<div class="act-area-name[^"]*">(.*?)</div>', block, re.S)
        area = clean(m_area.group(1)) if m_area else ""
        cat = ""
        if " " in area:
            parts = area.split(" ", 1)
            area, cat = parts[0], parts[1]
        if area == "전국":
            reg = "전국"
        else:
            reg = region
        m_h = re.search(r'act-area-time[^>]*>(\d+)\s*시간', block)
        hours = int(m_h.group(1)) if m_h else None
        m_org = re.search(r"\[터전\]</strong>\s*([^<]+)", block)
        org = clean(m_org.group(1)) if m_org else ""
        m_g = re.search(r"모집교급</strong>\s*:\s*([^<]+)", block)
        grades = clean(m_g.group(1)) if m_g else ""
        m_dt = re.search(r"활동일시</strong>\s*:\s*([^<]+)", block)
        dtext = clean(m_dt.group(1)) if m_dt else ""
        date = None
        st = en = None
        md = re.search(r"(\d{4}-\d{2}-\d{2})", dtext)
        if md:
            date = md.group(1)
        mt = re.search(r"(\d{2}:\d{2})\s*~\s*(\d{2}:\d{2})", dtext)
        if mt:
            st, en = mt.group(1), mt.group(2)
        m_pl = re.search(r"활동장소</strong>\s*:\s*([^<]+)", block)
        place = clean(m_pl.group(1)) if m_pl else ""
        m_cap = re.search(r"모집\s*:\s*(\d+)", block)
        m_rem = re.search(r"잔여\s*:\s*(\d+)", block)
        cap = int(m_cap.group(1)) if m_cap else None
        remain = int(m_rem.group(1)) if m_rem else None

        lv, lr = difficulty(title, place, cat)
        m_ok = male_ok(title, place + " " + org, grades)
        out.append({
            "id": "d:" + pid, "s": "두볼", "r": reg, "t": title, "o": org, "p": place[:70],
            "d": date, "st": st, "en": en, "h": hours, "m": m_ok,
            "c": cap, "a": (cap - remain) if (cap is not None and remain is not None) else None,
            "cat": cat, "lv": lv, "lr": lr, "tg": tg_from_grades(grades) or tg_default(title),
            "rt": None, "d2": None,
        })
    return out


# ---------------------------------------------------------------- 성남시자원봉사센터(1365 연계)
SN_ITEM = re.compile(
    r'<dt><a href="(https://1365\.go\.kr[^"]+)"[^>]*><strong>(.*?)</strong>'
    r'<span class="progress">(.*?)</span></a></dt>\s*<dd>\s*<ul>(.*?)</ul>', re.S)


def _sn_page(n, adult="", yng="Y"):
    params = {
        "menugrp": "020400", "master": "html", "act": "page", "numOfRows": "6",
        "page": str(n), "keyword": "", "yngbgsPosblAt": yng, "adultPosblAt": adult,
        "noticeBgnde": "", "noticeEndde": "",
    }
    try:
        return get(SN_BASE, params=params, timeout=15)
    except Exception:
        return ""


def _sn_ids(html):
    return {m.group(1) for m in re.finditer(r"progrmRegistNo=(\d+)", html or "")}


def _parse_sn(html, region_hint="성남"):
    out = []
    for m in SN_ITEM.finditer(html):
        url, title, status, rest = m.group(1), clean(m.group(2)), clean(m.group(3)), m.group(4)
        if status != "모집중":
            continue
        cap = re.search(r"모집인원</b>\s*:\s*([^<]+)", rest)
        applied = re.search(r"신청인원</span>\s*:\s*<strong>(\d+)", rest)
        recruit = re.search(r"모집기간</strong>\s*:\s*([\d-]+ ~ [\d-]+)", rest)
        period = re.search(r"봉사기간</strong>\s*:\s*([\d-]+ ~ [\d-]+)", rest)
        org = re.search(r"모집기관</strong>\s*:\s*([^<]+)", rest)
        addr = re.search(r"기관주소</strong>\s*:\s*([^<]+)", rest)
        rf, rt = parse_range(recruit.group(1)) if recruit else (None, None)
        d0, d1 = parse_range(period.group(1)) if period else (None, None)
        org_n = clean(org.group(1)) if org else ""
        addr_n = clean(addr.group(1)) if addr else ""
        region = region_hint
        if "용인" in addr_n:
            region = "용인"
        elif "서울" in addr_n:
            region = "서울"
        elif "성남" not in addr_n and "성남" not in org_n:
            region = region_hint
        pid = re.search(r"progrmRegistNo=(\d+)", url)
        lv, lr = difficulty(title, org_n + " " + addr_n, "")
        out.append({
            "id": "s:" + (pid.group(1) if pid else str(abs(hash(url)) % 10 ** 9)),
            "s": "1365", "r": region, "t": title, "o": org_n, "p": addr_n[:50],
            "d": d0, "d2": d1, "st": None, "en": None, "h": None, "g": None,
            "m": male_ok(title, org_n, None),
            "c": cap.group(1).strip() if cap else None,
            "a": int(applied.group(1)) if applied else None,
            "cat": "", "lv": lv, "lr": lr, "rt": rt, "rf": rf,
            "dw": dows_between(d0, d1) if d0 else [],
            "tg": tg_default(title),
        })
    return out


def scrape_seongnam(deadline):
    """성남센터 목록 + 성인·청소년 동시 모집 공고 번호.

    센터 목록에는 공고별 대상 필드가 없다. 대신 센터의 '봉사자유형' 체크박스를
    성인·청소년 둘 다 켜면 서버가 두 대상 모두 가능한 공고만 내려 준다(단일 체크는
    무시되고 전체가 온다). 그 목록에 있는 번호는 대상 전체, 나머지는 청소년 기본으로 본다.
    이 번호 집합은 2시간 캐시해 둔다(새 공고는 캐시에 없어 청소년 기본으로 들어가고,
    다음 갱신 때 제대로 붙는다).
    """
    first = _sn_page(1)
    if not first:
        raise RuntimeError("sn_page1")
    total_m = re.search(r"총 <span>(\d+)</span>", first)
    total = int(total_m.group(1)) if total_m else 0
    pages = max(1, min(60, (total + 5) // 6))
    items = _parse_sn(first)
    need = [n for n in range(2, pages + 1)]

    both_ids = None
    hit = cache_get("snboth:v1", 2 * 3600)
    if isinstance(hit, list):
        both_ids = set(hit)

    with ThreadPoolExecutor(max_workers=28) as ex:
        futs = {ex.submit(_sn_page, n): n for n in need}
        fb = {}
        if both_ids is None:
            both_first = _sn_page(1, adult="Y", yng="Y")
            both_ids = _sn_ids(both_first)
            both_pages = []
            if both_first:
                tb = re.search(r"총 <span>(\d+)</span>", both_first)
                n_both = int(tb.group(1)) if tb else 0
                both_pages = list(range(2, max(1, min(15, (n_both + 5) // 6)) + 1))
            fb = {ex.submit(_sn_page, n, "Y", "Y"): n for n in both_pages}
        done, _ = wait(list(futs.keys()) + list(fb.keys()), timeout=max(1.0, deadline - time.time()))
        for f in done:
            try:
                html = f.result()
            except Exception:
                continue
            if f in fb:
                both_ids |= _sn_ids(html)
            else:
                items.extend(_parse_sn(html))
    if fb and both_ids:
        cache_set("snboth:v1", sorted(both_ids))
    # 중복 제거 + 대상 코드 확정
    seen, uniq = set(), []
    for it in items:
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        it["tg"] = "yua" if it["id"][2:] in both_ids else tg_default(it["t"])
        uniq.append(it)
    return uniq, total


def scrape_dovol(deadline):
    tasks = [
        ("020001", "", "", "서울"),
        ("020008", "028019", "", "성남"),
        ("020008", "028041", "", "용인"),
    ]
    out = []
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = [ex.submit(_dovol_query, t, "") for t in tasks]
        done, _ = wait(futs, timeout=max(1.0, deadline - time.time()))
        for f in done:
            try:
                out.extend(f.result())
            except Exception:
                pass
    seen, uniq = set(), []
    for it in out:
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        uniq.append(it)
    return uniq


def probe_1365():
    """1365.go.kr 본사에 이 백엔드가 TCP로 직접 연결할 수 있는지 1.5초만 재 본다(6시간 캐시)."""
    key = "p1365:v1"
    hit = cache_get(key, 6 * 3600)
    if isinstance(hit, dict) and "direct" in hit:
        return hit
    import socket
    try:
        s = socket.create_connection(("www.1365.go.kr", 443), timeout=1.5)
        s.close()
        out = {"ok": True, "direct": True, "why": "",
               "note": "1365.go.kr에 백엔드에서 직접 연결됩니다."}
    except Exception as e:
        why = type(e).__name__
        out = {"ok": False, "direct": False, "why": why,
               "note": "1365.go.kr 본사가 이 백엔드 네트워크에서 막혀 있습니다(%s)." % why}
    cache_set(key, out)
    return out


def portal_1365_meta(data):
    """헤더에 표시할 1365 포털 상태: 스냅샷 수집 시각과 백엔드 직접 연결 가능 여부를 정직하게 담는다."""
    p1365 = data.get("p1365") or {}
    probe = probe_1365()
    direct = bool(probe.get("direct", probe.get("ok")))
    snap_n = int(p1365.get("count") or 0)
    snap_when = (p1365.get("fetched_at") or "").replace("T", " ")[:16] or "시각 미상"
    why = probe.get("why") or "연결 차단"
    if snap_n and direct:
        if p1365.get("live"):
            note = "1365.go.kr 모집중·청소년 공고를 이 백엔드에서 직접 받아와 합쳤습니다 · 동기화 %s." % snap_when
        else:
            note = ("1365.go.kr 모집중·청소년 공고는 브라우저로 직접 받아 둔 스냅샷(%s 동기화) 기준입니다. "
                    "이 백엔드에서는 1365.go.kr 직접 연결이 열려 있지만 이번 조회는 비어 스냅샷을 썼습니다." % snap_when)
    elif snap_n:
        note = ("1365.go.kr 모집중·청소년 공고는 브라우저로 직접 받아 둔 스냅샷(%s 동기화) 기준입니다. "
                "1365.go.kr 본사는 이 백엔드에서 직접 연결할 수 없어(%s) 열 때마다 새로 받아오지는 못합니다."
                % (snap_when, why))
    else:
        note = probe.get("note") or ""
    return {
        "ok": bool(snap_n) or direct,
        "direct": direct,
        "why": ("" if direct else why),
        "direct_note": probe.get("note") or "",
        "snapshot_fetched_at": p1365.get("fetched_at"),
        "counts": p1365.get("counts") or {},
        "note": note,
    }


# ---------------------------------------------------------------- 1365 스냅샷(브라우저 동기화)
def load_1365_snapshot():
    """브라우저에서 직접 받아 저장한 1365 포털 목록. 없으면 빈 dict.

    Vercel 에서는 api/ 폴더가 그대로 배포 번들에 실려 오므로 이 파일(__file__) 옆에서 읽고,
    JSON 을 못 읽으면 같은 내용의 data_1365.SNAPSHOT(파이썬 모듈)을 쓴다.
    """
    for path in (os.path.join(HERE, SNAP1365_FILE),
                 os.path.join(HERE, "..", SNAP1365_FILE),
                 os.path.join(DATA_DIR, SNAP1365_FILE)):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            continue
    for mod in ("data_1365", "api.data_1365"):
        try:
            return __import__(mod, fromlist=["SNAPSHOT"]).SNAPSHOT
        except Exception:
            continue
    return {}


def norm_title(s):
    return re.sub(r"[^0-9a-z가-힣]", "", (s or "").lower())


def snapshot_1365_items(snap):
    """스냅샷 항목 -> 이 앱의 프로그램 dict."""
    out = []
    for it in (snap.get("items") or []):
        pid = str(it.get("id") or "").strip()
        title = it.get("t") or ""
        if not pid or not title:
            continue
        d0, d1 = it.get("d"), it.get("d2") or it.get("d")
        org = it.get("o") or ""
        cat = it.get("cat") or ""
        target = it.get("target") or ""
        lv, lr = difficulty(title, org + " " + cat, "")
        m = it.get("m")
        try:
            m = int(m)
        except Exception:
            m = male_ok(title, target)
        dw = it.get("dw")
        if not isinstance(dw, list):
            dw = dows_between(d0, d1) if d0 else []
        out.append({
            "id": "p:" + pid, "s": "1365",
            "r": it.get("r") or "", "g": it.get("g") or "",
            "t": title, "o": org, "p": "",
            "d": d0, "d2": d1,
            "st": it.get("st"), "en": it.get("en"), "h": it.get("h"),
            "m": m, "target": target,
            "tg": tg_from_target(target) or tg_default(title),
            "cat": cat, "mode": it.get("mode") or "",
            "lv": lv, "lr": lr,
            "rt": it.get("rt"), "rf": it.get("rf"),
            "dw": dw, "c": None, "a": None,
        })
    return out


def dedupe_1365(base, extra):
    """제목·활동기간(·활동시간)이 겹치는 공고(성남센터 등)는 1365 쪽을 빼고 한 번만 보여 준다.

    기존 목록에 활동시간이 없으면 제목·기간만으로 비교하고, 겹치는 항목에는
    1365 스냅샷에서 확인한 정보(성별 가능 여부·활동시간·인정시간·분야)를 채워 넣는다."""
    def k0(p):
        return (norm_title(p.get("t")), p.get("d"), p.get("d2") or p.get("d"))

    def kt(p):
        return (p.get("st") or "", p.get("en") or "")

    index = {}
    for p in base:
        index.setdefault(k0(p) + kt(p), p)
        if not kt(p)[0]:
            index.setdefault(k0(p), p)

    out = []
    for p in extra:
        hit = index.get(k0(p) + kt(p)) or index.get(k0(p))
        if hit is not None:
            for f in ("st", "en", "h", "cat", "mode", "g"):
                if not hit.get(f) and p.get(f):
                    hit[f] = p[f]
            # 1365 포털에서 확인한 대상 정보가 더 정확하므로 옮겨 담는다.
            if p.get("target") and not hit.get("target"):
                hit["target"] = p["target"]
                hit["tg"] = tg_from_target(p["target"]) or hit.get("tg") or "y"
            if hit.get("m") in (None, -1) and p.get("m") == 1:
                hit["m"] = 1
            continue
        index.setdefault(k0(p) + kt(p), p)
        out.append(p)
    return out


# ---------------------------------------------------------------- 1365 실시간 수집
# Vercel(icn1)에서는 1365.go.kr에 직접 닿기 때문에, 진입 시 api/refresh가 1365 목록도
# 바로 받아온다. 미니앱 백엔드처럼 1365.go.kr TCP 443이 막힌 환경(probe_1365.direct=false)
# 에서는 이 경로를 타지 않고 1365_snapshot.json을 그대로 쓴다.
LIVE1365_PAGE = "https://www.1365.go.kr/vols/1572247904127/partcptn/timeCptn.do"
LIVE1365_AREA = "https://www.1365.go.kr/vols/P9210/mber/volsMberJson.do"
LIVE1365_BUDGET = 12.0   # 1365 실시간 수집 예산(초). dovol·성남 스크래핑과 병행한다.
LIVE1365_FALLBACK_AREA2 = {"용인시": "4050000", "성남시": "3780000"}
LIVE1365_REGIONS = (("용인", "6410000", "용인시", 5),
                    ("성남", "6410000", "성남시", 3),
                    ("서울", "6110000", "", 3))


def _decode_1365(resp):
    raw = resp.content
    txt = raw.decode("utf-8", "ignore")
    if "봉사기간" not in txt and "tit_board_list" not in txt:
        txt = raw.decode("euc-kr", "ignore")
    return txt


def _d1365_dates(text):
    m = re.findall(r"(\d{4})\.(\d{2})\.(\d{2})", text or "")
    if not m:
        return None, None
    a = "-".join(m[0])
    b = "-".join(m[1]) if len(m) > 1 else a
    return a, b


def _d1365_hm(text):
    m = re.search(r"(\d{1,2})\s*:\s*(\d{2})\s*~\s*(\d{1,2})\s*:\s*(\d{2})", text or "")
    if not m:
        return None, None
    return "%02d:%s" % (int(m.group(1)), m.group(2)), "%02d:%s" % (int(m.group(3)), m.group(4))


def _d1365_hours(text):
    m = re.search(r"(\d+)\s*시간", text or "")
    return int(m.group(1)) if m else None


def _d1365_region(region_text, fallback=""):
    rt = (region_text or "").replace(" ", "")
    if rt.startswith("서울"):
        return "서울"
    if "용인" in rt:
        return "용인"
    if "성남" in rt:
        return "성남"
    if rt:
        parts = rt.split()
        return parts[0]
    return fallback


def _d1365_male(title, target):
    for w in FEMALE_ONLY:
        if w in (title or ""):
            return 0
    if target and "청소년" in target:
        return 1
    return -1


def parse_1365_page(html, region_label=""):
    """timeCptn.do 목록 HTML 에서 공고를 뽑아 1365_snapshot.json items 와 같은 모양의 dict 로 돌려준다."""
    out = []
    marks = list(re.finditer(r'progrmRegistNo_(\d+)', html or ""))
    seen = set()
    for i, m in enumerate(marks):
        pid = m.group(1)
        if pid in seen:
            continue
        seen.add(pid)
        end = marks[i + 1].start() if i + 1 < len(marks) else len(html)
        blk = html[m.start():min(end, m.start() + 16000)]
        # 주석(<!-- 봉사 분야 -->, <!-- <span class="divider"></span> -->)을 먼저 걷어낸다
        blk = re.sub(r"<!--.*?-->", " ", blk, flags=re.S)
        m_t = re.search(r'<div class="tit_board_list">\s*(.*?)\s*</div>', blk, re.S)
        title = clean(m_t.group(1)) if m_t else ""
        if not title:
            continue
        m_tag = re.search(r'<div class="ing[^"]*"[^>]*>\s*<ul>(.*?)</ul>', blk, re.S)
        tags = [clean(x) for x in re.findall(r"<li[^>]*>(.*?)</li>", m_tag.group(1), re.S)] if m_tag else []
        mode, cat = "", ""
        for t in tags:
            if not mode and ("온라인" in t or "오프라인" in t):
                mode = t
            elif t and t not in ("시간인증", "활동인증") and not cat:
                cat = t
        i_loc = blk.find("vols-location")
        seg = ""
        if i_loc >= 0:
            j_end = blk.find("close_dDay", i_loc)
            seg = blk[i_loc:j_end if j_end > i_loc else i_loc + 2000]
        spans = [clean(x) for x in re.findall(r"<span[^>]*>(.*?)</span>", seg, re.S)]
        region_text = spans[0] if spans else ""
        org = spans[1] if len(spans) > 1 else ""
        kv = {}
        for lab, val in re.findall(r"<p[^>]*>\s*([^<]+?)\s*</p>\s*<span[^>]*>(.*?)</span>", blk, re.S):
            lab = clean(lab)
            if lab and lab not in kv:
                kv[lab] = clean(val)
        d0, d1 = _d1365_dates(kv.get("봉사기간"))
        if d0 and not d1:
            d1 = d0
        st, en = _d1365_hm(kv.get("봉사시간"))
        rf, rt = _d1365_dates(kv.get("모집기간"))
        target = kv.get("신청대상", "")
        r = _d1365_region(region_text, region_label)
        out.append({
            "id": pid, "r": r, "g": (region_text.split()[-1] if region_text else ""),
            "t": title, "o": org, "cat": cat, "mode": mode,
            "d": d0, "d2": d1, "st": st, "en": en,
            "h": _d1365_hours(kv.get("인정시간")), "rf": rf, "rt": rt,
            "target": target, "m": _d1365_male(title, target),
            "dw": dows_between(d0, d1) if d0 else [],
            "url": LIVE1365_PAGE + "?type=show&progrmRegistNo=" + pid,
        })
    return out


def scrape_1365_live(deadline):
    """1365.go.kr 모집중·청소년 공고를 백엔드에서 직접 받아온다.
    한 지역이라도 비면 부분 결과로 스냅샷을 대신하지 않도록 None을 돌려준다(스냅샷 폴백).
    """
    try:
        s = requests.Session()
        s.headers.update(HEADERS)
        r = s.get(LIVE1365_PAGE, timeout=(3, 6))
        r.raise_for_status()
        if time.time() > deadline:
            return None
    except Exception:
        return None
    codes = {}
    try:
        ra = s.post(LIVE1365_AREA, data={"type": "hopeAreaListUnity", "upper": "6410000", "engnSe": "4"},
                    timeout=(2, 4))
        for it in (ra.json().get("list") or []):
            nm = it.get("codeNm") or ""
            if nm:
                codes[nm] = it.get("code")
    except Exception:
        pass
    today = today_kst()
    end = today + datetime.timedelta(days=90)
    cookies = s.cookies.get_dict()
    tasks = []
    for label, area1, area2_name, pages in LIVE1365_REGIONS:
        area2 = codes.get(area2_name, "") if area2_name else ""
        if area2_name and not area2:
            area2 = LIVE1365_FALLBACK_AREA2.get(area2_name, "")
        for pg in range(1, pages + 1):
            tasks.append((label, area1, area2, pg))

    def fetch(task):
        label, area1, area2, pg = task
        data = {
            "searchFlag": "search", "requstSe": "Y", "reqConfirm": "N", "firstSearch": "",
            "hopea1": "", "hopea2": "", "flag": "A01", "listType": "", "searchRcognSrvcTime": "",
            "titleNm": "", "searchHopeArea1": area1, "searchHopeArea2": area2, "searchHopeSrvc1": "",
            "searchSrvcTarget": "", "searchSrvcStts": "0", "yngbgsPosblAt": "Y",
            "searchProgrmBgnde": today.isoformat(), "searchProgrmEndde": end.isoformat(),
            "searchQualOblig": "", "searchQualMdOblig": "", "searchQualJmCd": "", "searchWeek": "0",
            "searchRequstSe": "on", "searchActOnline": "", "searchKeyword": "", "searchNanmmbyNm": "",
            "cPage": str(pg),
        }
        rr = requests.post(LIVE1365_PAGE, data=data, headers=HEADERS, cookies=cookies, timeout=(3, 6))
        rr.raise_for_status()
        return label, pg, parse_1365_page(_decode_1365(rr), label)

    items, ok_labels = [], set()
    ex = ThreadPoolExecutor(max_workers=6)
    try:
        futs = [ex.submit(fetch, t) for t in tasks]
        done, _ = wait(futs, timeout=max(0.3, deadline - time.time()))
        for f in done:
            try:
                label, pg, its = f.result()
            except Exception:
                continue
            if its:
                ok_labels.add(label)
                items.extend(its)
    finally:
        ex.shutdown(wait=False)
    if not all(lbl in ok_labels for lbl, _, _, _ in LIVE1365_REGIONS):
        return None
    uniq, seen = [], set()
    for it in items:
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        uniq.append(it)
    counts = {"용인": 0, "성남": 0, "서울": 0}
    for it in uniq:
        counts[it["r"]] = counts.get(it["r"], 0) + 1
    return {
        "fetched_at": datetime.datetime.now(KST).isoformat(timespec="seconds"),
        "source": "1365 자원봉사포털 시간인증봉사 목록 (백엔드 직접 조회)",
        "counts": counts,
        "count": len(uniq),
        "items": uniq,
    }


# ---------------------------------------------------------------- 목록 조립
def build_list(force=False):
    key = "list:v3"
    if not force:
        cached = cache_get(key, LIST_TTL)
        if cached:
            return cached

    t_build = time.time()
    deadline = t_build + SCRAPE_BUDGET
    live_direct = bool(probe_1365().get("direct"))
    live_deadline = t_build + LIVE1365_BUDGET
    dovol, sn, total_sn, errors = [], [], 0, []

    ex = ThreadPoolExecutor(max_workers=3)
    try:
        f_sn = ex.submit(scrape_seongnam, deadline)
        f_dv = ex.submit(scrape_dovol, deadline)
        f_1365 = ex.submit(scrape_1365_live, live_deadline) if live_direct else None
        done, _ = wait([f_sn, f_dv], timeout=max(1.0, deadline - time.time()))
        if f_dv in done:
            try:
                dovol = f_dv.result()
            except Exception as e:
                errors.append("dovol:%s" % type(e).__name__)
        else:
            errors.append("dovol:timeout")
        if f_sn in done:
            try:
                sn, total_sn = f_sn.result()
            except Exception as e:
                errors.append("seongnam:%s" % type(e).__name__)
        else:
            errors.append("seongnam:timeout")
        live1365 = None
        if f_1365 is not None:
            done1365, _ = wait([f_1365], timeout=max(0.3, live_deadline - time.time()))
            if f_1365 in done1365:
                try:
                    live1365 = f_1365.result()
                except Exception:
                    live1365 = None
    finally:
        ex.shutdown(wait=False)

    snap1365 = load_1365_snapshot()
    is_live_1365 = bool(live1365 and live1365.get("items"))
    used1365 = live1365 if is_live_1365 else snap1365
    raw1365 = snapshot_1365_items(used1365)
    merged1365 = dedupe_1365(dovol + sn, raw1365)
    programs = dovol + sn + merged1365
    today = today_kst()
    keep = []
    for p in programs:
        last = p.get("d2") or p.get("d")
        if last:
            try:
                if datetime.date.fromisoformat(last) < today - datetime.timedelta(days=1):
                    continue
            except Exception:
                pass
        keep.append(p)
    programs = keep
    prev, prev_ts = cache_peek(key)
    if not programs and prev:
        prev["stale"] = True
        return prev
    # 출처 하나가 실패해 직전보다 목록이 줄면, 최근 6시간 안의 직전 목록을 그대로 보여 준다.
    if prev and errors and len(prev.get("programs") or []) > len(programs):
        if prev_ts and (time.time() - prev_ts) < 6 * 3600:
            prev["stale"] = True
            return prev

    for p in programs:
        try:
            p["w"] = bool(p.get("d") and datetime.date.fromisoformat(p["d"]).weekday() >= 5)
        except Exception:
            p["w"] = False
        p["v"] = is_vacation(p.get("d")) if p.get("d") else False
        if p.get("d2") and p.get("dw"):
            p["w"] = p["w"] or any(d >= 5 for d in p["dw"])
            p["v"] = p["v"] or is_vacation(p["d2"])
        # 모집 대상 코드는 최종 한 번만 맞춘다(원문 target이 있으면 그쪽이 우선).
        if p.get("target"):
            p["tg"] = tg_from_target(p["target"]) or p.get("tg") or "y"
        elif not p.get("tg"):
            p["tg"] = tg_default(p.get("t"))

    programs.sort(key=lambda p: (p.get("rt") or "9999-99-99", p.get("d") or "9999-99-99"))
    payload = {
        "fetched_at": datetime.datetime.now(KST).isoformat(timespec="seconds"),
        "counts": {
            "성남": sum(1 for p in programs if p["r"] == "성남"),
            "용인": sum(1 for p in programs if p["r"] == "용인"),
            "서울": sum(1 for p in programs if p["r"] == "서울"),
            "전국": sum(1 for p in programs if p["r"] == "전국"),
            "total": len(programs),
        },
        "sources": [
            {"name": "두볼(청소년자원봉사)", "ok": bool(dovol), "n": len(dovol),
             "note": "youth.go.kr 봉사활동 모집 목록"},
            {"name": "1365·성남센터", "ok": bool(sn), "n": len(sn),
             "note": "volunteer.seongnam.go.kr 모집중 공고"},
            {"name": ("1365 포털(실시간)" if is_live_1365 else "1365 포털(브라우저 동기화)"),
             "ok": bool(merged1365), "n": len(merged1365),
             "note": ("1365.go.kr 모집중·청소년 공고 · 백엔드 직접 조회" if is_live_1365
                      else "1365.go.kr 모집중·청소년 공고 · 용인 5p·성남 3p·서울 3p")},
        ],
        "p1365": {
            "count": len(merged1365),
            "collected": len(raw1365),
            "fetched_at": used1365.get("fetched_at"),
            "counts": used1365.get("counts") or {},
            "live": is_live_1365,
        },
        "targets": {k: sum(1 for p in programs if k in (p.get("tg") or "")) for k in TG_ORDER},
        "sn_total": total_sn,
        "errors": errors,
        "stale": False,
        "programs": programs,
    }
    if programs:
        cache_set(key, payload)
    return payload


# ---------------------------------------------------------------- 상세
def _table_rows(html):
    out = {}
    for r in re.findall(r"<tr>(.*?)</tr>", html, re.S):
        cells = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)
        if len(cells) < 2:
            continue
        lab = clean(cells[0])
        vals = [clean(c) for c in cells[1:]]
        if lab and lab not in out and len(lab) <= 24:
            out[lab] = vals
    return out


def _detail_dovol(pid):
    key = "dtl:v2:" + pid
    hit = cache_get(key, DETAIL_TTL)
    if hit:
        return hit
    try:
        html = get(DOVOL_DTL, params={"curMenuSn": "434", "kProgrmSn": pid}, timeout=15)
    except Exception:
        return {}
    rows = _table_rows(html)

    def v(label, i=0, cap=600):
        vals = rows.get(label) or []
        if len(vals) <= i:
            return ""
        return vals[i].replace("&nbsp;", " ")[:cap]

    out = {
        "name": v("봉사활동명", 0, 160),
        "realm": v("활동영역", 0, 120),
        "mode": v("봉사활동 방식", 0, 20),
        "place": v("활동장소", 0, 160),
        "prep": v("준비물", 0, 400),
        "material": v("봉사활동 안내자료", 0, 300),
        "summary": v("활동 주요내용", 0, 400),
        "desc": v("활동 상세내용", 0, 800),
        "note": v("참고사항", 0, 800),
        "addr": v("운영터전주소", 0, 200),
        "tel": v("운영터전연락처", 0, 40),
        "fee": v("참가비 여부", 0, 40),
        "org": v("운영터전명", 0, 120),
        "rt": None, "rf": None, "cancel": None, "hours": None, "act_time": None,
    }
    rng = rows.get("활동신청기간") or []
    if rng:
        a, b = parse_range(rng[0])
        out["rf"], out["rt"] = a, b
        if len(rng) >= 3 and "취소" in rng[1]:
            c0, c1 = parse_range(rng[2])
            if c0:
                out["cancel"] = "%s ~ %s" % (c0, c1)
    tv = rows.get("활동시간") or []
    if tv:
        out["act_time"] = tv[0]
        if len(tv) >= 3:
            out["hours"] = tv[2]
    if out.get("rt") or out.get("prep"):
        cache_set(key, out)
    return out


def _detail_sn(prog):
    """1365 공고는 목록 정보로 안내하고, 원문은 1365 링크로 보낸다."""
    return {
        "rt": prog.get("rt"),
        "cancel": None,
        "prep": "활동처가 안내하는 준비물 확인 (1365 공고 상세 참고)",
        "summary": "",
        "desc": "",
        "note": "1365 자원봉사포털 공고입니다. 신청·승인은 1365에서 이뤄지고, 승인 후 활동처로 연락이 갑니다.",
        "addr": prog.get("p") or "",
        "tel": "",
        "fee": "",
        "material": "",
    }


# ---------------------------------------------------------------- 라우트
SLIM_KEYS = ("lr", "target", "mode", "g")
SLIM_KEYS2 = SLIM_KEYS + ("p", "c", "a", "cat")


def _compact(p):
    out = {}
    for k, v in p.items():
        if v is None or v == "" or v == []:
            continue
        out[k] = v
    return out


@app.get("/api/load")
def load():
    data = build_list()
    programs = data.get("programs", [])
    meta = {
        "fetched_at": data.get("fetched_at"),
        "counts": data.get("counts", {}),
        "sources": data.get("sources", []),
        "p1365": data.get("p1365") or {},
        "portal1365": portal_1365_meta(data),
        "stale": data.get("stale", False),
        "errors": data.get("errors", []),
        "male_ok": sum(1 for p in programs if p.get("m") == 1),
        "weekend": sum(1 for p in programs if p.get("w")),
        "vacation": sum(1 for p in programs if p.get("v")),
        "targets": data.get("targets") or {k: sum(1 for p in programs if k in (p.get("tg") or "")) for k in TG_ORDER},
        "target_labels": TG_LABEL,
    }
    return jsonify(meta)


@app.get("/api/programs")
def programs():
    data = build_list()
    items = data.get("programs", [])
    region = request.args.get("region") or "all"
    if region in ("성남", "용인", "서울"):
        items = [p for p in items if p["r"] == region or p["r"] == "전국"]
    male = request.args.get("male")
    if male == "1":
        items = [p for p in items if p.get("m") != 0]
    tg = request.args.get("target")
    if tg in TG_ORDER:
        items = [p for p in items if tg in (p.get("tg") or "")]
    items = [_compact(p) for p in items]
    body = {"programs": items, "fetched_at": data.get("fetched_at"),
            "counts": data.get("counts", {}), "errors": data.get("errors", []),
            "targets": data.get("targets") or {}, "stale": data.get("stale", False)}
    # 응답 한도(192KB)에 여유를 두고, 큰 날에는 군살을 빼서 내보낸다.
    txt = json.dumps(body, ensure_ascii=False)
    if len(txt.encode("utf-8")) > 160000:
        body["programs"] = [{k: v for k, v in p.items() if k not in SLIM_KEYS} for p in items]
        txt = json.dumps(body, ensure_ascii=False)
    if len(txt.encode("utf-8")) > 180000:
        body["programs"] = [{k: v for k, v in p.items() if k not in SLIM_KEYS2} for p in items]
        txt = json.dumps(body, ensure_ascii=False)
    return app.response_class(txt, mimetype="application/json; charset=utf-8")


@app.get("/api/details")
def details():
    ids = [x for x in (request.args.get("ids") or "").split(",") if x][:8]
    data = build_list()
    index = {p["id"]: p for p in data.get("programs", [])}
    out = {}

    def work(pid):
        prog = index.get(pid)
        if pid.startswith("d:"):
            return pid, _detail_dovol(pid[2:])
        if prog:
            return pid, _detail_sn(prog)
        return pid, {}

    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(work, pid) for pid in ids]
        done, _ = wait(futs, timeout=7.5)
        for f in done:
            try:
                k, v = f.result()
                out[k] = v
            except Exception:
                pass
    return jsonify(details=out)


@app.get("/api/refresh")
def refresh():
    # 캐시를 지우는 대신 강제로 다시 만들어 직전 목록을 장애 시 폴백으로 남겨 둔다.
    data = build_list(force=True)
    return jsonify(ok=True, fetched_at=data.get("fetched_at"), counts=data.get("counts", {}),
                   sources=data.get("sources", []), p1365=data.get("p1365") or {},
                   portal1365=portal_1365_meta(data), stale=bool(data.get("stale")),
                   errors=data.get("errors", []))


@app.get("/api/health")
def health():
    return jsonify(ok=True, today=str(today_kst()))


# [임시 진단] Vercel(icn1)에서 1365.go.kr 실시간 수집이 되는지·파싱이 맞는지 확인
@app.get("/api/_diag1365")
def _diag1365():
    t0 = time.time()
    live = scrape_1365_live(time.time() + 12)
    out = {"ok": bool(live), "ms": int((time.time() - t0) * 1000)}
    if live:
        out.update(fetched_at=live["fetched_at"], count=live["count"], counts=live["counts"],
                   samples=live["items"][:2])
    # 쿠키 없이 바로 POST해도 되는지(폼 GET 2.4초 생략 가능한지) 확인
    try:
        today = today_kst()
        data = {"searchFlag": "search", "requstSe": "Y", "reqConfirm": "N", "flag": "A01",
                "searchHopeArea1": "6110000", "searchHopeArea2": "", "searchSrvcStts": "0",
                "yngbgsPosblAt": "Y", "searchProgrmBgnde": today.isoformat(),
                "searchProgrmEndde": (today + datetime.timedelta(days=90)).isoformat(),
                "searchWeek": "0", "searchRequstSe": "on", "cPage": "1"}
        t1 = time.time()
        rr = requests.post(LIVE1365_PAGE, data=data, headers=HEADERS, timeout=(3, 8))
        its = parse_1365_page(_decode_1365(rr), "서울")
        out["stateless_post"] = {"status": rr.status_code, "ms": int((time.time() - t1) * 1000),
                                "len": len(rr.content), "items": len(its)}
    except Exception as e:
        out["stateless_post"] = {"error": "%s: %s" % (type(e).__name__, str(e)[:120])}
    return jsonify(out)


# ---------------------------------------------------------------- Vercel 진입점
# Vercel 은 리라이트(/api/(.*) -> /api/index.py)를 거쳐 이 함수로 요청을 보낸다.
# 런타임이 PATH_INFO 를 함수 경로로 바꿔 넘기는 경우에만 원래 경로로 되돌린다.
class _PathFix:
    def __init__(self, wsgi):
        self.wsgi = wsgi

    def __call__(self, environ, start_response):
        p = environ.get("PATH_INFO") or ""
        if p in ("/api/index", "/api/index.py", "/api"):
            raw = (environ.get("REQUEST_URI") or environ.get("RAW_URI")
                   or environ.get("HTTP_X_ORIGINAL_PATH") or "")
            path = urllib.parse.urlsplit(raw).path if raw else ""
            if path.startswith("/api/") and path not in ("/api/index", "/api/index.py"):
                environ["PATH_INFO"] = path
        return self.wsgi(environ, start_response)


app.wsgi_app = _PathFix(app.wsgi_app)

# `python api/index.py` 로 로컬에서 바로 띄울 수 있게 한다.
if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
