"""AI モデルの呼び出し（Cloudflare Workers AI の OpenAI 互換 API）。

提供元に依存するのはこのファイルだけ。別の提供元へ替えるときは、``ChatModel`` と
同じ ``complete`` を持つクラスを作り、``get_chat_model`` で返す。
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from django.conf import settings

logger = logging.getLogger(__name__)

MAX_OUTPUT_TOKENS = 1500

# https://developers.cloudflare.com/workers-ai/platform/errors/
DAILY_LIMIT_CODE = 3036


class AssistantError(Exception):
    """画面にそのまま出せる文言を持つエラー。"""


class DailyLimitReached(AssistantError):
    def __init__(self) -> None:
        super().__init__(
            "本日の受付は終了しました。AI の無料枠を使い切りました（毎朝 9 時に戻ります）。"
        )


@dataclass(slots=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # モデルが書いた JSON 文字列。壊れていることもある


@dataclass(slots=True)
class Reply:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(slots=True)
class Usage:
    """質問 1 回分の消費量。1 問で AI を何度も呼ぶため、返事のたびに足す。"""

    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, reply: Reply) -> None:
        self.input_tokens += reply.input_tokens
        self.output_tokens += reply.output_tokens


class ChatModel(Protocol):
    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        timeout: float,
        must_call: bool = False,
        thinking: bool | None = None,
    ) -> Reply: ...


def is_enabled() -> bool:
    """接続先と鍵の両方が設定されているときだけ使える。"""
    return bool(settings.AI_CHAT_BASE_URL and settings.AI_CHAT_API_TOKEN)


def get_chat_model() -> ChatModel:
    return CloudflareChatModel(
        base_url=settings.AI_CHAT_BASE_URL,
        token=settings.AI_CHAT_API_TOKEN,
        model=settings.AI_CHAT_MODEL,
        thinking=settings.AI_CHAT_THINKING,
    )


class CloudflareChatModel:
    def __init__(self, *, base_url: str, token: str, model: str, thinking: bool) -> None:
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.token = token
        self.model = model
        self.thinking = thinking

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        timeout: float,
        must_call: bool = False,
        thinking: bool | None = None,
    ) -> Reply:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_completion_tokens": MAX_OUTPUT_TOKENS,
            "temperature": 0.3,
            "chat_template_kwargs": {
                "enable_thinking": self.thinking if thinking is None else thinking
            },
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "required" if must_call else "auto"
        request = Request(  # noqa: S310 - 接続先は設定で固定
            self.url,
            data=json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urlopen(request, timeout=timeout) as response:  # noqa: S310
                payload = json.load(response)
        except HTTPError as error:
            raise _http_error(error) from error
        except (OSError, ValueError) as error:  # 接続失敗・時間切れ・JSON でない応答
            logger.warning("AI への接続に失敗: %s", type(error).__name__)
            raise AssistantError(
                "AI から返事がありませんでした。少し待ってからもう一度お試しください。"
            ) from error
        return parse_reply(payload)


def _http_error(error: HTTPError) -> AssistantError:
    detail = error.read(2000).decode("utf-8", "replace")
    logger.warning("AI がエラーを返した: status=%s body=%s", error.code, detail)
    if error.code == 429:
        if str(DAILY_LIMIT_CODE) in detail or "daily free allocation" in detail:
            return DailyLimitReached()
        return AssistantError("AI が混み合っています。少し待ってからもう一度お試しください。")
    if error.code in (401, 403):
        return AssistantError("AI の接続設定（アカウント ID・トークン）を確認してください。")
    return AssistantError("AI でエラーが起きました。少し待ってからもう一度お試しください。")


def parse_reply(payload: Any) -> Reply:
    """応答を読み取る。Cloudflare 独自の ``{"result": ...}`` で包まれていても受け付ける。"""
    try:
        if "choices" not in payload and "result" in payload:
            payload = payload["result"]
        message = payload["choices"][0]["message"]
        calls = [
            ToolCall(
                id=call.get("id") or f"call_{index}",
                name=call["function"]["name"],
                arguments=_as_json_text(call["function"].get("arguments")),
            )
            for index, call in enumerate(message.get("tool_calls") or [])
        ]
        usage = payload.get("usage") or {}
        return Reply(
            text=_strip_thinking(message.get("content") or ""),
            tool_calls=calls,
            input_tokens=usage.get("prompt_tokens") or 0,
            output_tokens=usage.get("completion_tokens") or 0,
        )
    except (KeyError, IndexError, TypeError, AttributeError) as error:
        logger.warning("AI の応答の形が想定と違う: %s", type(error).__name__)
        raise AssistantError("AI の返事を読み取れませんでした。もう一度お試しください。") from error


def _as_json_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value or {}, ensure_ascii=False)


def _strip_thinking(text: str) -> str:
    """考えている途中の文章が本文に混ざったときは取り除く。"""
    return re.sub(r"^.*?</think>", "", text, flags=re.DOTALL).strip()
