from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("characters", views.CharacterViewSet, basename="character")
router.register("projects", views.ProjectViewSet, basename="project")
router.register("scenes", views.SceneViewSet, basename="scene")

urlpatterns = [
    path("health/", views.HealthView.as_view()),
    path("auth/register/", views.RegisterView.as_view()),
    path("auth/login/", views.LoginView.as_view()),
    path("auth/logout/", views.LogoutView.as_view()),
    path("auth/me/", views.MeView.as_view()),
    path("models/text/", views.ModelCatalogView.as_view(kind="text")),
    path("models/video/", views.ModelCatalogView.as_view(kind="video")),
    *router.urls,
]
