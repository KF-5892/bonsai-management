from django.apps import AppConfig


class LogsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.logs"
    label = "logs"
    verbose_name = "作業ログ"

    def ready(self) -> None:
        from apps.common.files import delete_files_with_rows

        from . import models

        for model in (models.CareLog,):
            delete_files_with_rows(model)
