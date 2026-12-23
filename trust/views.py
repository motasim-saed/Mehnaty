from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404, redirect, render

from .forms import ReviewForm
from .models import Review
from .services import find_relationship

User = get_user_model()


@login_required
def rate_user(request, username):
    target = get_object_or_404(User, username=username)
    if target == request.user or not request.user.is_verified():
        return redirect("accounts:profile_detail", username=username)
    relationship = find_relationship(request.user, target)
    if relationship is None:
        messages.error(request, "التقييم متاح فقط لمن بينك وبينه تعامل موثّق.")
        return redirect("accounts:profile_detail", username=username)
    review = Review.objects.filter(from_user=request.user, to_user=target).first()
    if request.method == "POST":
        form = ReviewForm(request.POST, instance=review)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.from_user, obj.to_user = request.user, target
            if relationship is not True:
                obj.job = relationship
            obj.save()
            messages.success(request, "تم حفظ تقييمك.")
            return redirect("accounts:profile_detail", username=username)
    else:
        form = ReviewForm(instance=review)
    return render(request, "trust/rate_user.html", {"form": form, "target": target, "review": review})
