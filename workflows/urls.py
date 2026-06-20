from django.urls import path

from . import views

app_name = "workflows"

urlpatterns = [
    path("", views.index, name="index"),
    path("admin-user-stats/start/", views.start_admin_user_stats, name="admin-user-stats-start"),
    path("admin-user-stats/complete/", views.complete_admin_user_stats, name="admin-user-stats-complete"),
    path("admin-user-stats/results/<int:stats_id>/", views.admin_user_stats_result, name="admin-user-stats-result"),
]
