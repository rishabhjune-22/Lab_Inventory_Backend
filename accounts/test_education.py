import unittest
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from inventory.models import Department, Recipient
from .models import AcademicBranch, Course, RequesterProfile, Specialization
from .services import save_education_option, submit_requester_signup


class EducationCatalogTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('admin', 'admin@example.test', 'Admin-pass-2026')
        self.department = Department.objects.create(name='Computer Science', code='CSE')
        self.branch = AcademicBranch.objects.create(name=self.department.name, department=self.department)
        self.btech = Course.objects.create(name='B.Tech')
        self.mtech = Course.objects.create(name='M.Tech')
        self.btech.branches.add(self.branch)
        self.mtech.branches.add(self.branch)
        self.ai = Specialization.objects.create(course=self.btech, name='Artificial Intelligence', academic_branch=self.branch)
        self.robotics = Specialization.objects.create(course=self.mtech, name='Robotics', academic_branch=self.branch)

    def signup_data(self, **overrides):
        return {
            'full_name': 'Student', 'roll_number': 'ROLL01', 'contact_number': '+91 9876543210', 'branch': self.branch.pk,
            'email': 'student@iitbhilai.ac.in', 'course': self.btech.pk, 'specialization': self.ai.pk,
            'password1': 'Student-pass-2026', 'password2': 'Student-pass-2026', **overrides,
        }

    def test_superadmin_can_create_courses_and_specializations_for_signup(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('superadmin')), 'Add course')
        self.assertContains(self.client.get(reverse('superadmin')), 'Add specialization')
        self.assertRedirects(self.client.post(reverse('education_add', args=['course']), {'token': uuid4(), 'name': 'PhD', 'active': 'on'}), reverse('superadmin'))
        course = Course.objects.get(name='PhD')
        self.assertRedirects(self.client.post(reverse('education_add', args=['specialization']), {'token': uuid4(), 'course': course.pk, 'academic_branch': self.branch.pk, 'name': 'Embedded Systems', 'active': 'on'}), reverse('superadmin'))
        specialization = Specialization.objects.get(name='Embedded Systems')
        self.assertEqual(specialization.course, course)
        self.client.logout()
        response = self.client.get(reverse('requester_signup'))
        self.assertContains(response, '<select name="course"')
        self.assertContains(response, '<select name="specialization"')
        self.assertContains(response, 'PhD')
        self.assertIn({'id': specialization.pk, 'name': 'Embedded Systems', 'course_id': course.pk, 'academic_branch_id': self.branch.pk}, response.context['specialization_options'])
        self.assertRedirects(self.client.post(reverse('requester_signup'), self.signup_data(course=course.pk, specialization=specialization.pk)), reverse('requester_stock'))
        profile = RequesterProfile.objects.get()
        self.assertEqual((profile.course, profile.course_option, profile.specialization), ('PhD', course, specialization))
        self.assertTrue(profile.user.is_active)
        self.assertFalse(profile.user.is_staff)

    def test_specialization_must_match_course_and_be_active(self):
        for changes in [{'specialization': self.robotics.pk}, {'specialization': 999999}, {'course': 999999}, {'course': 'arbitrary course'}]:
            response = self.client.post(reverse('requester_signup'), self.signup_data(**changes))
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['form'].errors)
            self.assertFalse(RequesterProfile.objects.exists())
        self.ai.active = False
        self.ai.save()
        response = self.client.post(reverse('requester_signup'), self.signup_data())
        self.assertIn('specialization', response.context['form'].errors)
        self.assertFalse(RequesterProfile.objects.exists())
        with self.assertRaises(ValidationError):
            submit_requester_signup('Student', 'ROLL01', 'CSE', 'student@iitbhilai.ac.in', self.btech, 'Student-pass-2026', self.robotics)
        self.assertFalse(get_user_model().objects.filter(email='student@iitbhilai.ac.in').exists())

    def test_optional_specialization_allows_immediate_signup(self):
        self.assertRedirects(self.client.post(reverse('requester_signup'), self.signup_data(specialization='')), reverse('requester_stock'))
        profile = RequesterProfile.objects.get()
        self.assertEqual(profile.course_option, self.btech)
        self.assertIsNone(profile.specialization)
        self.assertTrue(profile.user.is_active)

    def test_deactivation_hides_options_and_preserves_student_account(self):
        self.client.post(reverse('requester_signup'), self.signup_data())
        profile = RequesterProfile.objects.select_related('user').get()
        password_hash = profile.user.password
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(reverse('education_edit', args=['course', self.btech.pk]), {'token': uuid4(), 'name': 'B.Tech'}), reverse('superadmin'))
        self.btech.refresh_from_db()
        self.assertFalse(self.btech.active)
        profile.refresh_from_db()
        self.assertEqual(profile.course, 'B.Tech')
        self.assertEqual(profile.specialization_id, self.ai.pk)
        self.assertEqual(profile.user.password, password_hash)
        self.client.logout()
        response = self.client.get(reverse('requester_signup'))
        self.assertNotIn(self.btech, response.context['form'].fields['course'].queryset)
        self.assertNotIn(self.ai.pk, [option['id'] for option in response.context['specialization_options']])
        rejected = self.client.post(reverse('requester_signup'), self.signup_data(email='fresh@iitbhilai.ac.in', roll_number='ROLL02'))
        self.assertIn('course', rejected.context['form'].errors)
        self.assertFalse(get_user_model().objects.filter(email='fresh@iitbhilai.ac.in').exists())
        self.assertRedirects(self.client.post(reverse('login'), {'username': profile.email, 'password': 'Student-pass-2026'}), reverse('requester_stock'))

    def test_duplicate_names_and_specialization_course_changes_are_rejected(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(reverse('education_add', args=['course']), {'token': uuid4(), 'name': 'b.tech', 'active': 'on'}).status_code, 200)
        self.assertEqual(Course.objects.count(), 2)
        self.assertEqual(self.client.post(reverse('education_add', args=['specialization']), {'token': uuid4(), 'name': 'artificial intelligence', 'course': self.btech.pk, 'active': 'on'}).status_code, 200)
        self.assertEqual(Specialization.objects.count(), 2)
        self.assertRedirects(self.client.post(reverse('education_add', args=['specialization']), {'token': uuid4(), 'name': 'Artificial Intelligence', 'academic_branch': self.branch.pk, 'course': self.mtech.pk, 'active': 'on'}), reverse('superadmin'))
        self.ai.course = self.mtech
        with self.assertRaises(ValidationError):
            save_education_option(self.admin, uuid4(), self.ai)
        self.ai.refresh_from_db()
        self.assertEqual(self.ai.course, self.btech)

    def test_only_superadmins_can_manage_education_options_and_csrf_is_required(self):
        urls = [reverse('education_add', args=[kind]) for kind in ['course', 'specialization']]
        urls += [reverse('education_edit', args=['course', self.btech.pk]), reverse('education_edit', args=['specialization', self.ai.pk])]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)
        staff = get_user_model().objects.create_user('staff', is_staff=True)
        requester = submit_requester_signup('Student', 'ROLL01', 'CSE', 'student@iitbhilai.ac.in', self.btech, 'Student-pass-2026')
        for user in [staff, requester.user]:
            self.client.force_login(user)
            for url in urls:
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url, {'name': 'Unauthorized'}).status_code, 403)
            with self.assertRaises(PermissionDenied):
                save_education_option(user, uuid4(), Course(name='Unauthorized'))
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.admin)
        self.assertEqual(protected.post(urls[0], {'token': uuid4(), 'name': 'Unauthorized'}).status_code, 403)
        self.assertFalse(Course.objects.filter(name='Unauthorized').exists())

    def test_no_active_courses_has_setup_message_and_no_account_creation(self):
        Course.objects.update(active=False)
        response = self.client.get(reverse('requester_signup'))
        self.assertContains(response, 'No courses are available yet')
        self.assertContains(response, 'disabled')
        self.assertEqual(self.client.post(reverse('requester_signup'), self.signup_data()).status_code, 200)
        self.assertFalse(RequesterProfile.objects.exists())


class EducationMigrationTests(unittest.TestCase):
    def test_existing_course_text_is_preserved_and_linked_to_catalog(self):
        # Use a separate upgrade database: live quantity history is deliberately irreversible.
        from inventory.test_quantity_migration import check_quantity_upgrade
        check_quantity_upgrade()
