from datetime import timedelta
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.apps import apps
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from inventory.models import Department
from scanner.models import ScannerDevice, ScannerSession
from .models import StaffAccountAction
from .services import manage_staff_account, review_signup, submit_signup


class StaffAccessTests(TestCase):
    password = 'Staff-access-test-2026'

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('access-admin', password=self.password)
        department = Department.objects.create(code='ACCESS', name='Staff access laboratory')
        self.profile = submit_signup('Lab staff', 'staff-access@iitbhilai.ac.in', department, 'Assistant', self.password)
        self.client.force_login(self.admin)
        self.url = reverse('superadmin_staff_access', args=[self.profile.pk])

    def action(self, action, token=None):
        return self.client.post(self.url, {'action': action, 'token': token or uuid4(), 'notes': 'Verified by administrator'})

    def test_rejected_staff_can_be_approved_and_history_is_preserved(self):
        review_signup(self.admin, self.profile.pk, 'reject', 'Original rejection')
        self.assertContains(self.client.get(reverse('superadmin') + '?status=rejected'), 'Revert rejection &amp; approve')
        self.assertRedirects(self.action('reapprove'), reverse('superadmin') + '?status=all')
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.status, 'approved')
        self.assertTrue(self.profile.user.is_active)
        self.assertTrue(self.profile.user.is_staff)
        self.assertEqual(list(self.profile.account_actions.order_by('pk').values_list('action', 'notes')), [('reject', 'Original rejection'), ('reapprove', 'Verified by administrator')])
        self.assertTrue(Client().login(username=self.profile.email, password=self.password))

    def test_deactivate_then_activate_requires_fresh_login_and_revokes_scanner(self):
        review_signup(self.admin, self.profile.pk, 'approve')
        staff_browser = Client()
        self.assertTrue(staff_browser.login(username=self.profile.email, password=self.password))
        device = ScannerDevice.objects.create(user=self.profile.user, device_id='staff-access-device', label='Test scanner')
        scanner = ScannerSession.objects.create(device=device, auth_hash=self.profile.user.get_session_auth_hash(), expires_at=timezone.now() + timedelta(days=1))
        active_panel = self.client.get(reverse('superadmin') + '?status=approved')
        self.assertContains(active_panel, 'Deactivate account')
        self.action('deactivate')
        self.profile.refresh_from_db()
        scanner.refresh_from_db()
        self.assertEqual(self.profile.status, 'approved')
        self.assertFalse(self.profile.user.is_active)
        self.assertFalse(scanner.active)
        response = Client().post(reverse('login'), {'username': self.profile.email, 'password': self.password})
        self.assertContains(response, 'Your staff account has been deactivated.')
        self.assertContains(self.client.get(reverse('superadmin') + '?status=inactive'), 'Activate account')
        self.assertEqual(staff_browser.get(reverse('inventory')).status_code, 302)
        self.action('activate')
        # Neither an old browser session nor a scanner token comes back to life.
        self.assertEqual(staff_browser.get(reverse('inventory')).status_code, 302)
        scanner.refresh_from_db()
        self.assertFalse(scanner.active)
        self.assertTrue(staff_browser.login(username=self.profile.email, password=self.password))
        self.assertEqual(staff_browser.get(reverse('inventory')).status_code, 200)

    def test_old_deactivation_cannot_replay_after_reactivation(self):
        review_signup(self.admin, self.profile.pk, 'approve')
        token = uuid4()
        self.action('deactivate', token)
        self.action('activate')
        response = self.action('deactivate', token)
        self.profile.user.refresh_from_db()
        self.assertTrue(self.profile.user.is_active)
        self.assertEqual(StaffAccountAction.objects.filter(token=token).count(), 1)
        self.assertRedirects(response, reverse('superadmin') + '?status=all')

    def test_invalid_transitions_do_not_bypass_approval(self):
        for action in ('activate', 'deactivate', 'reapprove', 'invalid'):
            with self.subTest(action=action), self.assertRaises(ValidationError):
                manage_staff_account(self.admin, self.profile.pk, action, uuid4())
        self.assertFalse(self.profile.account_actions.exists())
        review_signup(self.admin, self.profile.pk, 'reject')
        with self.assertRaises(ValidationError):
            manage_staff_account(self.admin, self.profile.pk, 'activate', uuid4())

    def test_only_superadmins_can_manage_staff_and_posts_require_csrf(self):
        review_signup(self.admin, self.profile.pk, 'approve')
        self.assertEqual(self.client.get(self.url).status_code, 405)
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.admin)
        self.assertEqual(secure.post(self.url, {'action': 'deactivate', 'token': uuid4()}).status_code, 403)
        self.client.force_login(self.profile.user)
        self.assertEqual(self.action('deactivate').status_code, 403)
        with self.assertRaises(PermissionDenied):
            manage_staff_account(self.profile.user, self.profile.pk, 'deactivate', uuid4())
        self.client.logout()
        self.assertEqual(self.action('deactivate').status_code, 302)

    def test_superadmin_accounts_are_protected(self):
        review_signup(self.admin, self.profile.pk, 'approve')
        user = self.profile.user
        user.is_superuser = True
        user.save(update_fields=['is_superuser'])
        with self.assertRaises(ValidationError):
            manage_staff_account(self.admin, self.profile.pk, 'deactivate', uuid4())
        panel = self.client.get(reverse('superadmin') + '?status=approved')
        self.assertNotContains(panel, 'Deactivate account')

    def test_missing_or_invalid_token_does_not_change_access(self):
        review_signup(self.admin, self.profile.pk, 'approve')
        for token in ('', 'invalid'):
            self.client.post(self.url, {'action': 'deactivate', 'token': token})
        self.profile.user.refresh_from_db()
        self.assertTrue(self.profile.user.is_active)
        self.assertEqual(self.profile.account_actions.count(), 1)

    def test_audit_failure_rolls_back_account_changes(self):
        review_signup(self.admin, self.profile.pk, 'reject', 'Original rejection')
        with patch('accounts.services.StaffAccountAction.objects.create', side_effect=IntegrityError('simulated audit failure')):
            with self.assertRaises(IntegrityError):
                manage_staff_account(self.admin, self.profile.pk, 'reapprove', uuid4())
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.status, 'rejected')
        self.assertFalse(self.profile.user.is_active)
        self.assertEqual(self.profile.account_actions.count(), 1)

    def test_upgrade_preserves_original_rejection_before_reapproval(self):
        reviewed_at = timezone.now() - timedelta(days=1)
        type(self.profile).objects.filter(pk=self.profile.pk).update(
            status='rejected', reviewed_by=self.admin, reviewed_at=reviewed_at, review_notes='Historical rejection',
        )
        migration = import_module('accounts.migrations.0006_staffaccountaction')
        migration.preserve_existing_reviews(apps, SimpleNamespace(connection=connection))
        original = self.profile.account_actions.get()
        self.assertEqual((original.action, original.actor_id, original.notes, original.created_at), ('reject', self.admin.pk, 'Historical rejection', reviewed_at))
        manage_staff_account(self.admin, self.profile.pk, 'reapprove', uuid4(), 'Reconsidered')
        original.refresh_from_db()
        self.assertEqual(original.notes, 'Historical rejection')
        self.assertEqual(self.profile.account_actions.count(), 2)
