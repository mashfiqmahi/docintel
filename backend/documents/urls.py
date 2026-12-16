from django.urls import path
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register("documents", views.DocumentViewSet, basename="document")
urlpatterns = [
    path("auth/register/", views.register), path("auth/login/", views.login),
    path("search/", views.search), path("metrics/", views.metrics),
] + router.urls