"""URLs for the public schema (the platform portal host) — admin only (2026-12-12)."""
from django.contrib import admin
from django.urls import path

urlpatterns = [path('admin/', admin.site.urls)]
