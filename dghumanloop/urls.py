from django.urls import path

from . import views

app_name = "dghumanloop"

urlpatterns = [
    path("runs/<uuid:run_id>/", views.run_detail, name="run-detail"),
]
