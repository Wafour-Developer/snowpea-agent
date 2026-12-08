<!-- guide: google; version: 1; language: ko -->
<!-- 고정 문구이며 모델이 쓰지 않습니다. 자비스는 한 번에 한 단계씩 보내고 "다 했어요"를 기다립니다.
     {loopback_redirect}, {remote_redirect}, {settings_path} 는 코어(jarvis/connect.py)가
     데몬의 로그인과 같은 상수로 채웁니다. -->

## 1. Google Cloud 프로젝트 고르기

https://console.cloud.google.com/projectcreate 를 열어 프로젝트를 만드세요(이름은 아무거나, 예: "snowpea"). 이미 쓰는 프로젝트가 있으면 콘솔 위쪽 프로젝트 목록에서 골라도 됩니다. 이 프로젝트가 snowpea가 메일과 일정을 읽도록 허용하는 OAuth 클라이언트를 갖게 됩니다.

## 2. Gmail MCP API와 Calendar MCP API 켜기

Google의 Gmail·Calendar MCP 서버는 개발자 프리뷰입니다. 프로젝트에서 두 API를 모두 사용 설정하세요.

- Gmail MCP API: https://console.cloud.google.com/apis/library/gmailmcp.googleapis.com
- Calendar MCP API: https://console.cloud.google.com/apis/library/calendarmcp.googleapis.com

링크가 API 페이지로 열리지 않으면 API 라이브러리에서 "Gmail MCP", "Calendar MCP"를 검색하세요. Google의 설정 안내는 https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server 입니다.

## 3. OAuth 동의 화면 설정

https://console.cloud.google.com/apis/credentials/consent 를 여세요. "외부"를 고르고(내 계정이 Workspace 조직 소속이고 조직 안에서만 쓸 때는 "내부"), 앱 이름과 내 이메일을 채운 뒤 내 Google 계정을 테스트 사용자로 추가하세요. 앱을 게시할 필요는 없습니다.

앱이 "테스트" 상태인 동안에는 Google이 일주일쯤 뒤 로그인을 풀 수 있습니다. 그럴 때는 5단계의 로그인만 다시 하면 됩니다.

## 4. OAuth 클라이언트 만들기

https://console.cloud.google.com/apis/credentials 에서 "사용자 인증 정보 만들기", "OAuth 클라이언트 ID"를 고르고 다음처럼 설정하세요.

- 애플리케이션 유형: **데스크톱 앱**. "웹 애플리케이션"은 고르지 마세요.
- 위 Google 설정 안내대로, 이 클라이언트를 AI 에이전트가 쓰는 용도로 표시하세요.
- 리디렉션 URI는 추가하지 마세요. 데스크톱 앱 클라이언트는 snowpea의 리디렉션을 따로 등록하지 않아도 받아 줍니다.

PC에서 로그인할 때(snowpea 데스크톱 앱, 터미널 앱, 또는 그 PC에서 연 snowpea 웹) snowpea가 쓰는 리디렉션은 `{loopback_redirect}` 입니다. 포트는 연결을 누를 때마다 컴퓨터가 빈 포트를 골라 쓰기 때문에, 127.0.0.1의 어떤 포트든 받아 주는 Google의 데스크톱 앱 유형이 맞습니다.

다른 컴퓨터에서 snowpea 웹을 열었다면 웹 페이지는 보통 연 주소 기준의 `{remote_redirect}` 를 대신 요청합니다. 데스크톱 앱 클라이언트는 이 주소를 받지 않고, 원격 웹 로그인으로는 이 로그인을 끝낼 수도 없습니다. snowpea가 도는 PC에서 연결하세요.

Google이 클라이언트 ID와 클라이언트 보안 비밀을 보여 주면 그 창을 열어 두세요. 이 대화에는 복사해 붙이지 마세요.

## 5. PC에서 클라이언트 ID와 보안 비밀 입력

이 단계는 PC 앞에서 해야 합니다. snowpea 앱에서 **{settings_path}** 를 여세요. 거기에 클라이언트 ID와 보안 비밀을 붙여 넣고 연결을 누르세요. snowpea가 보안 비밀을 자체 자격 증명 저장소에 보관하고, Gmail·Calendar 서버를 추가한 뒤, 브라우저에서 Google 로그인을 엽니다. 테스트 사용자로 추가한 계정으로 로그인해 Google이 보여 주는 권한을 허용하세요.

클라이언트 ID나 보안 비밀을 채팅에 입력하지 마세요. 실수로 여기에 붙여 넣어도 제가 보기 전에, 이 대화에 저장되기 전에 snowpea가 지웁니다. 다만 입력한 곳에는 사본이 남을 수 있습니다. 텔레그램·디스코드의 대화 기록, 앱의 입력창, 클립보드에서 직접 지우세요. 설정 창 밖에 한 번이라도 드러났다면 Google에서 새 보안 비밀을 만드세요.

## 6. 잘 됐는지 확인

다 하셨으면 알려 주세요. 제가 로그인을 확인해서 Gmail과 Calendar 중 어느 쪽이 로그인되었는지 알려 드립니다. Google 로그인은 계정 이름을 snowpea에 알려 주지 않으므로 계정은 말씀드리지 않습니다. 이후 메일과 일정 읽기는 묻지 않고 하고, 초안 작성·라벨 변경·일정 변경은 계속 먼저 물어봅니다.
