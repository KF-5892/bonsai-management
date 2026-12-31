"""盆栽アプリの Django Admin 登録。"""

from __future__ import annotations

from django.contrib import admin
from django.db import models
from django.forms import Textarea

from .models import (
    BonsaiMedia,
    BonsaiPlant,
    BonsaiSpecies,
    BonsaiTag,
    SpeciesTask,
    SpeciesViewingSeason,
    Tag,
)


class SpeciesTaskInline(admin.TabularInline):
    model = SpeciesTask
    extra = 0
    formfield_overrides = {models.TextField: {"widget": Textarea(attrs={"rows": 2, "cols": 50})}}


class SpeciesViewingSeasonInline(admin.StackedInline):
    model = SpeciesViewingSeason
    extra = 0
    # 項目が多く、表の形では説明が画面の外に出るため、縦に並べる
    fields = (
        ("kind", "shift"),
        ("start_month", "start_period", "end_month", "end_period"),
        "description",
    )
    formfield_overrides = {models.TextField: {"widget": Textarea(attrs={"rows": 2, "cols": 50})}}


@admin.register(BonsaiSpecies)
class BonsaiSpeciesAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "category", "scientific_name", "updated_at")
    list_filter = ("category",)
    search_fields = ("name", "slug", "scientific_name")
    prepopulated_fields = {"slug": ("name",)}
    ordering = ("name",)
    inlines = [SpeciesTaskInline, SpeciesViewingSeasonInline]


class BonsaiTagInline(admin.TabularInline):
    model = BonsaiTag
    extra = 0
    autocomplete_fields = ("tag",)


class BonsaiMediaInline(admin.TabularInline):
    model = BonsaiMedia
    extra = 0
    fields = ("image_original", "caption", "taken_at", "created_at")
    readonly_fields = ("created_at",)


@admin.register(BonsaiPlant)
class BonsaiPlantAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "species", "health_status", "acquired_at", "created_at")
    list_filter = ("health_status", "species__category")
    search_fields = ("name", "user__email", "species__name")
    autocomplete_fields = ("species", "cover_media")
    date_hierarchy = "created_at"
    inlines = [BonsaiTagInline, BonsaiMediaInline]


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "color", "created_at")
    search_fields = ("name", "user__email")
    list_filter = ("user",)


@admin.register(BonsaiMedia)
class BonsaiMediaAdmin(admin.ModelAdmin):
    list_display = ("bonsai", "caption", "taken_at", "created_at")
    search_fields = ("bonsai__name", "caption")
    autocomplete_fields = ("bonsai",)
    date_hierarchy = "created_at"
    readonly_fields = ("image_medium", "image_thumbnail", "created_at")
