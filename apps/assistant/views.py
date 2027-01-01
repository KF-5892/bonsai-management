"""AI 相談のビュー。

やり取りと下書きはログインのセッションに置く（専用の表は作らない）。
鍵を設定していない環境と、利用を許可していない人には、どの URL も 404 になる。
外部送信に同意するまでは、どの画面も同意の画面へ案内する。
"""

from __future__ import annotations

from importlib import import_module
from typing import Any
from uuid import uuid4

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View

from .services.access import can_use, give_consent, has_consented, withdraw_consent
from .services.chat import ask
from .services.drafts import DraftError, save_draft
from .services.limits import neurons, question_slot, remaining_questions
from .services.llm import AssistantError, is_enabled
from .services.passages import Passage

SESSION_KEY = "assistant_chat"
MAX_QUESTION_LENGTH = 500
MAX_STORED = 40  # 画面に残す発言の数
MAX_HISTORY = 10  # AI に送る過去の発言の数

EXAMPLES = [
    "今月やることを教えて",
    "最後に肥料をあげたのはいつ？",
    "全部の盆栽に水やりをしたので記録して",
]

FREE_NEURONS = 10_000  # Cloudflare の 1 日の無料枠


class AssistantMixin(LoginRequiredMixin):
    needs_consent = True

    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        if not is_enabled():
            raise Http404
        if request.user.is_authenticated:
            if not can_use(request.user):
                raise Http404
            if self.needs_consent and not has_consented(request.user):
                return redirect("assistant:consent")
        return super().dispatch(request, *args, **kwargs)


def _reload_entries(request: HttpRequest) -> list[dict[str, Any]]:
    """保存済みの最新のやり取りを読み直す。

    AI の返事を待つあいだに別の画面で「記録する」が押されていると、最初に読んだ内容で
    上書きすることになり、記録済みの下書きが未記録に戻ってしまう。
    """
    store = import_module(settings.SESSION_ENGINE).SessionStore(request.session.session_key)
    return store.get(SESSION_KEY, [])


def _history(entries: list[dict[str, Any]]) -> list[dict[str, str]]:
    """AI に送る過去の発言。出した資料は題名と見出しだけを添える（本文は必要なら調べ直す）。"""
    history = []
    for entry in entries[-MAX_HISTORY:]:
        shown = [
            f"{source['title']}（{'、'.join(item['heading'] for item in source['items'])}）"
            for source in entry.get("sources", [])
        ]
        history.append({"role": entry["role"], "content": "\n".join([entry["text"], *shown])})
    return history


def _by_source(passages: list[Passage]) -> list[dict[str, Any]]:
    """段落を資料ごとにまとめ、同じ見出しが続くときは 1 回だけ出す。"""
    sources: dict[str, dict[str, Any]] = {}
    for passage in passages:
        source = sources.setdefault(
            passage.url, {"title": passage.source, "url": passage.url, "items": []}
        )
        items = source["items"]
        if items and items[-1]["heading"] == passage.heading:
            items[-1]["text"] += f"\n{passage.text}"
        else:
            items.append({"heading": passage.heading, "text": passage.text})
    return list(sources.values())


def _draft_note(entries: list[dict[str, Any]]) -> str:
    """直近の下書きの内容と状態。「さっきのを直して」に答えられるよう AI に伝える。"""
    states = {"open": "未保存", "saved": "保存済み", "discarded": "取り消し済み"}
    for entry in reversed(entries[-MAX_HISTORY:]):
        if draft := entry.get("draft"):
            rows = "、".join(f"{label}={value}" for label, value in draft["rows"])
            return f"{states[draft['state']]}: {rows}"
    return ""


def _to_latest() -> HttpResponse:
    return redirect(reverse("assistant:chat") + "#latest")


class ChatView(AssistantMixin, View):
    def get(self, request: HttpRequest) -> HttpResponse:
        return self._page(request)

    def post(self, request: HttpRequest) -> HttpResponse:
        question = request.POST.get("question", "").strip()
        if not question:
            return redirect("assistant:chat")
        if len(question) > MAX_QUESTION_LENGTH:
            return self._page(
                request,
                question=question,
                error=f"質問は {MAX_QUESTION_LENGTH} 文字以内で入力してください。",
            )
        try:
            past = request.session.get(SESSION_KEY, [])
            with question_slot(request.user) as usage:
                answer = ask(
                    request.user,
                    _history(past),
                    question,
                    draft_note=_draft_note(past),
                    usage=usage,
                )
        except AssistantError as error:
            return self._page(request, question=question, error=str(error))

        entry: dict[str, Any] = {"role": "assistant", "text": answer.text}
        if answer.passages:
            entry["sources"] = _by_source(answer.passages)
        if answer.draft:
            entry["draft"] = {**answer.draft, "id": uuid4().hex, "state": "open"}
        if settings.DEBUG:
            used = neurons(usage.input_tokens, usage.output_tokens)
            entry["usage"] = (
                f"入力 {usage.input_tokens:,} / 出力 {usage.output_tokens:,} トークン"
                f"（1 日の無料枠の約 {used / FREE_NEURONS:.1%}）"
            )
        entries = _reload_entries(request)
        if answer.draft:
            # 直した下書きが出たら、前の下書きは確定できないようにする（二重の記録を防ぐ）
            for old in entries:
                if old.get("draft", {}).get("state") == "open":
                    old["draft"]["state"] = "discarded"
        entries += [{"role": "user", "text": question}, entry]
        request.session[SESSION_KEY] = entries[-MAX_STORED:]
        return _to_latest()

    def _page(self, request: HttpRequest, *, question: str = "", error: str = "") -> HttpResponse:
        return render(
            request,
            "assistant/chat.html",
            {
                "entries": request.session.get(SESSION_KEY, []),
                "question": question,
                "error": error,
                "examples": EXAMPLES,
                "max_length": MAX_QUESTION_LENGTH,
                "remaining": remaining_questions(request.user),
            },
        )


class DraftView(AssistantMixin, View):
    """下書きを記録する（``action=save``）か、取り消す（``action=discard``）。"""

    def post(self, request: HttpRequest, draft_id: str) -> HttpResponse:
        entries = _reload_entries(request)
        draft = next(
            (entry["draft"] for entry in entries if entry.get("draft", {}).get("id") == draft_id),
            None,
        )
        if draft is None or draft["state"] != "open":
            messages.info(request, "この下書きは処理済みか、残っていません。")
            return redirect("assistant:chat")
        if request.POST.get("action") == "discard":
            draft["state"] = "discarded"
        else:
            try:
                logs = save_draft(
                    request.user, draft, complete_todos=request.POST.get("complete_todos") == "on"
                )
            except DraftError as error:
                messages.error(request, f"記録できませんでした。{error}")
                return redirect("assistant:chat")
            draft["state"] = "saved"
            draft["logs"] = [[str(log.pk), log.bonsai.name] for log in logs]
            messages.success(request, f"{len(logs)} 件の作業ログを記録しました。")
        request.session[SESSION_KEY] = entries
        return _to_latest()


class ClearView(AssistantMixin, View):
    def post(self, request: HttpRequest) -> HttpResponse:
        request.session.pop(SESSION_KEY, None)
        return redirect("assistant:chat")


class ConsentView(AssistantMixin, View):
    """外部送信の説明と同意（``action=agree``）、同意の取り消し（``action=withdraw``）。"""

    needs_consent = False

    def get(self, request: HttpRequest) -> HttpResponse:
        return render(request, "assistant/consent.html", {"consented": has_consented(request.user)})

    def post(self, request: HttpRequest) -> HttpResponse:
        action = request.POST.get("action")
        if action == "agree":
            give_consent(request.user)
            return redirect("assistant:chat")
        if action == "withdraw":
            withdraw_consent(request.user)
            request.session.pop(SESSION_KEY, None)
            messages.success(request, "同意を取り消し、この端末の会話を消しました。")
        return redirect("assistant:consent")
