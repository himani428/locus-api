from django.urls import path

from . import views as v

urlpatterns = [
    path("auth/login/", v.LoginView.as_view()),
    path("auth/logout/", v.LogoutView.as_view()),
    path("auth/me/", v.MeView.as_view()),
    path("warehouse/", v.WarehouseView.as_view()),
    path("pallets/", v.PalletListView.as_view()),
    path("pallets/load/", v.LoadView.as_view()),
    path("pallets/<int:pk>/", v.PalletDetailView.as_view()),
    path("locations/<str:code>/unload/", v.UnloadView.as_view()),
    path("activity/", v.ActivityView.as_view()),
    path("shuttle/", v.ShuttleView.as_view()),
    path("dashboard/", v.DashboardView.as_view()),
    path("users/", v.UserListView.as_view()),
    path("users/<int:pk>/", v.UserDetailView.as_view()),
    path("users/<int:pk>/reset-password/", v.UserPasswordView.as_view()),
]
