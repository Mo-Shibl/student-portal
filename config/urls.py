"""
URL configuration for config project.

The portal pages live in the ``main`` app; Django's built-in admin site is
kept under ``/admin/`` and is separate from the portal's own administrator
role (``/administrator/...``).
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("main.urls")),
]

if settings.DEBUG:
    # Development only: serve uploaded profile pictures.
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
