from unittest.mock import patch
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError
from django.test import Client, TestCase
from django.urls import reverse
from inventory.models import Department
from inventory.services import save_catalog
from .models import StaffProfile
from .services import review_signup, submit_signup


class StaffAccountTests(TestCase):
    def setUp(self):
        self.User = get_user_model()
        self.admin = self.User.objects.create_superuser('superadmin', 'admin@example.test', 'admin-test-pass-7264')
        self.department = Department.objects.create(name='Computer Science & Engineering', code='CSE')
        self.password = 'Staff-test-password-8731'

    def signup_data(self, **overrides):
        data = {
            'full_name': 'Lab Assistant', 'email': 'assistant@iitbhilai.ac.in',
            'department': self.department.pk, 'designation': 'Junior Technical Assistant',
            'password1': self.password, 'password2': self.password,
        }
        return {**data, **overrides}

    def pending_profile(self):
        return submit_signup('Lab Assistant', 'assistant@iitbhilai.ac.in', self.department, 'Junior Technical Assistant', self.password)

    def test_signup_approval_and_email_signin(self):
        response = self.client.get(reverse('signup'))
        for label in ['Full name', 'Email', 'Department', 'Designation', 'Password', 'Confirm password']:
            self.assertContains(response, label)
        self.assertContains(response, 'Computer Science &amp; Engineering')
        # Submitted role flags cannot bypass approval or create a superadmin.
        data = self.signup_data(email='Assistant@IITBhilai.Ac.In', is_active='true', is_staff='true', is_superuser='true')
        self.assertRedirects(self.client.post(reverse('signup'), data), reverse('signup_done'))
        profile = StaffProfile.objects.select_related('user').get()
        user = profile.user
        self.assertEqual((profile.full_name, profile.designation, profile.department), ('Lab Assistant', 'Junior Technical Assistant', self.department))
        self.assertEqual((profile.email, user.email), ('assistant@iitbhilai.ac.in', 'assistant@iitbhilai.ac.in'))
        self.assertTrue(user.check_password(self.password))
        self.assertNotEqual(user.password, self.password)
        self.assertEqual((user.is_active, user.is_staff, user.is_superuser), (False, False, False))
        self.assertEqual(profile.status, 'pending')
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertFalse(self.client.login(username=user.email, password=self.password))
        pending = self.client.post(reverse('login'), {'username': user.email, 'password': self.password, 'department': self.department.pk})
        self.assertContains(pending, 'must be approved first')
        self.client.force_login(self.admin)
        panel = self.client.get(reverse('superadmin'))
        self.assertContains(panel, 'assistant@iitbhilai.ac.in')
        self.assertContains(panel, 'Junior Technical Assistant')
        self.assertEqual(panel.context['counts']['pending'], 1)
        self.assertRedirects(self.client.post(reverse('superadmin_review', args=[profile.pk]), {'decision': 'approve', 'notes': 'Verified appointment'}), reverse('superadmin'))
        profile.refresh_from_db()
        user.refresh_from_db()
        self.assertEqual((profile.status, profile.reviewed_by, profile.review_notes), ('approved', self.admin, 'Verified appointment'))
        self.assertIsNotNone(profile.reviewed_at)
        self.assertEqual((user.is_active, user.is_staff, user.is_superuser), (True, True, False))
        self.client.logout()
        response = self.client.post(reverse('login'), {'username': 'ASSISTANT@IITBHILAI.AC.IN', 'password': self.password})
        self.assertRedirects(response, reverse('inventory'))
        inventory = self.client.get(reverse('inventory'))
        self.assertContains(inventory, 'Lab Assistant')
        self.assertContains(inventory, 'Junior Technical Assistant')
        self.assertNotContains(inventory, '>Superadmin</a>')
        self.assertEqual(self.client.get(reverse('superadmin')).status_code, 403)

    def test_superadmin_creates_department_for_signup_dropdown(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('superadmin_department')).status_code, 200)
        data = {'token': uuid4(), 'name': 'Electrical Engineering', 'code': 'ee', 'description': 'Electronics laboratory'}
        self.assertRedirects(self.client.post(reverse('superadmin_department'), data), reverse('superadmin'))
        created = Department.objects.get(code='EE')
        self.assertEqual(created.name, 'Electrical Engineering')
        self.assertContains(self.client.post(reverse('superadmin_department'), data, follow=True), 'already exists')
        self.assertEqual(Department.objects.filter(code='EE').count(), 1)
        self.client.logout()
        response = self.client.get(reverse('signup'))
        self.assertContains(response, 'Electrical Engineering')
        self.assertContains(response, f'value="{created.pk}"')
        login_page = self.client.get(reverse('login'))
        self.assertNotIn('department', login_page.context['form'].fields)
        self.assertNotContains(login_page, 'id_department')

    def test_signin_uses_saved_department_and_ignores_forged_department_input(self):
        profile = self.pending_profile()
        review_signup(self.admin, profile.pk, 'approve')
        other = Department.objects.create(name='Mechanical Engineering', code='ME')
        for submitted_department in [None, other.pk, 999999]:
            self.client.logout()
            data = {'username': profile.email, 'password': self.password}
            if submitted_department is not None:
                data['department'] = submitted_department
            self.assertRedirects(self.client.post(reverse('login'), data), reverse('inventory'))
            profile.refresh_from_db()
            self.assertEqual(profile.department, self.department)
            self.assertEqual(list(self.client.get(reverse('inventory')).context['departments']), [self.department])

    def test_rejection_keeps_account_disabled(self):
        profile = self.pending_profile()
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(reverse('superadmin_review', args=[profile.pk]), {'decision': 'reject', 'notes': 'Details could not be verified'}), reverse('superadmin'))
        profile.refresh_from_db()
        self.assertEqual(profile.status, 'rejected')
        self.assertEqual(profile.reviewed_by, self.admin)
        self.assertFalse(profile.user.is_active)
        self.assertFalse(profile.user.is_staff)
        self.client.logout()
        self.assertFalse(self.client.login(username=profile.email, password=self.password))
        self.assertContains(self.client.get(reverse('signup_done')), 'Pending approval')

    def test_repeated_review_cannot_reverse_decision_or_replace_audit(self):
        profile = self.pending_profile()
        review_signup(self.admin, profile.pk, 'approve', 'Original review')
        profile.refresh_from_db()
        timestamp = profile.reviewed_at
        self.client.force_login(self.admin)
        response = self.client.post(reverse('superadmin_review', args=[profile.pk]), {'decision': 'reject', 'notes': 'Repeated stale submission'}, follow=True)
        self.assertContains(response, 'already been reviewed')
        profile.refresh_from_db()
        self.assertEqual((profile.status, profile.review_notes, profile.reviewed_at), ('approved', 'Original review', timestamp))
        self.assertTrue(profile.user.is_active)
        self.assertTrue(profile.user.is_staff)

    def test_duplicate_email_and_replayed_signup_do_not_create_accounts(self):
        self.client.post(reverse('signup'), self.signup_data())
        for email in ['assistant@iitbhilai.ac.in', 'ASSISTANT@IITBHILAI.AC.IN']:
            response = self.client.post(reverse('signup'), self.signup_data(email=email))
            self.assertContains(response, 'already exists')
        for email in ['admin@example.test', 'ADMIN@EXAMPLE.TEST']:
            response = self.client.post(reverse('signup'), self.signup_data(email=email))
            self.assertContains(response, 'iitbhilai.ac.in')
        self.assertEqual(StaffProfile.objects.count(), 1)
        self.assertEqual(self.User.objects.count(), 2)
        self.assertFalse(StaffProfile.objects.get().user.is_active)

    def test_signup_validates_fields_passwords_and_department(self):
        invalid = [
            {'full_name': ''}, {'email': 'not-an-email'}, {'designation': ''},
            {'department': ''}, {'department': 999999},
            {'password1': 'short', 'password2': 'short'},
            {'password1': 'password', 'password2': 'password'},
            {'password2': 'different-password'},
        ]
        for overrides in invalid:
            with self.subTest(overrides=tuple(overrides)):
                response = self.client.post(reverse('signup'), self.signup_data(**overrides))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['form'].errors)
        self.assertFalse(StaffProfile.objects.exists())
        self.assertEqual(self.User.objects.count(), 1)

    def test_signup_without_departments_explains_setup_and_cannot_submit(self):
        self.department.delete()
        response = self.client.get(reverse('signup'))
        self.assertContains(response, 'Departments have not been set up')
        self.assertContains(response, 'disabled')
        self.assertEqual(self.client.post(reverse('signup'), self.signup_data(department=999999)).status_code, 200)
        self.assertFalse(StaffProfile.objects.exists())

    def test_failed_profile_creation_rolls_back_login_account(self):
        with patch('accounts.services.StaffProfile.objects.create', side_effect=IntegrityError('simulated constraint violation')):
            response = self.client.post(reverse('signup'), self.signup_data())
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.User.objects.filter(username='assistant@iitbhilai.ac.in').exists())
        self.assertFalse(StaffProfile.objects.exists())

    def test_only_superadmins_can_review_or_manage_departments(self):
        profile = self.pending_profile()
        staff = self.User.objects.create_user('ordinary-staff', is_staff=True)
        urls = [reverse('superadmin'), reverse('superadmin_department'), reverse('superadmin_review', args=[profile.pk])]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(staff)
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url, {'decision': 'approve'}).status_code, 403)
        for url in [reverse('catalog_add', args=['department']), reverse('catalog_edit', args=['department', self.department.pk])]:
            self.assertEqual(self.client.get(url).status_code, 403)
        with self.assertRaises(PermissionDenied):
            review_signup(staff, profile.pk, 'approve')
        with self.assertRaises(PermissionDenied):
            save_catalog(staff, uuid4(), Department(name='Unauthorized', code='XX'))
        profile.refresh_from_db()
        self.assertEqual(profile.status, 'pending')
        self.assertFalse(profile.user.is_staff)
        self.assertFalse(Department.objects.filter(code='XX').exists())

    def test_approval_requires_post_and_csrf_and_valid_decision(self):
        profile = self.pending_profile()
        self.client.force_login(self.admin)
        url = reverse('superadmin_review', args=[profile.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertRedirects(self.client.post(url, {'decision': 'promote-to-superadmin'}), reverse('superadmin'))
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.admin)
        self.assertEqual(secure.post(url, {'decision': 'approve'}).status_code, 403)
        self.assertEqual(Client(enforce_csrf_checks=True).post(reverse('signup'), self.signup_data()).status_code, 403)
        profile.refresh_from_db()
        self.assertEqual(profile.status, 'pending')

    def test_legacy_staff_and_superadmin_credentials_still_work(self):
        self.assertRedirects(self.client.post(reverse('login'), {'username': 'superadmin', 'password': 'admin-test-pass-7264'}), reverse('superadmin'))
        self.client.logout()
        self.assertRedirects(self.client.post(reverse('login'), {'username': 'ADMIN@EXAMPLE.TEST', 'password': 'admin-test-pass-7264'}), reverse('superadmin'))
        self.client.logout()
        self.User.objects.create_user('legacy-jta', password=self.password, is_staff=True)
        self.assertRedirects(self.client.post(reverse('login'), {'username': 'legacy-jta', 'password': self.password}), reverse('inventory'), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse('inventory')), 'department assignment is required', status_code=403)
        self.client.logout()
        self.User.objects.create_user('non-staff', password=self.password)
        response = self.client.post(reverse('login'), {'username': 'non-staff', 'password': self.password})
        self.assertContains(response, 'requires an approved staff account')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_public_signup_does_not_expose_staff_applications(self):
        profile = self.pending_profile()
        for name in ['login', 'signup', 'signup_done']:
            self.assertNotContains(self.client.get(reverse(name)), profile.email)
        self.assertContains(self.client.get(reverse('login')), reverse('signup'))
        self.assertEqual(self.client.get(reverse('superadmin_review', args=[999999])).status_code, 302)
