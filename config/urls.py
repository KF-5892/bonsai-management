"""URL configuration."""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from apps.common.views import GlobalSearchView, healthz

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("allauth.urls")),
    path("settings/", include("apps.accounts.urls")),
    path("search/", GlobalSearchView.as_view(), name="search"),
    path("healthz/", healthz, name="healthz"),
    path("", include("apps.bonsai.urls")),
    path("schedules/", include("apps.schedules.urls")),
    path("logs/", include("apps.logs.urls")),
    path("articles/", include("apps.articles.urls")),
    path("assistant/", include("apps.assistant.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
