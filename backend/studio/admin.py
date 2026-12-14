from django.contrib import admin

from .models import Character, CharacterImage, Project, Scene


class CharacterImageInline(admin.TabularInline):
    model = CharacterImage
    extra = 0


@admin.register(Character)
class CharacterAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "is_global", "created_at")
    list_filter = ("is_global",)
    inlines = [CharacterImageInline]


class SceneInline(admin.TabularInline):
    model = Scene
    extra = 0
    fields = ("order", "title", "status", "duration")
    show_change_link = True


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("title", "owner", "status", "final_status", "updated_at")
    list_filter = ("status",)
    inlines = [SceneInline]


@admin.register(Scene)
class SceneAdmin(admin.ModelAdmin):
    list_display = ("project", "order", "title", "status", "cost")
    list_filter = ("status",)
