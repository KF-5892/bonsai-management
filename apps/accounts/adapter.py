"""django-allauth の動作をこのアプリに合わせるアダプター。"""

from __future__ import annotations

from allauth.account.adapter import DefaultAccountAdapter


class AccountAdapter(DefaultAccountAdapter):
    def get_reset_password_from_key_url(self, key: str) -> str:
        """パスワード再設定のリンクを作る。

        ``key`` は「ユーザー ID-期限-署名」。allauth の URL は最初の ``-`` までを ID と読むため、
        ID（UUID）の ``-`` を抜いて渡す。``PasswordResetTokenForm`` で元に戻す。
        """
        user_id, *token = key.rsplit("-", 2)
        return super().get_reset_password_from_key_url("-".join([user_id.replace("-", ""), *token]))
