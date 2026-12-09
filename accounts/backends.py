from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q


class EmailOrUsernameBackend(ModelBackend):
    """Preserve legacy usernames while allowing approved staff and requesters to use email."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None or password is None:
            return None
        identifier = username.strip()
        User = get_user_model()
        matches = list(User.objects.filter(Q(username__iexact=identifier) | Q(email__iexact=identifier))[:2]) if identifier else []
        if len(matches) == 1:
            user = matches[0]
            if user.check_password(password) and self.user_can_authenticate(user):
                return user
        else:
            # Keep password hashing work for unknown or ambiguous identifiers.
            User().set_password(password)
        return None

    def user_can_authenticate(self, user):
        if not super().user_can_authenticate(user):
            return False
        profile = getattr(user, 'staff_profile', None)
        return profile is None or profile.status == 'approved'
