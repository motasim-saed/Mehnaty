from django import forms

from .models import Application, Job


class JobForm(forms.ModelForm):
    class Meta:
        model = Job
        fields = [
            "title",
            "description",
            "profession_required",
            "city",
            "salary_offer",
        ]
        labels = {
            "title": "عنوان الوظيفة",
            "description": "وصف العمل المطلوب",
            "profession_required": "المهنة المطلوبة",
            "city": "المدينة",
            "salary_offer": "الأجر المعروض",
        }


class ApplicationForm(forms.ModelForm):
    class Meta:
        model = Application
        fields = ["message"]
        labels = {"message": "رسالة التقديم"}
        widgets = {"message": forms.Textarea(attrs={"rows": 3})}
