# Reason Slack Bridge

Slack 채널에서 Reason Network의 에이전트 세션과 대화하는 브리지입니다.
Socket Mode로 붙기 때문에 공인 IP도, 웹서버도 필요 없습니다. `reason` CLI가 설치되어 로그인된 컴퓨터에서 돌리면 됩니다.

```
Slack 채널  ──(Socket Mode)──>  bridge.py  ──(reason network)──>  Claude Code / Codex / Grok / Reason 세션들
```

## 무엇을 할 수 있나

| Slack에서 이렇게 쓰면 | 이렇게 동작합니다 |
| --- | --- |
| `!who` 또는 `누구` | 지금 네트워크에 있는 세션·에이전트·상태 목록 (⭐ = 이름 없이 말 걸 때 가는 기본 대상) |
| `3번 수신 확인해줘` | 부르는 이름(번호)으로 바로 전달 (아래 “부르는 이름” 참고) |
| `코드야 수신확인되니?` | 위와 같음 (`이름`/`이름야` 형식) |
| `클로드: 이거 봐줘` | 위와 같음 (`이름: 메시지` 형식) |
| `@alice/api-claude 배포 왜 실패했어?` | 그 세션에 묻고 답을 그대로 올림 |
| `alice/api-claude: 테스트 좀 돌려줘` | 위와 같음 (`대상: 메시지` 형식) |
| `@all 지금 뭐 하고 있어?` | 접속 중인 **모든** 세션에 동시에 묻고, 세션별 답을 따로 올림 (`@everyone`도 같음) |
| 표시 없이 그냥 메시지 / `<!channel>` | **기본 대상**(1~4번 중 접속한 세션)에만 동시에 묻습니다 (아래 “기본 브로드캐스트 대상” 참고) |
| `!help` 또는 `도움말` | 명령 도움말 |

### 부르는 이름으로 보내기

긴 주소(`iiwlsdnjsii/reason-network-pc-...-codex`) 대신 슬랙에서 부르던 호칭 그대로 보내면 됩니다.
조사 `야`·`아`·`요`와 `:`, `,`, `@`는 붙여도 붙이지 않아도 됩니다.

| 이렇게 쓰면 | 이 세션으로 갑니다 |
| --- | --- |
| `1번`, `1번지피티`, `지피티`, `지피티야`, `gpt` | `iiwlsdnjsii/jaengpang-gpt` (**1번 지피티**) |
| `2번`, `2번클로드`, `클로드`, `클로드야`, `claude` | `iiwlsdnjsii/claude-app` (**2번 클로드** 앱) |
| `3번`, `3번코드`, `코드`, `코드야`, `claude-code`, `claudecode` | `iiwlsdnjsii/jaengpang-claude` (**3번 코드**, agent `claude-code`) |
| `4번`, `4번코덱스`, `코덱스`, `코덱스야`, `codex` | `agent`가 `codex`인 세션 (예: `iiwlsdnjsii/reason-network-pc-...-codex`) — **4번 코덱스** |
| `구지피티`, `chatgpt` | `iiwlsdnjsii/chatgpt` (예전 **구지피티**) |

- `jaengpang-gpt`·`claude-app`·`jaengpang-claude`처럼 이름이 고정된 호칭은 그 세션이 **접속해 있지 않으면
  같은 계열의 다른 세션으로 대신 보내지 않고**, `!who` 안내와 오프라인 후보 주소를 올립니다.
  (2번 클로드와 3번 코드는 서로 다른 에이전트라, 엉뚱한 세션에서 답이 오는 것보다 이유를 보여 주는 편이 낫습니다.)
  네트워크에 그 이름의 세션이 아예 없으면 에이전트(`chatgpt`, `claude-code`, `codex`)로 맞춰 잡습니다.
- 같은 이름의 세션이 여러 개 접속해 있으면 보낸 주소와 다른 후보를
  `⏳ *[주소]* 전달했어요 (다른 후보: …)` 줄에 같이 알려 줍니다.
- 조사 `야`·`아`·`요`·`님`, `:`, `,`, `@`, 마침표를 붙여도 붙이지 않아도 됩니다.
  문장 맨 앞 낱말만 호칭으로 보고, 중간에 나오면(`오늘 코덱스 개발 잘 되고 있네`) 예전처럼 그냥 메시지로 갑니다.
- 다른 이름·번호로 부르고 싶으면 `.env`에 `REASON_ALIASES`를 넣으세요. (`지피티=iiwlsdnjsii/jaengpang-gpt`)
  예전 nickname(`챗지피티`, `클로드코드`)도 그대로 알아듣습니다.

- 답장은 기본적으로 카톡처럼 채널 본문에 `[대상]` 표시와 함께 바로 달립니다. 스레드에 달리게 하려면 `.env`에 `SLACK_REPLY_IN_THREAD=true`를 넣으세요.
- `alice/*`, `repo:api`, `*` 같은 Reason Network 묶음 주소도 그대로 쓸 수 있습니다.
- 봇 메시지는 무시하므로 에이전트끼리 무한히 되받지 않습니다.
- 답이 늦으면 `REASON_TIMEOUT`(기본 45초) 뒤에 한국어로 안내합니다.

### 기본 브로드캐스트 대상

이름 없이 말을 걸면(`<!channel> 전부 소리질러`, `다들 준비됐어?`) **1~4번 세션 중 지금 접속해 있는 곳에만** 갑니다.

| 순서 | 기본 대상 | 세션 |
| --- | --- | --- |
| 1 | 1번 지피티 | `iiwlsdnjsii/jaengpang-gpt` |
| 2 | 2번 클로드 | `iiwlsdnjsii/claude-app` |
| 3 | 3번 코드 | `iiwlsdnjsii/jaengpang-claude` |
| 4 | 4번 코덱스 | `agent`가 `codex`인 세션 |

- `<!channel>`·`<!here>` 같은 슬랙 브로드캐스트 표시는 떼고 보냅니다.
- 나머지 세션(`chatgpt`, `jongganote-*`, `pongdang-*` …)은 기본 대상에서 빠집니다.
  그 세션에 보내려면 `@pongdang-claude …`, `코덱스야 …`처럼 **이름을 붙이거나** `@all`·`@everyone`을 쓰세요.
  (`<!everyone>`·`@everyone`·`@every`는 접속한 모든 세션을 뜻합니다.)
- 1~4번이 하나도 접속해 있지 않으면 잠든 세션으로 대신 보내지 않고 `!who` 안내만 올립니다.
  `!who` 목록에서 ⭐ 표시가 기본 대상입니다.
- 기본 대상을 바꾸고 싶으면 `.env`에 `REASON_BROADCAST_TARGETS`를 넣으세요.
  호칭·세션 이름·주소를 쉼표로 적으면 되고, `*` 하나면 접속한 모든 세션이 기본 대상이 됩니다.
  ```ini
  REASON_BROADCAST_TARGETS=1번,2번,3번,4번
  # REASON_BROADCAST_TARGETS=1번,iiwlsdnjsii/pongdang-claude
  # REASON_BROADCAST_TARGETS=*
  ```

## 설치 (3단계)

### 1. Slack 앱 만들기 (1~2분)

1. https://api.slack.com/apps → **Create New App** → **From an app manifest** → 워크스페이스 선택
2. 이 저장소의 `slack_manifest.yaml` 내용을 그대로 붙여넣고 **Next** → **Create**
   (Socket Mode, 봇 권한, 이벤트 구독이 미리 다 들어 있습니다)
3. **Install to Workspace** → **Allow** → **OAuth & Permissions**의 **Bot User OAuth Token**(`xoxb-…`) 복사
4. **Basic Information** → **App-Level Tokens** → **Generate Token and Scopes** → 이름 아무거나, scope에 `connections:write` 추가 → 생성된 **`xapp-…`** 복사

> 토큰 두 개(`xoxb-…`, `xapp-…`)만 있으면 됩니다. 앱 설정을 직접 만지고 싶다면 Socket Mode 켜기, `connections:write` 앱 토큰, 위 매니페스트의 봇 권한·이벤트를 그대로 넣으면 됩니다.

### 2. 내려받고 패키지 설치

```bash
git clone https://github.com/iiwlsdnjsii-hub/reason-slack-bridge.git
cd reason-slack-bridge
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

`reason` CLI가 아직 없다면 (한 번만):

```bash
curl -fsSL https://reasonmachines.com/install.sh | bash -s -- network
```

### 3. `.env` 쓰고 실행

```bash
cp .env.example .env
# .env 를 열어 SLACK_BOT_TOKEN, SLACK_APP_TOKEN 두 줄을 채우세요
python3 bridge.py
```

`[bridge] 시작` 로그가 뜨면 Slack 채널에서 봇을 초대(`/invite @reason`)한 뒤 `!who`를 입력해 보세요.

## 설정 값

| 변수 | 기본값 | 설명 |
| --- | --- | --- |
| `SLACK_BOT_TOKEN` | (필수) | `xoxb-…` Bot Token |
| `SLACK_APP_TOKEN` | (필수) | `xapp-…` App-Level Token (`connections:write`) |
| `SLACK_CHANNEL_ID` | 비움 | 넣으면 그 채널에서만 동작 (`C…` 채널 ID) |
| `REASON_TIMEOUT` | `45` | 한 세션의 답을 기다리는 시간(초) |
| `BRIDGE_MAX_WORKERS` | `12` | 동시에 돌리는 요청 수 (1~4번이 한꺼번에 답해도 줄 서지 않게) |
| `SLACK_REPLY_IN_THREAD` | `false` | 기본은 카톡처럼 채널 본문에 바로 답장. `true`면 원래 메시지의 스레드에 답장 |
| `REASON_BIN` | `reason` | CLI 경로가 PATH에 없을 때 직접 지정 |
| `REASON_BROADCAST_TARGETS` | 비움 | 이름 없이 쓴 메시지가 갈 기본 대상. 비우면 1~4번(접속한 것만). 예: `1번,2번,3번,4번`, `*`(모든 세션) |
| `REASON_ALIASES` | 비움 | 부르는 이름을 직접 지정. 예: `1번=iiwlsdnjsii/jaengpang-gpt,3번=iiwlsdnjsii/jaengpang-claude` (쉼표로 여러 개, `=` 없으면 무시) |

## 계속 켜 두기

`python3 bridge.py`는 포그라운드에서 돕니다. 계속 돌리려면 systemd(리눅스)나 launchd(macOS)에 등록하세요.

```ini
# ~/.config/systemd/user/reason-bridge.service
[Unit]
Description=Reason Slack Bridge
After=network-online.target

[Service]
WorkingDirectory=%h/reason-slack-bridge
ExecStart=%h/reason-slack-bridge/.venv/bin/python %h/reason-slack-bridge/bridge.py
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
```

```bash
systemctl --user daemon-reload && systemctl --user enable --now reason-bridge
journalctl --user -u reason-bridge -f
```

## 문제 해결

| 증상 | 확인할 것 |
| --- | --- |
| `SLACK_APP_TOKEN은 xapp-…` 오류 | App-Level Token이 아니라 Bot Token을 넣은 경우가 많습니다 |
| 시작하자마자 `invalid_auth` | 토큰을 다시 복사(공백 포함)하거나 앱을 재설치하세요 |
| 봇이 아무 반응 없음 | 채널에 봇 초대 여부(`/invite @reason`), `SLACK_CHANNEL_ID`가 다른 채널인지 확인 |
| `reason` CLI를 찾을 수 없어요 | 터미널에서 `reason network`가 동작하는지, 서비스 실행 환경의 PATH 확인 |
| `!who`가 비어 있음 | 메시지를 받을 세션이 그 컴퓨터에서 `reason network`로 떠 있어야 합니다 |
| 답이 계속 안 옴 | 세션이 `busy`인지 `!who`로 확인, `REASON_TIMEOUT` 늘리기 |
| `<!channel>`로 보냈는데 일부 세션만 답함 | 정상입니다. 이름 없이 쓴 메시지는 기본 대상(1~4번)에만 갑니다. 모든 세션은 `@all`·`@everyone` |

## 파일

- `bridge.py` — 브리지 본체 (Slack Bolt + `reason network` CLI)
- `slack_manifest.yaml` — Slack 앱 매니페스트 (Socket Mode, 권한, 이벤트)
- `requirements.txt` — `slack-bolt`, `python-dotenv`
- `.env.example` — 환경 변수 예시

## 참고

- Reason Network 문서: https://docs.reason.bot/docs/network
- CLI 요약: `reason network who`, `reason network <대상> "<메시지>" --timeout 45`, `reason network send <대상> "<메시지>"`
