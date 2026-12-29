from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from inventory.models import Department
from .services import review_signup, submit_signup


class StaffLoginApprovalTests(TestCase):
    password = 'Staff-test-password-2026'

    @classmethod
    def setUpTestData(cls):
        department = Department.objects.create(name='Login test lab', code='LOGIN')
        cls.profile = submit_signup('Pending Staff', 'pending@iitbhilai.ac.in', department, 'Assistant', cls.password)
        cls.admin = get_user_model().objects.create_superuser('approval-admin', password=cls.password)

    def login_attempt(self, identifier=None, password=None):
        return self.client.post(reverse('login'), {
            'username': identifier or self.profile.email,
            'password': password or self.password,
        })

    def test_pending_staff_sees_explicit_approval_error_without_session(self):
        response = self.login_attempt()
        self.assertContains(response, 'Your staff account is not approved yet.')
        self.assertEqual(response.context['form'].errors.as_data()['__all__'][0].code, 'staff_not_approved')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_pending_staff_can_use_case_insensitive_email_or_username(self):
        user = self.profile.user
        user.username = 'LabAssistant'
        user.save(update_fields=['username'])
        for identifier in (' PENDING@IITBHILAI.AC.IN ', 'labassistant'):
            with self.subTest(identifier=identifier):
                self.assertContains(self.login_attempt(identifier), 'Your staff account is not approved yet.')

    def test_wrong_password_or_unknown_user_shows_only_invalid_credentials(self):
        for identifier in (self.profile.email, 'unknown@iitbhilai.ac.in'):
            with self.subTest(identifier=identifier):
                response = self.login_attempt(identifier, 'incorrect-password')
                self.assertContains(response, 'Check your email / username and password.')
                self.assertNotContains(response, 'Your staff account is not approved')
                self.assertNotIn('_auth_user_id', self.client.session)

    def test_rejected_staff_gets_specific_message(self):
        review_signup(self.admin, self.profile.pk, 'reject')
        response = self.login_attempt()
        self.assertContains(response, 'Your staff account is not approved. Your application was rejected.')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_pending_staff_still_blocked_if_account_flags_enabled(self):
        user = self.profile.user
        user.is_active = user.is_staff = True
        user.save(update_fields=['is_active', 'is_staff'])
        self.assertContains(self.login_attempt(), 'Your staff account is not approved yet.')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_staff_can_sign_in_after_approval(self):
        review_signup(self.admin, self.profile.pk, 'approve')
        self.assertRedirects(self.login_attempt(), reverse('inventory'))
        self.assertEqual(int(self.client.session['_auth_user_id']), self.profile.user_id)
