from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from accounts.models import AcademicBranch, Course, RequesterProfile, StaffProfile
from accounts.services import submit_requester_signup
from inventory import services as stock
from inventory.test_support import make_staff
from inventory.models import Department, Recipient
from .models import StockRequest
from .services import create_request, handle_request


class RequesterSignupTests(TestCase):
    def setUp(self):
        self.department = Department.objects.create(name='Computer Science', code='CSE')
        self.course = Course.objects.create(name='B.Tech')
        self.branch = AcademicBranch.objects.create(name=self.department.name, department=self.department)
        self.course.branches.add(self.branch)

    def data(self, **overrides):
        return {
            'full_name': 'Student Requester', 'roll_number': '2026CS001', 'contact_number': '+91 9876543210', 'branch': self.branch.pk,
            'email': 'student@iitbhilai.ac.in', 'course': self.course.pk,
            'password1': 'Requester-pass-2026', 'password2': 'Requester-pass-2026', **overrides,
        }

    def test_requester_signup_is_immediately_active_and_can_login_without_department(self):
        response = self.client.get(reverse('requester_signup'))
        for label in ['Full name', 'Roll number', 'Branch', 'Email', 'Course', 'Password']:
            self.assertContains(response, label)
        self.assertNotIn('department', response.context['form'].fields)
        self.assertNotIn('designation', response.context['form'].fields)
        response = self.client.post(reverse('requester_signup'), self.data(email='Student@IITBhilai.Ac.In', roll_number='2026cs001', is_staff='true', is_superuser='true'))
        self.assertRedirects(response, reverse('requester_stock'))
        profile = RequesterProfile.objects.select_related('user', 'recipient').get()
        self.assertEqual((profile.roll_number, profile.email, profile.branch, profile.course), ('2026CS001', 'student@iitbhilai.ac.in', 'Computer Science', 'B.Tech'))
        self.assertTrue(profile.user.is_active)
        self.assertFalse(profile.user.is_staff)
        self.assertFalse(profile.user.is_superuser)
        self.assertTrue(profile.user.check_password('Requester-pass-2026'))
        self.assertNotEqual(profile.user.password, 'Requester-pass-2026')
        self.assertEqual(str(profile.user_id), self.client.session['_auth_user_id'])
        self.assertFalse(StaffProfile.objects.exists())
        self.assertEqual(profile.recipient.identifier, profile.roll_number)
        self.client.logout()
        self.assertRedirects(self.client.post(reverse('login'), {'username': 'STUDENT@IITBHILAI.AC.IN', 'password': 'Requester-pass-2026'}), reverse('requester_stock'))
        self.assertRedirects(self.client.get(reverse('inventory')), reverse('requester_stock'))
        self.assertRedirects(self.client.get(reverse('signup')), reverse('requester_stock'))
        self.assertRedirects(self.client.get(reverse('requester_signup')), reverse('requester_stock'))

    def test_signup_rejects_duplicates_and_conflicting_existing_recipient(self):
        self.client.post(reverse('requester_signup'), self.data())
        self.client.logout()
        for changes in [{'email': 'STUDENT@IITBHILAI.AC.IN', 'roll_number': 'OTHER'}, {'email': 'other@iitbhilai.ac.in', 'roll_number': '2026cs001'}]:
            self.assertContains(self.client.post(reverse('requester_signup'), self.data(**changes)), 'already exists')
        self.assertEqual(RequesterProfile.objects.count(), 1)
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(Recipient.objects.count(), 1)
        Recipient.objects.create(identifier='EXISTING', full_name='Existing recipient', email='existing@iitbhilai.ac.in')
        self.assertContains(self.client.post(reverse('requester_signup'), self.data(roll_number='EXISTING', email='fresh@iitbhilai.ac.in')), 'different details')
        self.assertFalse(get_user_model().objects.filter(email='fresh@iitbhilai.ac.in').exists())

    def test_matching_legacy_recipient_can_register_without_replacing_history_identity(self):
        recipient = Recipient.objects.create(identifier='2026CS001', full_name='Student Requester', email='student@iitbhilai.ac.in')
        self.assertRedirects(self.client.post(reverse('requester_signup'), self.data()), reverse('requester_stock'))
        self.assertEqual(RequesterProfile.objects.get().recipient, recipient)
        self.assertEqual(Recipient.objects.count(), 1)

    def test_missing_invalid_fields_weak_password_and_csrf_are_rejected(self):
        for changes in [{'full_name': ''}, {'roll_number': ''}, {'roll_number': 'bad roll'}, {'branch': ''}, {'branch': 'unlisted branch'}, {'branch': 999999}, {'email': 'bad'}, {'course': ''}, {'password2': 'not-matching'}, {'password1': 'short', 'password2': 'short'}]:
            self.assertEqual(self.client.post(reverse('requester_signup'), self.data(**changes)).status_code, 200)
            self.assertFalse(RequesterProfile.objects.exists())
            self.assertFalse(get_user_model().objects.exists())
        self.assertEqual(Client(enforce_csrf_checks=True).post(reverse('requester_signup'), self.data()).status_code, 403)

    def test_staff_and_requester_signup_cannot_share_email(self):
        staff = get_user_model().objects.create_user('existing-staff', email='existing@iitbhilai.ac.in', is_staff=True)
        self.assertContains(self.client.post(reverse('requester_signup'), self.data(email=staff.email)), 'already exists')
        self.client.post(reverse('requester_signup'), self.data())
        self.client.logout()
        department = self.department
        self.assertContains(self.client.post(reverse('signup'), {
            'full_name': 'Requester Pretending Staff', 'email': 'student@iitbhilai.ac.in', 'department': department.pk,
            'designation': 'JTA', 'password1': 'Requester-pass-2026', 'password2': 'Requester-pass-2026',
        }), 'already exists')
        self.assertEqual(RequesterProfile.objects.count(), 1)
        self.assertFalse(StaffProfile.objects.exists())

    def test_branch_dropdown_uses_available_departments_and_saves_selected_name(self):
        mechanical = Department.objects.create(name='Mechanical Engineering', code='ME')
        mechanical_branch = AcademicBranch.objects.create(name=mechanical.name, department=mechanical)
        self.course.branches.add(mechanical_branch)
        response = self.client.get(reverse('requester_signup'))
        self.assertContains(response, '<select name="branch"')
        self.assertNotContains(response, '<input type="text" name="branch"')
        self.assertContains(response, 'Computer Science')
        self.assertContains(response, 'Mechanical Engineering')
        self.assertEqual({item['id'] for item in response.context['branch_options']}, {self.branch.pk, mechanical_branch.pk})
        self.assertRedirects(self.client.post(reverse('requester_signup'), self.data(branch=mechanical_branch.pk)), reverse('requester_stock'))
        profile = RequesterProfile.objects.get()
        self.assertEqual(profile.branch, mechanical.name)
        self.assertTrue(profile.user.is_active)
        self.assertFalse(profile.user.is_staff)
        self.assertNotIn('department', self.client.get(reverse('login')).context['form'].fields)

    def test_no_available_branches_explains_setup_and_rejects_stale_selection(self):
        old_id = self.branch.pk
        self.branch.active = False
        self.branch.save()
        response = self.client.get(reverse('requester_signup'))
        self.assertContains(response, 'No branches / departments are available yet')
        response = self.client.post(reverse('requester_signup'), self.data(branch=old_id))
        self.assertEqual(response.status_code, 200)
        self.assertIn('branch', response.context['form'].errors)
        self.assertFalse(RequesterProfile.objects.exists())
        self.assertFalse(get_user_model().objects.exists())
