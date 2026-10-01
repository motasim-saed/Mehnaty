from django import forms
from django.contrib.auth.forms import UserCreationForm

from .models import ShopProfile, User, WorkerProfile


class WorkerRegisterForm(UserCreationForm):
    profession = forms.CharField(max_length=100, label="المهنة")
    experience_years = forms.IntegerField(min_value=0, initial=0, label="سنوات الخبرة")
    phone = forms.CharField(max_length=20, required=False, label="رقم الهاتف")
    city = forms.CharField(max_length=100, required=False, label="المدينة")
    bio = forms.CharField(widget=forms.Textarea, required=False, label="نبذة تعريفية")

    class Meta:
        model = User
        fields = ("username", "email", "phone", "city", "password1", "password2")


class ShopRegisterForm(UserCreationForm):
    shop_name = forms.CharField(max_length=150, label="اسم المحل")
    activity_type = forms.CharField(max_length=150, label="نوع النشاط التجاري")
    phone = forms.CharField(max_length=20, required=False, label="رقم الهاتف")
    city = forms.CharField(max_length=100, required=False, label="المدينة")
    address = forms.CharField(max_length=255, required=False, label="العنوان")
    description = forms.CharField(widget=forms.Textarea, required=False, label="وصف المحل")

    class Meta:
        model = User
        fields = ("username", "email", "phone", "city", "password1", "password2")
