from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Review(models.Model):
    """تقييم متبادل بعد اكتمال العمل - لبناء الثقة"""

    from_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="given_reviews"
    )
    to_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="received_reviews"
    )
    job = models.ForeignKey("jobs.Job", on_delete=models.CASCADE, related_name="reviews", null=True, blank=True)
    rating = models.PositiveSmallIntegerField(
        verbose_name="التقييم (1-5)",
        validators=[MinValueValidator(1), MaxValueValidator(5)],
    )
    comment = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["from_user", "to_user"], name="unique_review_per_pair"),
        ]

    def __str__(self):
        return f"{self.from_user} -> {self.to_user} ({self.rating})"
