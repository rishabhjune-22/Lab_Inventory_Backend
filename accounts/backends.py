from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q
from inventory.validators import INSTITUTE_EMAIL_DOMAIN


def build_identifier_query(identifier):
    # Match exact username/email, and also <id>@iitbhilai.ac.in when no '@' is given.
    q = Q(username__iexact=identifier) | Q(email__iexact=identifier)
    if identifier and '@' not in identifier:
        full_email = f'{identifier}@{INSTITUTE_EMAIL_DOMAIN}'
        q |= Q(username__iexact=full_email) | Q(email__iexact=full_email)
    return q


class EmailOrUsernameBackend(ModelBackend):
    # Allow login with username (e.g. abhigyats) or full email (e.g. abhigyats@iitbhilai.ac.in).

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None or password is None:
            return None
        identifier = username.strip()
        User = get_user_model()
        matches = list(User.objects.filter(build_identifier_query(identifier))[:2]) if identifier else []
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
