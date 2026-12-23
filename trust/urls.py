from django.urls import path
from . import views

urlpatterns = [path("u/<str:username>/rate/", views.rate_user, name="rate_user")]

