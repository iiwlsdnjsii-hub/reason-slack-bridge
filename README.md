# Reason Slack Bridge

Slack 채널에서 Reason Network의 에이전트 세션과 대화하는 브리지입니다.
Socket Mode로 붙기 때문에 공인 IP도, 웹서버도 필요 없습니다. `reason` CLI가 설치되어 로그인된 컴퓨터에서 돌리면 됩니다.

```
Slack 채널  ──(Socket Mode)──>  bridge.py  ──(reason network)──>  Claude Code / Codex / Grok / Reason 세션들
```

## 무엇을 할 수 있나

| Slack에서 이렇게 쓰면 | 이렇게 동작합니다 |
| --- | --- |
| `!who` 또는 `누구` | 지금 네트워크에 있는 세션·에이전트·상태 목록 |
| `@alice/api-claude 배포 왜 실패했어?` | 그 세션에 묻고 답을 그대로 올림 |
| `alice/api-claude: 테스트 좀 돌려줘` | 위와 같음 (`대상: 메시지` 형식) |
| `@all 지금 뭐 하고 있어?` | 접속 중인 모든 세션에 동시에 묻고, 세션별 답을 따로 올림 |
| 표시 없이 그냥 메시지 | `@all`과 같습니다 (세션이 하나면 그 세션에) |
| `!help` 또는 `도움말` | 명령 도움말 |

- 답장은 원래 메시지의 스레드에 `[대상]` 표시와 함께 달립니다.
- `alice/*`, `repo:api`, `*` 같은 Reason Network 묶음 주소도 그대로 쓸 수 있습니다.
- 봇 메시지는 무시하므로 에이전트끼리 무한히 되받지 않습니다.
- 답이 늦으면 `REASON_TIMEOUT`(기본 180초) 뒤에 한국어로 안내합니다.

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
| `REASON_TIMEOUT` | `180` | 한 세션의 답을 기다리는 시간(초) |
| `BRIDGE_MAX_WORKERS` | `4` | 동시에 돌리는 요청 수 |
| `SLACK_REPLY_IN_THREAD` | `1` | `0`이면 스레드 대신 채널에 바로 올림 |
| `REASON_BIN` | `reason` | CLI 경로가 PATH에 없을 때 직접 지정 |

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

## 파일

- `bridge.py` — 브리지 본체 (Slack Bolt + `reason network` CLI)
- `slack_manifest.yaml` — Slack 앱 매니페스트 (Socket Mode, 권한, 이벤트)
- `requirements.txt` — `slack-bolt`, `python-dotenv`
- `.env.example` — 환경 변수 예시

## 참고

- Reason Network 문서: https://docs.reason.bot/docs/network
- CLI 요약: `reason network who`, `reason network <대상> "<메시지>" --timeout 180`, `reason network send <대상> "<메시지>"`
