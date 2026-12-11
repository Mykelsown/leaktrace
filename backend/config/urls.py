from django.contrib import admin
from django.urls import path

from core import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/config", views.config),
    path("api/datasets", views.list_datasets),
    path("api/datasets/upload", views.upload_dataset),
    path("api/licenses", views.list_licenses),
    path("api/licenses/<int:license_id>/download-message", views.download_message),
    path("api/licenses/<int:license_id>/download", views.download),
    path("api/leaks", views.list_leaks),
    path("api/leaks/detect", views.detect_leak),
    path("api/activity", views.activity),
    path("api/reconcile", views.reconcile),
]
