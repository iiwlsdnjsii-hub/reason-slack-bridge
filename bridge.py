#!/usr/bin/env python3
"""Reason Network <-> Slack 브리지 (Socket Mode).

Slack 채널에 쓴 메시지를 `reason network` CLI로 세션에 넘기고,
돌아온 답장을 Slack 채널 본문에 그대로 올린다(카톡처럼).
`SLACK_REPLY_IN_THREAD=true`로 두면 원래 메시지의 스레드에 올린다.

    python3 bridge.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

load_dotenv()


# ---------------------------------------------------------------- 설정


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(1, int(raw))
    except ValueError:
        return default


SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN", "").strip()
SLACK_APP_TOKEN = os.environ.get("SLACK_APP_TOKEN", "").strip()
SLACK_CHANNEL_ID = os.environ.get("SLACK_CHANNEL_ID", "").strip()

REASON_BIN = os.environ.get("REASON_BIN", "reason").strip() or "reason"
REASON_TIMEOUT = _int_env("REASON_TIMEOUT", 45)  # 한 세션의 답을 기다리는 시간(초)
MAX_WORKERS = _int_env("BRIDGE_MAX_WORKERS", 12)
REPLY_IN_THREAD = os.environ.get("SLACK_REPLY_IN_THREAD", "false").strip().lower() in {"1", "true", "yes", "on"}

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")

HELP_TEXT = """*Reason 브리지 명령*

• `!who` 또는 `누구` — 지금 네트워크에 있는 세션 보기
• `1번 …`, `2번 …`, `3번 …`, `4번 …` 또는 `지피티야 …`, `클로드야 …`, `코드야 …`, `코덱스야 …` — 부르는 이름으로 바로 보내기
    예) `3번 수신 확인해줘`
    예) `코드야 수신확인되니?`
    예) `클로드: 이거 봐줘`
    예) `@지피티, 지금 뭐 해?`
• `@대상 메시지` 또는 `대상: 메시지` — 그 세션에 물어보고 답 받기
    예) `@alice/api-claude 배포 왜 실패했어?`
    예) `alice/api-claude: 테스트 좀 돌려줘`
• `@all 메시지` 또는 `@everyone 메시지` — 접속 중인 모든 세션에 동시에 묻기
• 아무 표시 없이 그냥 쓰면 *기본 대상*(1번 지피티·2번 클로드·3번 코드·4번 코덱스) 중 지금 접속해 있는 세션에 갑니다
    (`@channel`·`@here`는 떼고 보냅니다. 다른 세션은 `@세션이름`이나 `코덱스야`처럼 이름으로 부르세요)
• `!help` 또는 `도움말` — 이 도움말

*부르는 이름* (`야`·`아`·`:`는 붙여도 되고 안 붙여도 돼요)
1. `1번`·`1번지피티`·`지피티`·`gpt` → 1번 지피티 (`jaengpang-gpt`)
2. `2번`·`2번클로드`·`클로드` → 2번 클로드 앱 (`claude-app`)
3. `3번`·`3번코드`·`코드`·`claude-code` → 3번 코드 (`jaengpang-claude`)
4. `4번`·`4번코덱스`·`코덱스`·`codex` → 4번 코덱스 (codex 세션)

예전 지피티는 `구지피티`·`chatgpt`로 부르면 됩니다. 다른 이름으로 부르고 싶으면 `REASON_ALIASES`로 정할 수 있어요.

대상 주소는 `person/session` 형식이고, 네트워크에서 이름이 유일하면 `session`만 써도 됩니다.
`alice/*`, `repo:api`, `*` 같은 묶음 주소도 그대로 됩니다."""

INSTALL_HINT = (
    "`reason` CLI를 찾을 수 없어요. 이 컴퓨터에서 아래를 한 번 실행해 주세요.\n"
    "```curl -fsSL https://reasonmachines.com/install.sh | bash -s -- network```"
)

GENERIC_ERROR_HINT = "대상 주소는 `!who`로 확인할 수 있어요."


# ---------------------------------------------------------------- Reason CLI


class ReasonError(Exception):
    """CLI 호출 실패. 메시지는 Slack에 그대로 올릴 한국어 문장."""


class ReasonTimeout(ReasonError):
    pass


def _strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text or "")


def _run_cli(args: list[str], timeout: float) -> str:
    binary = shutil.which(REASON_BIN)
    if not binary:
        raise ReasonError(INSTALL_HINT)
    try:
        proc = subprocess.run(
            [binary, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise ReasonTimeout(
            f"{REASON_TIMEOUT}초 안에 답이 오지 않았어요. 세션이 바쁘거나 꺼져 있을 수 있어요. (`REASON_TIMEOUT`로 늘릴 수 있어요)"
        ) from None
    except OSError as exc:
        raise ReasonError(f"`reason` 실행이 실패했어요: {exc}") from None

    out = _strip_ansi(proc.stdout).strip()
    err = _strip_ansi(proc.stderr).strip()
    if proc.returncode != 0:
        detail = err or out or f"종료 코드 {proc.returncode}"
        raise ReasonError(f"`reason network`가 실패했어요.\n```{detail}```\n{GENERIC_ERROR_HINT}")
    return out


def network_info(include_offline: bool = False) -> tuple[str | None, list[dict]]:
    """`reason network who --json` -> (팀 이름, 세션 목록).

    기본은 오프라인이 아닌 세션만. `include_offline=True`면 오프라인 세션까지 돌려준다.
    """
    out = _run_cli(["network", "who", "--json"], 60)
    try:
        data = json.loads(out) if out else {}
    except json.JSONDecodeError:
        raise ReasonError("`reason network who --json` 결과를 읽지 못했어요. CLI를 최신 버전으로 올려 주세요.") from None

    if isinstance(data, list):  # 아주 옛 버전: 세션 배열만
        sessions, team = data, None
    elif isinstance(data, dict):
        if data.get("error"):
            raise ReasonError(f"`reason network who` 오류: {data['error']}")
        sessions = data.get("sessions") or []
        team = data.get("team") or data.get("team_name")
    else:
        sessions, team = [], None

    known = [s for s in sessions if isinstance(s, dict) and s.get("address")]
    if include_offline:
        return team, known
    return team, [s for s in known if s.get("status") != "offline"]


def ask(target: str, message: str) -> str:
    """한 세션(또는 묶음 주소)에 묻고 답을 기다린다."""
    args = ["network", target, message, "--timeout", str(REASON_TIMEOUT)]
    if message.startswith("-"):  # 메시지가 옵션처럼 보이면 확실히 위치 인자로 넘긴다
        args = ["network", "--timeout", str(REASON_TIMEOUT), "--", target, message]
    return _run_cli(args, REASON_TIMEOUT + 20)


def format_who(team: str | None, sessions: list[dict]) -> str:
    if not sessions:
        return "지금 접속해 있는 Reason 세션이 없어요.\n컴퓨터에서 `reason network`를 실행해 두면 세션이 보여요."

    targets, _ = resolve_broadcast_targets(sessions)
    lines = []
    if team:
        lines.append(f"*Reason Network* · 팀 `{team}` · 세션 {len(sessions)}개")
    else:
        lines.append(f"*Reason Network* · 세션 {len(sessions)}개")
    if targets:
        lines.append(f"⭐ 표시한 {len(targets)}개가 이름 없이 말 걸었을 때 가는 기본 대상이에요.")
    lines.append("")

    for s in sessions[:40]:
        bits = [f"`{s['address']}`"]
        if s.get("agent"):
            bits.append(str(s["agent"]))
        if s.get("status"):
            bits.append(str(s["status"]))
        where = "@".join(x for x in (s.get("repo"), s.get("branch")) if x)
        if where:
            bits.append(where)
        doing = (s.get("doing") or "").strip()
        if doing:
            bits.append(f"— {doing[:60]}")
        mark = "⭐ " if str(s.get("address")) in targets else ""
        lines.append(f"{mark}• " + " · ".join(bits))

    if len(sessions) > 40:
        lines.append(f"… 그 밖에 {len(sessions) - 40}개 더 있어요.")
    return "\n".join(lines)


# ---------------------------------------------------------------- 메시지 해석

NAME = r"[A-Za-z0-9][A-Za-z0-9_.\-]*"
SESSION = rf"{NAME}/{NAME}"           # alice/api-claude
PERSON_STAR = rf"{NAME}/\*"            # alice/*
REPO = rf"{NAME}:{NAME}"               # repo:api
TARGET = rf"\*|{SESSION}|{PERSON_STAR}|{REPO}"
TARGET_RE = re.compile(rf"(?:{TARGET})")
AT_TARGET_RE = re.compile(rf"(?:{TARGET}|{NAME})")
TOKEN_RE = re.compile(r"^(\S+)\s+([\s\S]+)$")
MENTION_RE = re.compile(r"<@[A-Za-z0-9]+(?:\|[^>]*)?>")
# `<@U123|iiwlsdnjsii>/jaengpang-claude` 처럼 멘션 바로 뒤에 세션 주소가 붙는 경우
MENTION_PATH_RE = re.compile(rf"<@[A-Za-z0-9]+(?:\|([^>]*))?>\s*/({NAME})")

HELP_WORDS = {"!help", "help", "/help", "도움말", "!도움말", "?"}
WHO_WORDS = {"!who", "who", "/who", "누구", "!누구", "세션", "!세션"}
ALL_WORDS = {"all", "*", "전체", "모두", "다들"}


# --- 부르는 이름(별명) ------------------------------------------------------
# `1번`, `코드야`, `클로드:`, `@지피티,` 처럼 앞 낱말만 보고 대상 세션을 골라 준다.

VOCATIVE_SUFFIXES = ("야", "아", "요", "님")
EDGE_PUNCT_RE = re.compile(
    r"^[\s,.;:!?~…·\"'`\[\]()<>@#]+|[\s,.;:!?~…·\"'`\[\]()<>@#]+$"
)

# 슬랙에서 정한 호칭 그대로: 1번 지피티 / 2번 클로드 / 3번 코드 / 4번 코덱스 (+ 구지피티)
ALIAS_WORDS = {
    # 1번 지피티
    "1번": "gpt",
    "1번지피티": "gpt",
    "지피티": "gpt",
    "gpt": "gpt",
    # 2번 클로드 앱
    "2번": "claude",
    "2번클로드": "claude",
    "클로드": "claude",
    "claude": "claude",
    "클로드앱": "claude",
    "claude-app": "claude",
    # 3번 코드 (claude-code)
    "3번": "code",
    "3번코드": "code",
    "코드": "code",
    "클로드코드": "code",
    "claude-code": "code",
    "claudecode": "code",
    # 4번 코덱스
    "4번": "codex",
    "4번코덱스": "codex",
    "코덱스": "codex",
    "codex": "codex",
    # 예전 지피티는 이름을 붙여서 부를 때만
    "구지피티": "chatgpt",
    "챗지피티": "chatgpt",
    "chatgpt": "chatgpt",
}

# key -> (먼저 고를 세션 이름, 그 에이전트로 붙은 세션, 이름에 이 낱말이 든 세션)
# `prefer`에 적은 이름의 세션을 가장 먼저 고른다. 같은 계열 세션이 여럿 있어도
# (예: chatgpt·jaengpang-gpt·pongdang-blog …) 슬랙에서 부르던 그 세션으로 간다.
ALIAS_SPECS = {
    "gpt": {
        "label": "1번 지피티",
        "prefer": ("jaengpang-gpt",),
        "agents": ("chatgpt", "gpt"),
        "names": ("gpt", "chatgpt"),
    },
    "claude": {
        "label": "2번 클로드",
        "prefer": ("claude-app",),
        "agents": ("claude-app", "claude"),
        "names": (),
    },
    "code": {
        "label": "3번 코드",
        "prefer": ("jaengpang-claude",),
        "agents": ("claude-code",),
        "names": (),
    },
    "codex": {
        "label": "4번 코덱스",
        "prefer": (),
        "agents": ("codex",),
        "names": ("codex",),
    },
    "chatgpt": {
        "label": "구지피티",
        "prefer": ("chatgpt",),
        "agents": ("chatgpt",),
        "names": ("chatgpt",),
    },
}


def clean_alias_word(word: str) -> str:
    """`@코덱스야,` -> `코덱스`. 멘션 표시·문장부호·호격 조사(야/아/요/님)를 떼어낸다."""
    cleaned = EDGE_PUNCT_RE.sub("", (word or "").strip())
    for suffix in VOCATIVE_SUFFIXES:
        if len(cleaned) > len(suffix) and cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)]
            break
    return EDGE_PUNCT_RE.sub("", cleaned)


def parse_alias_env(raw: str) -> dict[str, str]:
    """`REASON_ALIASES="코덱스=iiwlsdnjsii/...,지피티=jaengpang-gpt"` -> {별명: 대상}."""
    aliases: dict[str, str] = {}
    for chunk in re.split(r"[,;\n]+", raw or ""):
        if not chunk.strip():
            continue
        word, _, target = chunk.partition("=")
        word, target = clean_alias_word(word), target.strip()
        if word and target:
            aliases[word.lower()] = target
    return aliases


CUSTOM_ALIASES = parse_alias_env(os.environ.get("REASON_ALIASES", ""))


def is_alias_word(word: str) -> bool:
    cleaned = clean_alias_word(word).lower()
    return bool(cleaned) and (cleaned in CUSTOM_ALIASES or cleaned in ALIAS_WORDS)


def session_name(session: dict) -> str:
    name = str(session.get("name") or "").strip()
    if not name:
        name = str(session.get("address") or "").split("/")[-1]
    return name.lower()


def is_preferred_session(session: dict, spec: dict) -> bool:
    """`prefer`에 적힌 이름의 세션인가 (이름 또는 주소 끝부분으로 비교)."""
    prefer = tuple(str(p).lower() for p in spec.get("prefer") or ())
    if not prefer:
        return False
    tail = str(session.get("address") or "").split("/")[-1].lower()
    return session_name(session) in prefer or tail in prefer


def rank_alias_sessions(key: str, sessions: list[dict]) -> list[dict]:
    """별명에 맞는 세션을 고르기 좋은 순서로 돌려준다.

    0) `prefer`에 적힌 세션(예: 1번 지피티 `jaengpang-gpt`)을 가장 먼저
    1) 그 에이전트로 붙은 세션(codex, claude-code …)
    2) 이름에 그 이름이 들어간 세션(codex, claude …)
    3) 그 안에서 이름이 짧고 단순한 세션(프로젝트 접두사가 붙은 것보다)을 먼저
    """
    spec = ALIAS_SPECS[key]
    agents = tuple(a.lower() for a in spec["agents"])
    names = tuple(n.lower() for n in spec["names"])
    ranked = []
    for session in sessions:
        if not isinstance(session, dict) or not session.get("address"):
            continue
        agent = str(session.get("agent") or "").lower()
        name = session_name(session)
        if is_preferred_session(session, spec):
            tier = 0
        elif agent in agents:
            tier = 1
        elif any(n in name for n in names):
            tier = 2
        else:
            continue
        sort_key = (tier, name.count("-"), len(name), str(session["address"]))
        ranked.append((sort_key, session))
    ranked.sort(key=lambda item: item[0])
    return [session for _, session in ranked]


def resolve_alias(
    word: str,
    live_sessions: list[dict],
    all_sessions: list[dict] | None = None,
) -> tuple[str | None, list[str], list[str]]:
    """별명 -> (보낼 주소, 접속 중인 다른 후보, 오프라인 후보).

    `prefer`에 적힌 세션(1번 지피티 `jaengpang-gpt` 등)이 지금 접속해 있으면 그 세션으로
    보낸다. 그 세션이 목록에는 있는데 접속해 있지 않으면, 같은 계열의 다른 세션으로
    대신 보내지 않고 오프라인 후보로 알려 준다. (2번 클로드와 3번 코드는 다른 에이전트라
    엉뚱한 세션에 말을 거는 것보다 안 되는 이유를 보여 주는 편이 낫다.)
    """
    cleaned = clean_alias_word(word).lower()
    if cleaned in CUSTOM_ALIASES:
        return CUSTOM_ALIASES[cleaned], [], []
    key = ALIAS_WORDS.get(cleaned)
    if not key:
        return None, [], []
    spec = ALIAS_SPECS[key]

    ranked = rank_alias_sessions(key, live_sessions)
    preferred_live = [s for s in ranked if is_preferred_session(s, spec)]
    if preferred_live:
        best = preferred_live[0]
        others = [str(s["address"]) for s in ranked if s is not best]
        return str(best["address"]), others, []

    all_ranked = rank_alias_sessions(key, all_sessions or [])
    if spec.get("prefer"):
        preferred_all = [s for s in all_ranked if is_preferred_session(s, spec)]
        if preferred_all:  # 목록에는 있는데 접속 중이 아님
            return None, [], [str(s["address"]) for s in preferred_all]

    if ranked:
        target = str(ranked[0]["address"])
        others = [str(s["address"]) for s in ranked[1:]]
        return target, others, []

    offline = [
        str(s["address"])
        for s in all_ranked
        if str(s.get("status") or "").lower() == "offline"
    ]
    return None, [], offline


def alias_label(word: str) -> str:
    cleaned = clean_alias_word(word)
    key = ALIAS_WORDS.get(cleaned.lower())
    return ALIAS_SPECS[key]["label"] if key else cleaned


# --- 기본 브로드캐스트 대상 --------------------------------------------------
# 이름 없이 말을 걸면(`<!channel>`, 그냥 메시지) 슬랙에서 부르던 1~4번 세션 중 지금
# 접속해 있는 곳에만 보낸다. 웹/앱에만 떠 있는 나머지 세션(chatgpt, jongganote-*,
# pongdang-* …)은 부르지 않는다. 그 세션들은 `@세션이름`이나 `코덱스야`처럼 이름을
# 붙이거나 `@all`·`@everyone`을 써야 한다.
BROADCAST_KEYS = ("gpt", "claude", "code", "codex")  # 1번 지피티 / 2번 클로드 / 3번 코드 / 4번 코덱스
BROADCAST_ALL_WORD = "*"


def parse_broadcast_targets(raw: str) -> list[str]:
    """`REASON_BROADCAST_TARGETS="1번,2번,iiwlsdnjsii/jaengpang-claude"` -> ["1번", "2번", "…"].

    `*` 하나만 적으면 접속한 모든 세션이 기본 대상이 된다.
    """
    return [chunk.strip() for chunk in re.split(r"[,;\n]+", raw or "") if chunk.strip()]


BROADCAST_TARGETS_ENV = parse_broadcast_targets(os.environ.get("REASON_BROADCAST_TARGETS", ""))


def address_tail(session: dict) -> str:
    return str(session.get("address") or "").split("/")[-1].lower()


def main_session(key: str, live_sessions: list[dict]) -> dict | None:
    """호칭 하나가 가리키는 주 세션.

    고정 이름(`prefer`: `jaengpang-gpt`, `claude-app`, `jaengpang-claude`)이 있는 호칭은
    그 이름의 세션만 고른다. 그래서 `pongdang-claude`처럼 같은 에이전트로 붙은 다른
    세션이 접속해 있어도 기본 브로드캐스트로 끌어들이지 않는다.
    고정 이름이 없는 4번 코덱스만 `codex` 에이전트/이름으로 찾는다.
    """
    spec = ALIAS_SPECS[key]
    names = tuple(str(p).lower() for p in spec.get("prefer") or ())
    if names:
        for session in live_sessions:
            if session_name(session) in names or address_tail(session) in names:
                return session
        return None
    ranked = rank_alias_sessions(key, live_sessions)
    return ranked[0] if ranked else None


def broadcast_label(pick: str) -> str:
    """`1번` -> `1번 지피티`, 주소/이름은 그대로."""
    cleaned = clean_alias_word(pick).lower()
    if cleaned in BROADCAST_KEYS:
        return ALIAS_SPECS[cleaned]["label"]
    key = ALIAS_WORDS.get(cleaned)
    return ALIAS_SPECS[key]["label"] if key else pick


def resolve_broadcast_pick(pick: str, live_sessions: list[dict]) -> str | None:
    """기본 대상 하나(`1번`, `코덱스`, `jaengpang-gpt`, `iiwlsdnjsii/x`) -> 접속 중인 주소.

    `gpt`/`claude` 같은 내부 키는 주 세션만 본다(같은 에이전트의 다른 세션으로 대신 가지 않는다).
    """
    cleaned = clean_alias_word(pick)
    low = cleaned.lower()
    if low in BROADCAST_KEYS:
        session = main_session(low, live_sessions)
        return str(session["address"]) if session else None
    if low in CUSTOM_ALIASES:
        want = CUSTOM_ALIASES[cleaned.lower()].lower()
        for session in live_sessions:
            if str(session.get("address") or "").lower() == want:
                return str(session["address"])
        return None
    key = ALIAS_WORDS.get(low)
    if key:
        session = main_session(key, live_sessions)
        return str(session["address"]) if session else None
    want = (pick or "").strip().lower()
    for session in live_sessions:
        if (
            str(session.get("address") or "").lower() == want
            or address_tail(session) == want
            or session_name(session) == want
        ):
            return str(session["address"])
    return None


def resolve_broadcast_targets(live_sessions: list[dict]) -> tuple[list[str], list[str]]:
    """기본 브로드캐스트 대상 -> (접속 중인 주소들, 접속하지 않은 대상 이름들)."""
    picks = list(BROADCAST_TARGETS_ENV) or list(BROADCAST_KEYS)
    targets: list[str] = []
    missing: list[str] = []
    for pick in picks:
        if pick.strip() == BROADCAST_ALL_WORD:
            for session in live_sessions:
                address = str(session.get("address") or "")
                if address and address not in targets:
                    targets.append(address)
            continue
        address = resolve_broadcast_pick(pick, live_sessions)
        if address:
            if address not in targets:
                targets.append(address)
        else:
            missing.append(broadcast_label(pick))
    return targets, missing


def broadcast_empty_hint(missing: list[str] | None = None) -> str:
    """부를 세션이 하나도 없을 때 올릴 안내 (웹/앱 세션으로 대신 보내지 않는다)."""
    lines = ["지금 부를 세션이 접속해 있지 않아 보내지 않았어요."]
    if missing:
        lines.append("접속하지 않은 대상: " + ", ".join(f"`{m}`" for m in missing[:6]))
    lines.append("`!who`로 지금 접속한 세션을 확인해 주세요.")
    lines.append("다른 세션에 보내려면 `@세션이름 메시지`처럼 이름을 붙이거나 `@all`·`@everyone`을 쓰세요.")
    return "\n".join(lines)


# 슬랙이 끼워 넣는 브로드캐스트 표시(`<!channel>` 등)는 본문에서 뗀다.
BROADCAST_TOKEN_RE = re.compile(
    r"[ \t]*<!(?:channel|here|everyone|subteam\^[^>]*)(?:\|[^>]*)?>[ \t]*"
)
# `<!everyone>`·`@everyone`·`@every`는 "접속한 모든 세션"을 뜻한다.
EVERYONE_RE = re.compile(r"<!everyone(?:\|[^>]*)?>|(?:^|\s)@every(?:one)?(?=[\s,.;:!?~…]|$)", re.IGNORECASE)


def split_everyone(text: str) -> tuple[bool, str]:
    """`<!everyone>`·`@everyone`·`@every` -> (모두에게인지, 표시를 뺀 본문)."""
    text = text or ""
    if not EVERYONE_RE.search(text):
        return False, text
    return True, EVERYONE_RE.sub("", text)


# `@channel`·`@here`를 글자로 친 경우도 같이 떼어 낸다. (슬랙은 보통 `<!channel>`로 보낸다)
CHANNEL_WORD_RE = re.compile(r"[ \t]*(?:@channel|@here)(?=[\s,.;:!?~…]|$)", re.IGNORECASE)


def strip_mentions(text: str) -> str:
    text = (text or "").replace("\u00a0", " ")
    # `<@U123|iiwlsdnjsii>/jaengpang-claude` -> `iiwlsdnjsii/jaengpang-claude`
    # 이름이 없는 멘션(`<@U123>/x`)은 `@x`로 남겨 네트워크에서 유일한 이름으로 보낸다.
    text = MENTION_PATH_RE.sub(
        lambda m: (f"{m.group(1)}/" if m.group(1) else "@") + m.group(2), text
    )
    text = BROADCAST_TOKEN_RE.sub(" ", text)
    text = CHANNEL_WORD_RE.sub("", text)
    return MENTION_RE.sub(" ", text).strip()


def split_target(body: str) -> tuple[str | None, str]:
    """`@대상 msg`, `대상: msg`, `대상 msg`, `@all msg` -> (대상, 메시지).

    맨 앞 낱말이 세션 주소(`person/session`, `alice/*`, `repo:api`, `*`) 모양일 때만
    대상을 알아듣고, 아니면 문장 전체가 메시지가 됩니다. (`Note: ...` 같은 문장 보호)
    """
    body = body.strip()
    m = TOKEN_RE.match(body)
    if not m:
        return None, body

    token, rest = m.group(1), m.group(2).strip()
    candidate: str | None = None
    if token.startswith("@"):
        candidate = token[1:]
        if candidate.endswith(":"):
            candidate = candidate[:-1]
        if candidate.lower() in ALL_WORDS:
            return "*", rest
        if not AT_TARGET_RE.fullmatch(candidate):
            return None, body
        return candidate, rest
    if token.endswith("]"):  # `<#C123|channel>` 같은 것
        return None, body
    if token.endswith(":"):
        head = token[:-1]
        if any(ch in head for ch in "/:"):
            candidate = head
    elif any(ch in token for ch in "/:"):
        candidate = token.rstrip(":")
        if not TARGET_RE.fullmatch(candidate):
            candidate = None

    if candidate and TARGET_RE.fullmatch(candidate):
        if candidate.lower() in ALL_WORDS or candidate == "*":
            return "*", rest
        return candidate, rest
    return None, body


def parse_command(text: str) -> tuple[str, str, str]:
    """(종류, 대상, 본문). 종류: help | who | alias | ask | broadcast

    broadcast의 대상은 `*`(접속한 모든 세션 — `@all`·`@everyone`)이거나 `""`(이름 없이
    그냥 쓴 메시지 — 기본 대상 1~4번)입니다.
    """
    everyone, text = split_everyone(text)
    body = strip_mentions(text)
    low = body.lower()
    if low in HELP_WORDS:
        return "help", "", ""
    if low in WHO_WORDS:
        return "who", "", ""

    # `코덱스야 수신 확인해줘` 처럼 부르는 이름으로 시작하면 그 세션에 보낸다.
    stripped = body.strip()
    if stripped and not re.search(r"\s", stripped) and is_alias_word(stripped):
        return "help", "", ""  # 이름만 쓴 경우: 도움말로 안내
    m = TOKEN_RE.match(body)
    if m:
        word = clean_alias_word(m.group(1))
        if is_alias_word(word):
            message = m.group(2).strip()
            if not message:
                return "help", "", ""
            return "alias", word, message

    target, message = split_target(body)
    if not message:
        return "help", "", ""
    if body.startswith("@") and target is None:
        return "help", "", ""
    if target == "*" or everyone:
        return "broadcast", "*", message
    if target is None:
        return "broadcast", "", message
    return "ask", target, message


# ---------------------------------------------------------------- Slack 출력


def to_slack_mrkdwn(text: str) -> str:
    """에이전트의 마크다운을 Slack mrkdwn에 가깝게 바꾼다. 코드 블록 안은 건드리지 않는다."""
    out = []
    for part in re.split(r"(```[\s\S]*?```)", text):
        if part.startswith("```"):
            out.append(part)
            continue
        part = re.sub(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)", r"<\2|\1>", part)
        part = re.sub(r"\*\*([^*\n]+)\*\*", r"*\1*", part)
        part = re.sub(r"^(#{1,6})\s*(.+)$", r"*\2*", part, flags=re.M)
        out.append(part)
    return "".join(out)


def chunks(text: str, size: int = 2800):
    text = (text or "").strip() or "(빈 답장)"
    while len(text) > size:
        cut = text.rfind("\n", 0, size)
        if cut < size // 2:
            cut = size
        yield text[:cut].rstrip()
        text = text[cut:].lstrip("\n")
    yield text


def post(client, channel: str, thread_ts: str | None, text: str) -> str | None:
    kwargs = {"channel": channel, "text": text, "mrkdwn": True, "unfurl_links": False}
    if thread_ts:
        kwargs["thread_ts"] = thread_ts
    try:
        return client.chat_postMessage(**kwargs).get("ts")
    except Exception as exc:  # noqa: BLE001 - 채널 권한 문제 등은 로그만 남기고 계속
        print(f"[bridge] Slack 전송 실패: {exc}", flush=True)
        return None


def deliver(client, channel: str, thread_ts: str | None, label: str, body: str, placeholder_ts: str | None = None) -> None:
    """답장을 코드블록/길이에 맞춰 나눠 올린다. placeholder가 있으면 그 메시지를 첫 조각으로 바꾼다."""
    parts = list(chunks(to_slack_mrkdwn(body)))
    header = f"*[{label}]*\n" if label else ""
    first = header + parts[0]

    posted = False
    if placeholder_ts:
        try:
            client.chat_update(channel=channel, ts=placeholder_ts, text=first, mrkdwn=True)
            posted = True
        except Exception as exc:  # noqa: BLE001
            print(f"[bridge] 메시지 수정 실패, 새로 올립니다: {exc}", flush=True)
    if not posted:
        post(client, channel, thread_ts, first)
    for part in parts[1:]:
        post(client, channel, thread_ts, part)


# ---------------------------------------------------------------- 실행


EXECUTOR = ThreadPoolExecutor(max_workers=MAX_WORKERS, thread_name_prefix="reason")
SEEN_LOCK = threading.Lock()
SEEN: dict[tuple[str, str], float] = {}


def already_handled(channel: str, ts: str) -> bool:
    """message 이벤트와 app_mention 이벤트가 같은 메시지에 두 번 오는 것을 막는다."""
    now = time.time()
    with SEEN_LOCK:
        for key, at in list(SEEN.items()):
            if now - at > 600:
                SEEN.pop(key, None)
        if (channel, ts) in SEEN:
            return True
        SEEN[(channel, ts)] = now
        return False


def run_ask(client, channel: str, thread_ts: str | None, target: str, message: str, placeholder_ts: str | None = None) -> None:
    try:
        answer = ask(target, message)
    except ReasonTimeout as exc:
        deliver(client, channel, thread_ts, target, f"⏱️ {exc}", placeholder_ts)
        return
    except ReasonError as exc:
        deliver(client, channel, thread_ts, target, str(exc), placeholder_ts)
        return
    except Exception as exc:  # noqa: BLE001 - 작업 스레드는 절대 조용히 죽지 않게
        deliver(client, channel, thread_ts, target, f"예상하지 못한 오류: {exc}", placeholder_ts)
        return
    deliver(client, channel, thread_ts, target, answer or "(빈 답장)", placeholder_ts)


def handle(client, event: dict, logger) -> None:
    if not event or event.get("subtype") in {"bot_message", "message_changed", "message_deleted"}:
        return
    if event.get("bot_id") or event.get("app_id"):  # 봇(우리 자신 포함)의 메시지는 무시
        return

    channel = event.get("channel") or ""
    ts = event.get("ts") or ""
    text = event.get("text") or ""
    if not text.strip() or not channel or not ts:
        return
    if SLACK_CHANNEL_ID and channel != SLACK_CHANNEL_ID:
        return
    if already_handled(channel, ts):
        return

    thread_ts = ts if REPLY_IN_THREAD else None
    kind, target, message = parse_command(text)

    if kind == "help":
        post(client, channel, thread_ts, HELP_TEXT)
        return

    if kind == "who":
        try:
            team, sessions = network_info()
        except ReasonError as exc:
            post(client, channel, thread_ts, str(exc))
            return
        post(client, channel, thread_ts, format_who(team, sessions))
        return

    if kind == "alias":
        # `코덱스야 ...` -> 지금 접속해 있는 세션 중에서 골라 보낸다
        word = target
        try:
            _, sessions = network_info(include_offline=True)
        except ReasonError as exc:
            post(
                client,
                channel,
                thread_ts,
                f"{exc}\n\n부르는 이름으로 보내려면 `!who`가 먼저 읽혀야 해요.",
            )
            return

        live = [s for s in sessions if str(s.get("status") or "").lower() != "offline"]
        address, alternates, offline = resolve_alias(word, live, sessions)
        if not address:
            lines = [
                f"`{alias_label(word)}`에 해당하는 세션이 지금 접속해 있지 않아요.",
                "`!who`로 지금 접속한 세션을 확인해 주세요.",
            ]
            if offline:
                lines.append("오프라인 후보: " + ", ".join(f"`{a}`" for a in offline[:5]))
            post(client, channel, thread_ts, "\n".join(lines))
            return

        note = ""
        if alternates:
            note = " (다른 후보: " + ", ".join(f"`{a}`" for a in alternates[:4]) + ")"
        placeholder = post(
            client,
            channel,
            thread_ts,
            f"⏳ *[{address}]* 전달했어요{note} · 답을 기다리는 중…",
        )
        EXECUTOR.submit(run_ask, client, channel, thread_ts, address, message, placeholder)
        return

    if kind == "ask":
        placeholder = post(client, channel, thread_ts, f"⏳ *[{target}]* 전달했어요 · 답을 기다리는 중…")
        EXECUTOR.submit(run_ask, client, channel, thread_ts, target, message, placeholder)
        return

    # kind == "broadcast": 이름 없이 쓴 메시지는 기본 대상(1~4번) 중 접속한 세션에만,
    # `@all`/`@everyone`은 접속한 모든 세션에 따로 묻는다.
    try:
        _, sessions = network_info(include_offline=True)
        live = [s for s in sessions if str(s.get("status") or "").lower() != "offline"]
    except ReasonError:
        live = None  # who를 못 읽으면 묶음 주소로 그냥 보낸다

    if live is None:
        if not REASON_BIN or not shutil.which(REASON_BIN):
            post(client, channel, thread_ts, INSTALL_HINT)
            return
        placeholder = post(client, channel, thread_ts, "⏳ 네트워크 전체에 전달했어요 · 답을 기다리는 중…")
        EXECUTOR.submit(run_ask, client, channel, thread_ts, "*", message, placeholder)
        return

    if target == "*":
        targets, missing = [], []
        for s in live:
            address = str(s.get("address") or "")
            if address and address not in targets:
                targets.append(address)
    else:
        targets, missing = resolve_broadcast_targets(live)

    if not targets:
        post(client, channel, thread_ts, broadcast_empty_hint(missing))
        return

    if len(targets) == 1:
        only = targets[0]
        placeholder = post(client, channel, thread_ts, f"⏳ *[{only}]* 전달했어요 · 답을 기다리는 중…")
        EXECUTOR.submit(run_ask, client, channel, thread_ts, only, message, placeholder)
        return

    listed = ", ".join(f"`{t}`" for t in targets[:8])
    if len(targets) > 8:
        listed += f" 외 {len(targets) - 8}개"
    note = ""
    if target != "*":
        skipped = len([s for s in live if str(s.get("address") or "") not in targets])
        if skipped:
            note = f" · 나머지 {skipped}개 세션은 이름을 붙여 부르면 답해요"
    post(
        client,
        channel,
        thread_ts,
        f"⏳ {len(targets)}개 세션에 전달했어요 ({listed}){note} · 답 오는 대로 올릴게요.",
    )
    for target in targets:
        EXECUTOR.submit(run_ask, client, channel, thread_ts, target, message, None)


# ---------------------------------------------------------------- 앱


def build_app(verify_token: bool = True) -> App:
    app = App(token=SLACK_BOT_TOKEN, token_verification_enabled=verify_token)

    @app.event("message")
    def on_message(event, client, logger):
        handle(client, event, logger)

    @app.event("app_mention")
    def on_mention(event, client, logger):
        handle(client, event, logger)

    return app


def main() -> int:
    missing = [
        name
        for name, value in (("SLACK_BOT_TOKEN", SLACK_BOT_TOKEN), ("SLACK_APP_TOKEN", SLACK_APP_TOKEN))
        if not value
    ]
    if missing:
        print("환경 변수가 비어 있어요: " + ", ".join(missing), flush=True)
        print(".env.example을 .env로 복사한 뒤 값을 채워 주세요.", flush=True)
        return 1
    if not SLACK_BOT_TOKEN.startswith("xoxb-"):
        print("SLACK_BOT_TOKEN은 xoxb- 로 시작하는 Bot Token이어야 해요.", flush=True)
        return 1
    if not SLACK_APP_TOKEN.startswith("xapp-"):
        print("SLACK_APP_TOKEN은 xapp- 로 시작하는 App-Level Token(connections:write)이어야 해요.", flush=True)
        return 1

    binary = shutil.which(REASON_BIN)
    print("[bridge] 시작", flush=True)
    print(f"[bridge] reason CLI: {binary or '없음 — 명령을 실행하면 안내를 올립니다'}", flush=True)
    print(f"[bridge] 채널 제한: {SLACK_CHANNEL_ID or '없음 (초대된 모든 채널)'}", flush=True)
    print(f"[bridge] 답 대기: {REASON_TIMEOUT}초 · 동시 작업 {MAX_WORKERS}", flush=True)

    try:
        app = build_app()
    except Exception as exc:  # noqa: BLE001 - auth.test 실패
        print("[bridge] Slack Bot Token을 확인하지 못했어요. xoxb- 토큰을 다시 복사해 주세요.", flush=True)
        print(f"  {exc}", flush=True)
        return 1
    handler = SocketModeHandler(app, SLACK_APP_TOKEN)
    try:
        handler.start()
    except KeyboardInterrupt:
        print("\n[bridge] 종료", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[bridge] Socket Mode 연결이 끊겼어요: {exc}", flush=True)
        print("[bridge] SLACK_APP_TOKEN(xapp-)과 connections:write 권한을 확인해 주세요.", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
