from django.apps import AppConfig


class ArticlesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.articles"
    label = "articles"
    verbose_name = "お役立ち記事"

    def ready(self) -> None:
        from apps.common.files import delete_files_with_rows

        from . import models

        for model in (models.HelpArticle,):
            delete_files_with_rows(model)
