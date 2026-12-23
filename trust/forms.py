from django import forms
from .models import Review


class ReviewForm(forms.ModelForm):
    class Meta:
        model = Review
        fields = ["rating", "comment"]
        widgets = {
            "rating": forms.RadioSelect(choices=[(i, "★" * i) for i in range(1, 6)]),
            "comment": forms.TextInput(attrs={"maxlength": 20, "placeholder": "٢٠ حرفاً كحد أقصى"}),
        }

