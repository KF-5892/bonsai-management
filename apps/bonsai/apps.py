from django.apps import AppConfig


class BonsaiConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.bonsai"
    label = "bonsai"
    verbose_name = "盆栽・品種"

    def ready(self) -> None:
        from apps.common.files import delete_files_with_rows

        from . import models

        for model in (
            models.BonsaiMedia,
            models.BonsaiSpecies,
        ):
            delete_files_with_rows(model)
