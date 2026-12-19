# 청소년 봉사 찾기 (웹앱)

성남·용인·서울의 **청소년 봉사활동 모집 공고**를 모아 보여 주는 웹앱입니다.
원래 피클 미니앱(`volunteer-finder-miniapp/`)이던 화면을 **Vercel(Python Serverless + 정적 HTML)** 에서
그대로 배포·실행할 수 있도록 옮긴 프로젝트입니다.

- **두볼(e청소년 청소년자원봉사)** — `youth.go.kr` 봉사활동 모집 목록을 실시간 수집
- **성남시자원봉사센터** — `volunteer.seongnam.go.kr` 모집중 공고(1365 연계) 수집
- **1365 자원봉사포털** — 용인·성남·서울 모집중·청소년 공고를 브라우저로 받아 `api/1365_snapshot.json` 에 저장해 둔 스냅샷

앱·웹을 열 때마다 캐시된 목록을 먼저 바로 보여 주고, 이어서 백그라운드로 `api/refresh`를 한 번 불러 최신 공고로 조용히 바꿉니다.
이 백엔드(Vercel `icn1`)는 1365.go.kr에 직접 닿으므로(Vercel 실측: `portal1365.direct=true`) 1365 목록도 열 때마다 실시간으로 받아옵니다(`scrape_1365_live`: 무세션 POST, 용인 5p·성남 3p·서울 3p → 약 3초). 1365 실시간 수집이 비면 브라우저 스냅샷(`1365_snapshot.json`)으로 폴백합니다.
피클 미니앱 백엔드는 1365.go.kr TCP 443이 막혀(TimeoutError) 있으므로, 미니앱 백엔드는 이 백엔드의 `/api/src1365`를 거쳐 같은 실시간 1365 목록을 가져가고, 웹도 안 되면 로컬 스냅샷으로 폴백합니다. 수집 상태는 `portal1365.note`와 화면 헤더에 그대로 표시됩니다.
같은 공고가 성남센터와 1365 양쪽에 있으면 한 번만 보여 주고, 1365 쪽에서 확인한 정보(성별 가능 여부·인정시간·분야)를 채워 넣습니다.

## 구성

```
volunteer-finder-web/
├── index.html                 # 화면 (정적, Vercel이 루트 / 로 서빙)
├── api/
│   ├── index.py               # Flask 앱 = Vercel Python 함수 진입점 (/api/*)
│   ├── data_1365.py           # 1365 스냅샷 사본(파이썬 모듈, JSON 못 읽을 때 폴백)
│   └── 1365_snapshot.json     # 1365 포털 동기화 데이터(배포 번들에 포함)
├── tests/
│   ├── test_api.py            # Flask 테스트 클라이언트로 4개 엔드포인트 검증
│   ├── test_page.py           # quickjs로 index.html 스크립트 실행 검증
│   └── dom_stub.js            # test_page.py용 최소 DOM 스텁
├── vercel.json                # icn1 리전, /api/(.*) → /api/index 라우팅
├── requirements.txt           # Flask, requests
├── .gitignore
└── README.md
```

## Vercel 배포

### 1) GitHub 저장소로 배포

```bash
git init && git add . && git commit -m "청소년 봉사 찾기 웹앱"
git remote add origin https://github.com/<계정>/volunteer-finder-web.git
git push -u origin main
```

Vercel 대시보드 → **Add New → Project → Import Git Repository** → 위 저장소 선택 → Framework Preset **Other** →
Root Directory `volunteer-finder-web`(저장소 루트가 이 폴더라면 그대로) → Deploy.
환경변수는 필요 없습니다.

> 커밋 작성자는 반드시 **`skyman93 <skyman.kim@gmail.com>`** 으로 둡니다.
> `pickle@local` 같은 로컬 기본 작성자는 Vercel 자동 배포가 차단합니다.

### 2) CLI로 바로 배포

```bash
npm i -g vercel
vercel            # 프리뷰 배포
vercel --prod     # 운영 배포
```

### 로컬 확인

```bash
pip install -r requirements.txt
python3 api/index.py            # http://127.0.0.1:5000/api/health (API만)
vercel dev                      # index.html + /api 동시에 (Vercel CLI 필요)
```

`python3 -m http.server` 로 index.html만 열면 `/api/*` 가 없어 목록이 비어 보입니다.

## 동작 메모 (Vercel 환경)

| 항목 | 처리 |
| --- | --- |
| 리전 | `vercel.json` 의 `"regions": ["icn1"]` — 한국 공공 사이트(youth.go.kr, volunteer.seongnam.go.kr)와 가까워 응답이 안정적 |
| 라우팅 | `/api/(.*)` → `/api/index` (Flask가 `/api/load` 등 원래 경로로 매칭). 배포 후 `/api/health` 가 404 면 이 destination 을 `/api` 로 바꾸면 됩니다 — Vercel 문서는 `api/index.py` 의 경로를 `/api` 로 표기합니다 |
| 캐시 DB | 프로젝트 폴더가 읽기 전용이라 **`/tmp/volunteer-cache.db`** 사용. 함수 인스턴스가 살아 있는 동안만 유지되고, 콜드 스타트 후 첫 요청은 다시 수집 |
| 스냅샷 | `api/1365_snapshot.json` → `api/data_1365.py` → `../1365_snapshot.json` 순으로 시도. `vercel.json` 의 `includeFiles` 로 번들 포함을 보장 |
| 함수 제한 | `maxDuration: 30`, `memory: 1024`. 수집 예산은 6.8초(`SCRAPE_BUDGET`)로 한 요청이 길어지지 않게 제한 |
| 응답 크기 | `/api/programs` 는 160KB/180KB 를 넘으면 필드를 덜어 내보냄(현재 약 145KB) |
| 프론트 초기 데이터 | 미니앱에서는 `window.initialData` 가 있었지만 일반 웹에서는 비어 있음 → 없으면 `api/load` 로 메타데이터(counts·sources·p1365·portal1365·fetched_at)를 먼저 받아 헤더를 채우고, 이어 `api/programs` 로 목록을 그림 |
| 주의 | 루트에 `app.py`·`index.py`·`server.py` 같은 Flask 진입점 파일을 두면 Vercel 이 Flask 프레임워크 프리셋을 감지해 `/api` 함수 대신 `public/**` 정적 구조를 요구합니다. 이 프로젝트는 `api/index.py` 파일 기반 함수 구조를 유지하세요. |

## API

| 경로 | 설명 |
| --- | --- |
| `GET /api/health` | `{"ok": true, "today": "YYYY-MM-DD"}` |
| `GET /api/load` | 헤더용 메타데이터: `counts`, `sources`, `p1365`, `portal1365`(`direct`, `why`, `snapshot_fetched_at`, `note`), `fetched_at`, `stale`, `male_ok/weekend/vacation` |
| `GET /api/programs` | 목록. `?region=성남\|용인\|서울`, `?male=1`(여학생 전용 제외) |
| `GET /api/details?ids=p:1,d:2` | 상세(모집·취소 기간, 준비물, 주소, 연락처 등). 최대 8개 |
| `GET /api/refresh` | 캐시를 건너뛰고(`build_list(force=True)`) 즉시 재수집(두볼·성남센터 + 1365 실시간). 직전 목록은 장애 시 폴백으로 남는다. 앱·웹 진입 시 화면이 백그라운드로 1회 호출 |
| `GET /api/src1365` | 1365 공고만 실시간(실패 시 스냅샷)으로 돌려주는 보조 라우트. 1365.go.kr에 직접 닿지 못하는 피클 미니앱 백엔드가 사용 |

프로그램 항목: `id`(`d:` 두볼 · `s:` 성남센터 · `p:` 1365), `s`(출처), `r`(지역), `t`(제목), `o`(기관),
`d`/`d2`(활동 시작·종료일), `st`/`en`(시작·종료 시각), `h`(인정시간), `m`(1 남학생 가능 · 0 여학생 전용 · -1 확인 필요),
`c`/`a`(모집·신청 인원), `lv`(1 쉬움 · 2 보통 · 3 체력·전문), `rt`/`rf`(모집 마감·시작일), `w`(주말), `v`(방학).

## 1365 스냅샷 동기화

1365.go.kr 본사는 서버리스 실행 환경에 따라 TCP 443 연결이 막힐 수 있습니다(피클 미니앱 백엔드는 TimeoutError, Vercel icn1은 직접 연결됨).
- Vercel 백엔드: 진입(refresh) 때마다 `scrape_1365_live()`로 1365 모집중·청소년 목록을 직접 받아옵니다(무세션 POST, 결과가 비면 스냅샷 폴백).
- 피클 미니앱 백엔드: 1365에 직접 못 닿으면 이 배포의 `/api/src1365`를 거쳐 실시간 1365를 받고, 웹도 안 되면 로컬 스냅샷(`1365_snapshot.json`)을 씁니다.
- 백엔드는 6시간마다 1.5초 소켓 연결로 직접 연결 여부를 다시 확인해 `portal1365.direct`·`why`에 사실대로 기록합니다.

다음 경우를 위해 스냅샷은 계속 유지합니다: 1365 실시간 수집 실패 폴백, 브라우저로 직접 목록을 받아 파일로 넣는 방법(로컬 스냅샷 자체를 갱신할 때)

1. 브라우저에서 1365 자원봉사포털 → 봉사참여 → 시간인증봉사 목록을 **모집중·청소년**, 기간 `오늘 ~ +3개월`로 조회
2. 지역별(용인 5p · 성남 3p · 서울 3p) 결과를 `1365_snapshot.json` 형식(`fetched_at`, `counts`, `items[]`)으로 저장
3. `api/1365_snapshot.json` 을 교체하고 `api/data_1365.py` 의 `SNAPSHOT = {...}` 도 같은 내용으로 갱신
4. 커밋·푸시하면 다음 배포부터 반영 (화면 상단에 "동기화 YYYY-MM-DD HH:MM" 로 표시됨)

`items[]` 항목: `id`(progrmRegistNo), `r`(용인/성남/서울), `g`(구), `t`, `o`, `cat`, `mode`, `d`, `d2`, `st`, `en`, `h`, `rf`, `rt`, `target`, `m`, `dw`, `url`.

## 검증

```bash
python3 tests/test_api.py     # /api/health·load·programs·details, 스냅샷 병합, /tmp 캐시 경로
python3 tests/test_page.py    # index.html 부팅·api/load 폴백·필터·상세·찜·일정 매칭
```

두 스크립트 모두 외부 사이트가 막혀 있어도(스냅샷 데이터만으로) 통과하도록 작성했습니다.

## 화면 기능

- 지역 칩(전체/성남/용인/서울), 기간(주말·방학/주말/방학/전체), 남학생 가능만, 정렬(활동일/마감 임박/쉬운 것부터)
- 내 일정(요일 반복·특정 날짜) 등록 → 겹치는 봉사 표시·제외. 등록된 일정 행(또는 `수정` 버튼)을 누르면 위 폼에 불러와 바로 고쳐 저장(같은 키·원래 순서 유지)하거나 수정 취소
- 내 일정 내보내기·가져오기: 「등록된 일정」 아래 `일정 내보내기` 버튼으로 `volunteer-schedules-YYYY-MM-DD.json`(파일 형식 `{"format":"volunteer-finder-schedules","version":1,"exported_at":…,"schedules":[…]}`)을 받고, 다른 기기·브라우저에서는 `일정 가져오기`로 골라 기존 일정은 둔 채 내용이 같은 일정만 건너뛰고 병합합니다
- 앱·웹 진입 시 백그라운드 자동 동기화(`api/refresh` 1회, `S.syncing` 중복 가드). 목록이 바뀐 경우에만 조용히 다시 그리고 헤더(건수·기준 시각·출처 상태)를 갱신
- 카드 → 상세 시트(모집·취소 기간, 준비물, 주소, 연락처, 원문 링크), 1차 선택(찜) → 마감 D-day와 신청 절차 정리
- 다크 모드, 모바일 하단 탭(찾기/내 일정/찜·신청)
