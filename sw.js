/* 비서 통합 회의실 — offline shell
   정책: HTML/CSS/JS 는 네트워크 우선(항상 최신), 실패 시 캐시.
   이미지·매니페스트는 캐시 우선.
   v11: 기준 한도에서 차감한 '예상 %'·게이지 표시 (v1.4.1)
   v18: 📅 업로드-캘린더 채널방 (노션 일정 · 달력/타임라인) (v1.5.0)
   v23: 📺 유튜브-대시보드 채널방 (구독·조회·영상 성과·미응답 댓글) (v1.6.0)
   v29: 📺 유튜브 대시보드 고대비 리뉴얼 — v0 시안, 라이트/다크 토글 (v1.6.6)
   v31: 🏛️ AI 팀 회의실 — 5팀장 병렬 회의(고속 2·풀 5라운드) · 최종안 복사 (v1.7.0)
   v33: 📺 유튜브 대시보드에 숏까뜨 추가 · ショッと見て → 쇼츠 좀 봐 한글 이름 (v1.8.1)
   v35: 실시간 자동 연결 기본 해제(수동 새로고침) · 다시 그려도 스크롤 유지 · 첫 화면 유튜브 대시보드 · AI 팀 회의실 함수 연결 (v1.8.3)
   v36: 첫 화면을 저장값(startDash)과 무관하게 항상 📺 유튜브-대시보드로 강제 (v1.8.4)
   v37: 📺 유튜브 대시보드 🤖 AI 채널 분석 · 🏛️ AI 회의실로 넘기기 (v1.8.5)
   v38: AI 분석 제목 정리 · 회의실 참고자료 영상 개수 수정 (v1.8.6)
   v39: 국기 이모지 → 이미지(flagcdn) · 숏까뜨 ⭐ → 🎬 (v1.8.7)
   v40: 🎬 쇼츠 제작실 탭 (v1.8.8)
   v41: 쇼츠 제작실 - 클립 검색 폴백·길이 기준 문구 (v1.8.9)
   v42: 쇼츠 제작실 - 검색어 폴백·실검색 표기 (v1.9.0)
   v43: 쇼츠 제작실 - 드로어 배지 정리 (v1.9.1)
   v44: 쇼츠 제작실 - 🎤 주제·메모 음성 입력 버튼 (v1.9.2)
   v45: 음성 정지 시 중간 결과 정리 · 입력칸 aria-label (v1.9.3)
   v46: 쇼츠 제작실 1단계(클립 후보 6~8개) → 2단계(선택 영상 내용 기반 대본) · 추천 주제 5개 · 🎤 리센뉴스 채널 (v1.10.0)
   v47: 리센뉴스 필터·캘린더 칩 · 첫 진입 추천 주제 자동 로드 (v1.10.1)
   v48: 🎨 v0 시안 전체 UI 개편 — 다크 글래스·보라 액센트·사이드바/하단 6탭 · AI 회의실 반박 토론(3·5라운드) + 쇼츠 넘기기 (v2.0.0)
   v49: 탭 전환 견고화(방 목록 재조회) · 폰 채널 필터 가로 스크롤 (v2.0.1)
   v50: 쇼츠→유튜브 대시보드 탭 전환 누락 수정 (v2.0.2)
   v51: 7일 막대 전부 조회수 숫자 · 댓글 AI 답글 초안·원클릭 답글 · 쇼츠 결과 바로 수정·회의실 바로 보내기 (v2.0.3)
   v52: 답글·수정 입력칸이 포커스 때 흰 배경에 묻히던 문제 수정 (v2.0.4)
   v53: 쇼츠 제작실 — 도파민 PASS 뒤에도 🔁 제목만 다시 뽑기 · 🔁 전체 더 세게 다시 쓰기 상시 노출(이전 제목 제외) (v2.2.0)
   v54: 원클릭 GitHub Actions 자동 영상 만들기 연결 (v2.2.0)
   v55: 📁 드라이브 최신 영상 고르기 · 브금대통령 BGM · 하단 출처 · 원본 영상 우선 검색 (v2.3.0)
   v56: 📤 폰에서 영상 바로 올리기(구글 드라이브 직통 업로드) (v2.3.1)
   v57: 🎬 숏까뜨 리센느 집중 / 연예·이슈 종합 모드 전환 (v2.3.2)
   v58: 📨 비서 통합 회의실 넘기기·전체 복사 태그 @수지 → @모두 변경 (v2.3.3)
   v59: 📱 모바일 가로 드래그·밀림 방지 (overflow-x: hidden 고정) (v2.3.4)
   v60: 🎬 자동 렌더링 완성본(MP4·썸네일) 회의실 원클릭 전송 추가 (v2.3.5)
   v61: 💾 새로고침 시 렌더링 결과(MP4·썸네일 링크) 유지 저장 (v2.3.6)
   v62: 🎬 멀티클립 자동 컷 분할·하이라이트 추출·TTS 무음 압축 엔진 v2 (v2.3.7)
   v63: 📤 대본 생성 전 상단에도 폰 영상 업로드·완성 영상 다운로드 버튼 상시 표시 (v2.3.8)
   v64: ⬇️ 클립 후보 카드에 백업 변환 사이트 9convert 링크 추가 (v2.3.9)
   v65: ⚠️ 자막 미수신 시 결과 상단 빨간 경고 배너 표시 (v2.3.10)
   v66: 🔥 추천 주제를 실제 유튜브 영상에서 뽑아 videoId까지 연결 · 🔁 제목만 다시 뽑기에 도파민 재채점 · 자막 규격을 노션 02/파이프라인과 동일하게(안전영역 y=1342~1462 · 숏까뜨 v4) (v2.4.0)
   v69: 🏢 AI 오피스 배경을 JPEG(215KB)로 — 첫 로딩에 판이 비어 보이지 않게 (v2.6.0)
   v68: 🏢 AI 오피스 — 2D 오피스 판·8명 캐릭터 산책/회의·실데이터 업무 관제 (v2.6.0)
   v67: 🚀 유튜브 예약 업로드+노션 등록 · ⏱️ 시작 시간 지정(02:15) · 유튜브 봇 차단 우회(android/ios/tv_embedded) · BGM 14곡(분위기별) (v2.5.0)
   v71: 🧹 쇼츠 제작실 — 불필요한 드라이브 열기·안내 카드/버튼 제거 · 회의실로 보내기 멘션 @모두 → @전체 (v2.6.1)
   v72: 🎬 쇼츠 제작실 — 완성 영상 미리보기 플레이어 · 📅 예약 / ⚡ 지금 바로 공개 선택 + 빠른 시각 버튼 · 추천에 원본 쇼츠 포함(워터마크·방송사·2차 편집 차단 강화) (v2.6.2)
   v74: 🧠 올린 영상(드라이브/폰 업로드)을 Gemini가 직접 보고(화면+소리) 대본·추천 시작 시간 · 도파민 자동 재작성(최대 3회) · 업로드→자동 분석 연결 (v2.6.4)
   v76: 🎬 자동 렌더링 3단 배치 정정 — 하단 자막을 중앙 영상 아래 검은 띠(1560~1920·중심 1730)로 내리고, 세로 원본도 중앙 영상 최대 높이 1240으로 제한 (v2.6.6)
   v77: 🚫 쇼츠 제작실 — 영상 파일 없이는 대본을 짜지 않음(추천·클립 카드는 영상 올리기 게이트로) · 숏까뜨 💜 리센느 집중/🔥 연예·이슈 종합 모드 전환 시 옛 응답이 섞이던 문제 수정 (v2.6.7)
   v75: 🌐 전 플랫폼 영상 검색 — 유튜브+인스타·X·틱톡·페북·레딧·네이버 원본을 함께 찾아 추천(플랫폼 배지·플랫폼별 무료 다운로더 버튼) · 워터마크/방송사/스톡/2차 재업로드 차단 강화 (v2.6.5) */
/* v78: 🏛️ AI 팀 회의실 제거 · 📥 제작 접수 & 레이더 · 📋 4채널 지침서 · 📈 터진/안 터진 쇼츠 비교 (v2.7.0) */
/* v84: 🔥 대박 공식 분석 & 소재 추천 — 4채널 스튜디오 Top3(조회·구독 유입·유지율·참여율) → 대박 공식 3 + 다음 소재 3 · 하단 탭 9개 한 줄 (v2.8.0) */
/* v86: ✨ 쇼츠 렌더 fancy 엔진 — 자막 팝인·핵심어 하이라이트·컷 전환 줌/원형/슬라이드(화이트플래시 제외)·상단 글래스 카드/하단 필·핵심 숫자 배지·마지막 1.5초 구독 아웃트로(일본어 분기)·SFX·BGM 오토덕킹·색감/선명도 보정 (v2.8.2) */
/* v87: 🎬 쇼츠 렌더 — 구독 배지를 쇼츠 왼쪽 아래 프로필·구독 버튼 위로 옮기고 바운스 ↓화살표 추가 · 하단 자막 전용 폰트 Pretendard-ExtraBold (v2.9.0) */
/* v88: ✂️ 쇼츠 제작실 편집 — 컷별 초단위 구간 · 크롭/확대(로고 제거) · 원본 소리 볼륨 · 1080x1920 실시간 미리보기 · 화면 자막 줄별 편집 · 대본 붙여넣기/덮어쓰기 방지 · 상단 채널명·SHORTS 마크 제거 · 하단 진행 게이지 제거 (v2.9.0) */
/* v89: 🎙️ 리쎈뉴스 TTS 복원 — rescenews 기본 목소리를 01~05편과 같은 Google Cloud TTS ko-KR-Chirp3-HD-Enceladus 로 (나머지 채널은 Gemini TTS Puck/Umbriel 그대로) (v2.9.1) */
/* v90: 📱 태블릿 서버 5종 통합 — 자막·음성·스틸컷·터널 자동갱신·예약댓글/떡상 감시·웹 원격제어 (v3.0.0) */
/* v91: 👑 참모실 사이드바 계정 표시 — '이태희 · 오류동' → 'CEO · LTH' (아바타 글자 포함 이름·동네 노출 제거) (v3.0.1) */
/* v92: 🛰️ 태블릿 LiteLLM 게이트웨이 1순위 연동 · Gemini 키 4개 로테이션(회의실·TTS) · OpenRouter 무료 폴백 (v3.0.2) */
/* v93: 📱 태블릿이 직접 쇼츠 FFmpeg 렌더 — tablet-bridge 렌더 중계 · 진행률·Range MP4 · 없으면 GitHub 자동 폴백 (v3.0.3) */
/* v96: 🎵 브금대통령 자동 출처 표기 — 고른 BGM(또는 자동 선곡·렌더 로그의 실제 곡)이 브금대통령 곡이면 유튜브 설명란 끝에 공식 표기를 중복 없이 자동 추가 · optgroup 자동 인식 · 이모지 곡명(🎻) 깨짐 수정 (v3.0.5) */
/* v97: 🏆 AI 팀장 실사용 순위(2026-12-03) — 사용량 카드 순위 배지·역할·순위판 정렬 · 제작 접수 담당 비서에 @나라 · AI 오피스 9명(나라 🍊) (v3.1.0) */
/* v98: 🎨 쇼츠 디자인 테마 4종 — 민트 알약(기본)·에디토리얼(코랄)·모던 글래스·방송 뉴스 + 🤖 자동 추천 · 풀블리드 오버레이 (v3.1.1) */
/* v99: 브금대통령 2026-12-03 3곡 */
/* v100: 🧩 쇼츠 디자인 부위별 자유 조합 — 제목(title_theme)·배지(stat_theme)·자막(caption_theme)을 따로따로 · theme="mix" · 자동 추천도 필요하면 부위를 섞는다 (v3.1.2) */
/* v107: 유튜브 쿼터 오류 문구를 '17:00 리셋' 안내로 · 소재&접수 헤더 이름 통일 (v3.2.6) */
/* v106: 그때시네 목표 칩도 '확인 불가' 대신 '테스트 중' (v3.2.5) */
/* v105: 폰 상단 바로가기 짧은 이름(현황·비교·공식) · 840px 채널 카드 1단 · 예약 시각 모바일 표시 (v3.2.4) */
/* v104: 노션 06 이 늦게 도착해도 '우리 채널 현황'을 다시 그린다(예약·미제작 누락 수정) (v3.2.3) */
/* v103: 노션 06 동시 요청 429 대비 1회 재시도 · 읽기 실패 시 '확인 불가' 표기 · 채널 분석/캘린더/사용량 헤더 이름 정리 (v3.2.2) */
/* v102: 🕰️ 그때시네(5번째 테스트 채널) 카드 — 토큰 없으면 '테스트 중·스튜디오 바로가기', 기존 4채널은 그대로 (v3.2.1) */
/* v101: 🧹 9탭 → 5탭(오피스·소재&접수·쇼츠·채널 분석·비서실) · 🆕 우리 채널 현황(채널별 최신 5건·오늘 목표·자막/고정 배지·스튜디오/드라이브) · 오늘의 소재 통합 · 쿼터 소진 시 저장본+노션 06 보완 (v3.2.0) */
const CACHE = 'pickle-meeting-room-v107';
const ASSETS = [
  './',
  './index.html',
  './styles.css?v=3.2.6',
  './shell-v2.css?v=3.2.6',
  './office.css?v=2.6.0',
  './studio.css?v=3.2.6',
  './config.js?v=3.2.6',
  './vendor/supabase.js',
  './office.js?v=3.2.6',
  './shorts-bgm-credit.js?v=3.2.6',
  './app.js?v=3.2.6',
  './manifest.webmanifest?v=3.2.6',
  './assets/office/office-bg.jpg',
  './assets/office/office-bg-tiny.jpg',
  './assets/office/avatar-ceo.png',
  './assets/office/avatar-suji.png',
  './assets/office/avatar-bori.png',
  './assets/office/avatar-maji.png',
  './assets/office/avatar-nara.png',
  './assets/office/avatar-topic.png',
  './assets/office/avatar-script.png',
  './assets/office/avatar-review.png',
  './assets/office/avatar-edit.png',
  './icons/icon-192.png',
  './icons/icon-512.png',
  './icons/maskable-512.png'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(ASSETS)).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // 문서: 네트워크 우선, 오프라인이면 캐시된 셸
  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone();
          caches.open(CACHE).then((cache) => cache.put('./index.html', copy));
          return res;
        })
        .catch(() => caches.match('./index.html').then((hit) => hit || caches.match('./')))
    );
    return;
  }

  // 이미지/아이콘: 캐시 우선
  if (req.destination === 'image') {
    event.respondWith(
      caches.match(req).then((hit) => hit || fetch(req).then((res) => {
        const copy = res.clone();
        caches.open(CACHE).then((cache) => cache.put(req, copy));
        return res;
      }))
    );
    return;
  }

  // 스크립트/스타일/매니페스트: 네트워크 우선 → 실패 시 캐시
  event.respondWith(
    fetch(req)
      .then((res) => {
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then((cache) => cache.put(req, copy));
        }
        return res;
      })
      .catch(() => caches.match(req))
  );
});
