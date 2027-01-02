"""アプリ横断のビュー用ミックスイン。"""

from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponseRedirect
from django.shortcuts import resolve_url
from django.utils.http import url_has_allowed_host_and_scheme


class PostLoginRequiredMixin(LoginRequiredMixin):
    """POST 専用ビュー用のログイン必須ミックスイン。

    ``LoginRequiredMixin`` はログイン後に元の URL を GET で開くため、POST 専用の
    ビューでは 405 になる。代わりに、操作していた画面（同一サイト内の POST の
    ``next``、無ければホーム）へ戻し、もう一度操作するよう知らせる。
    """

    def handle_no_permission(self) -> HttpResponseRedirect:
        request = self.request  # type: ignore[attr-defined]
        if request.user.is_authenticated:
            return super().handle_no_permission()

        next_url = request.POST.get("next", "")
        if not url_has_allowed_host_and_scheme(
            next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
        ):
            next_url = resolve_url(settings.LOGIN_REDIRECT_URL)
        messages.info(request, "ログインし直してから、もう一度操作してください。")
        return redirect_to_login(next_url, self.get_login_url(), self.get_redirect_field_name())
