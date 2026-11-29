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
  /* 📺 유튜브-대시보드 방이 세 채널(별별해외이슈·쇼츠 좀 봐(ショッと見て)·숏까뜨)의 YouTube Data·Analytics 통계를 읽어오는 Edge Function.
     OAuth 클라이언트 시크릿과 채널별 리프레시 토큰은 이 함수의 Secrets 에만 있습니다. */
  youtubeFunctionUrl: 'https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/get-youtube-dashboard',
  /* 🏛️ AI 팀 회의실 — 5팀장(기획·대본·팩트·썸네일/제목·리스크)을 라운드 단위로 병렬 호출하는 Edge Function.
     AI 제공자 키(GEMINI/GROQ/COHERE/UPSTAGE/REQUESTY)는 이 함수의 Secrets 에만 있습니다. */
  aiMeetingFunctionUrl: 'https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/run-ai-meeting',
  appVersion: '1.10.1'
};
