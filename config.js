/* 비서 통합 회의실 — Supabase 연결 설정
   공개용 anon(publishable) 키만 들어 있습니다. service_role 키는 절대 넣지 마세요.
   ※ 아래 세 함수 주소는 Supabase Edge Function 입니다. 함수 Secrets 에 APP_ACCESS_KEY 를
     설정하면, 화면은 localStorage 'pickle_app_key'(설정 → 보안)에 저장한 키를
     x-app-key 헤더로 함께 보냅니다. */
window.PICKLE_ROOM_CONFIG = {
  supabaseUrl: 'https://fbmgkbspiswuekvlhpth.supabase.co',
  supabaseAnonKey: 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImZibWdrYnNwaXN3dWVrdmxocHRoIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTU2NzMyNjcsImV4cCI6MjExMTI0OTI2N30.ftVWRn_MyS4pk0gSU9HULUvS-vmjbvgWa2LPENv_1JY',
  publicBase: 'https://tae2-sudo.github.io/pickle-meeting-room/',
  /* 📊 AI-API-사용량 방의 '실시간 실측 새로고침' 버튼이 호출하는 Supabase Edge Function.
     API 키는 이 함수의 Secrets 에만 있고 브라우저에는 없습니다(피클 토큰도 쓰지 않음). */
  quotaFunctionUrl: 'https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/check-api-quotas',
  /* 📅 업로드-캘린더 방이 노션 '📅 06 - 업로드 캘린더' 일정을 읽어오는 Edge Function.
     노션 키(NOTION_API_KEY)는 이 함수의 Secrets 에만 있습니다. */
  calendarFunctionUrl: 'https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/get-upload-calendar',
  /* 📺 유튜브-대시보드 방이 5채널(별별해외이슈·엑스의 고백·숏까뜨·방구석테레비·케이스 404)의 YouTube Data·Analytics 통계를 읽어오는 Edge Function.
     OAuth 클라이언트 시크릿과 채널별 리프레시 토큰은 이 함수의 Secrets 에만 있습니다. */
  youtubeFunctionUrl: 'https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/get-youtube-dashboard',
  /* 🤖 무료 AI 호출 함수 — 유튜브 'AI 채널 분석'(analyze_youtube)과 댓글 답글 초안(comment_reply_draft).
     AI 팀 회의실(5팀장 병렬 회의)은 v2.7.0 에서 화면과 함께 제거했고, 이 함수는 위 두 기능에만 쓰입니다.
     AI 제공자 키(GEMINI/GROQ/COHERE/UPSTAGE/REQUESTY)는 이 함수의 Secrets 에만 있습니다. */
  aiMeetingFunctionUrl: 'https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/run-ai-meeting',
  /* 📥 제작 접수 & 레이더 — 공개 뉴스를 5채널에 맞춰 골라 주는 Edge Function(피클 토큰 0).
     Gemini 무료 키가 있으면 요약·점수를 다듬고, 없으면 RSS 요약을 그대로 씁니다. */
  radarFunctionUrl: 'https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/get-viral-radar',
  /* 📋 5채널 지침서 — 노션 최신 제작 규격을 카드 5장으로 정리하는 Edge Function.
     노션 키(NOTION_API_KEY)는 이 함수의 Secrets 에만 있습니다. */
  guideFunctionUrl: 'https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/get-channel-guide',
  /* 📱 태블릿 서버 중계 — 태희님 샤오신 패드 13 프로 Termux 다운로드 서버의
     상태·레이더·임시파일 정리·재시작을 대신 호출한다. 태블릿 토큰은 이 함수의
     Secrets 에만 있고 브라우저로는 나가지 않는다. */
  tabletFunctionUrl: 'https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/tablet-bridge',
  /* 🔥 대박 공식 분석 — 5채널 유튜브 스튜디오 Top3 지표를 읽고 무료 Gemini 로
     「대박 공식 3 + 다음 소재 3」을 만드는 Edge Function.
     OAuth 토큰·Gemini 키는 이 함수의 Secrets 에만 있습니다(피클 토큰 0). */
  formulaFunctionUrl: 'https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/get-studio-formula',
  appVersion: '3.12.42'
};
