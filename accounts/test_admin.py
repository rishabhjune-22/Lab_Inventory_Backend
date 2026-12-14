from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class DjangoAdminTests(TestCase):
    def test_anonymous_admin_visit_redirects_to_admin_login(self):
        response = self.client.get('/admin/')
        self.assertRedirects(response, '/admin/login/?next=/admin/')

    def test_superadmin_can_log_in_and_manage_users(self):
        user = get_user_model().objects.create_superuser(
            'admin-test', email='admin@example.test', password='Admin-test-password-2026',
        )
        response = self.client.post(reverse('admin:login'), {
            'username': user.email, 'password': 'Admin-test-password-2026', 'next': '/admin/',
        })
        self.assertRedirects(response, reverse('admin:index'))
        self.assertContains(self.client.get(reverse('admin:auth_user_changelist')), user.email)

    def test_nonstaff_account_cannot_enter_admin(self):
        user = get_user_model().objects.create_user('requester-admin-test')
        self.client.force_login(user)
        self.assertRedirects(self.client.get('/admin/'), '/admin/login/?next=/admin/')
