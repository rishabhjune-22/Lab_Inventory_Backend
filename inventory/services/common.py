from ..models import Event


def log(action, user, component, quantity, missing=0, details='', student_roll='', recipient=None):
    return Event.objects.create(
        action=action, staff=user, component=component, quantity=quantity,
        missing=missing, details=details,
        student_roll=student_roll, recipient=recipient,
    )
