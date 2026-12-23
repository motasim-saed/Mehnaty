from django.db.models import Q
from jobs.models import Application, DirectJobSeekRequest


def find_relationship(rater, target):
    app = (
        Application.objects.filter(
            worker=rater, job__shop_owner=target, status=Application.Status.ACCEPTED
        ).select_related("job").first()
    ) or (
        Application.objects.filter(
            worker=target, job__shop_owner=rater, status=Application.Status.ACCEPTED
        ).select_related("job").first()
    )
    if app:
        return app.job
    hired = (
        DirectJobSeekRequest.objects.filter(
            user=rater, status=DirectJobSeekRequest.Status.HIRED
        ).filter(Q(target_shop__user=target) | Q(target_institution__user=target)).exists()
    ) or (
        DirectJobSeekRequest.objects.filter(
            user=target, status=DirectJobSeekRequest.Status.HIRED
        ).filter(Q(target_shop__user=rater) | Q(target_institution__user=rater)).exists()
    )
    return True if hired else None

