import shutil
import subprocess
import unittest
from pathlib import Path
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from inventory.models import Department
from .forms import RequesterSignupForm
from .models import AcademicBranch, Course, RequesterProfile, Specialization
from .services import submit_requester_signup


class SignupSynchronizationTests(TestCase):
    def setUp(self):
        department = Department.objects.create(name='Computer Science', code='CSE')
        self.cse = AcademicBranch.objects.create(name='Computer Science', department=department)
        self.me = AcademicBranch.objects.create(name='Mechanical Engineering')
        self.btech = Course.objects.create(name='B.Tech')
        self.mtech = Course.objects.create(name='M.Tech')
        self.btech.branches.add(self.cse)
        self.mtech.branches.add(self.cse, self.me)
        self.ai = Specialization.objects.create(course=self.mtech, academic_branch=self.cse, name='Artificial Intelligence')
        self.thermal = Specialization.objects.create(course=self.mtech, academic_branch=self.me, name='Thermal Engineering')

    def data(self, **changes):
        return {
            'full_name': 'Student', 'roll_number': 'ROLL01', 'contact_number': '+91 9876543210', 'email': 'student@iitbhilai.ac.in',
            'course': self.mtech.pk, 'branch': self.cse.pk, 'specialization': self.ai.pk,
            'password1': 'Student-pass-2026', 'password2': 'Student-pass-2026', **changes,
        }

    def test_field_order_and_course_branch_specialization_filtering(self):
        form = RequesterSignupForm()
        names = list(form.fields)
        self.assertLess(names.index('course'), names.index('branch'))
        self.assertLess(names.index('branch'), names.index('specialization'))
        self.assertFalse(form.fields['branch'].queryset.exists())
        self.assertFalse(form.fields['specialization'].queryset.exists())
        form = RequesterSignupForm(self.data())
        self.assertEqual(set(form.fields['branch'].queryset), {self.cse, self.me})
        self.assertEqual(list(form.fields['specialization'].queryset), [self.ai])
        self.assertTrue(form.is_valid(), form.errors)
        form = RequesterSignupForm(self.data(course=self.btech.pk, specialization=''))
        self.assertEqual(list(form.fields['branch'].queryset), [self.cse])
        self.assertFalse(form.fields['specialization'].queryset.exists())
        self.assertTrue(form.is_valid(), form.errors)

    def test_mismatched_or_stale_values_never_create_accounts(self):
        for changes in [
            {'course': self.btech.pk, 'branch': self.me.pk, 'specialization': ''},
            {'branch': self.me.pk, 'specialization': self.ai.pk},
            {'specialization': self.thermal.pk},
            {'course': '', 'branch': self.cse.pk},
        ]:
            response = self.client.post(reverse('requester_signup'), self.data(**changes))
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['form'].errors)
            self.assertFalse(RequesterProfile.objects.exists())
        self.mtech.branches.remove(self.cse)
        self.assertEqual(self.client.post(reverse('requester_signup'), self.data()).status_code, 200)
        self.assertFalse(RequesterProfile.objects.exists())
        self.assertFalse(get_user_model().objects.exists())
        with self.assertRaises(ValidationError):
            submit_requester_signup('Student', 'ROLL01', self.me, 'student@iitbhilai.ac.in', self.btech, 'Student-pass-2026')
        self.mtech.branches.add(self.cse)
        with self.assertRaises(ValidationError):
            submit_requester_signup('Student', 'ROLL01', self.cse, 'student@iitbhilai.ac.in', self.mtech, 'Student-pass-2026', self.thermal)
        self.assertFalse(get_user_model().objects.exists())

    def test_invalid_password_keeps_valid_selection_and_optional_specialization_can_be_empty(self):
        response = self.client.post(reverse('requester_signup'), self.data(password2='incorrect'))
        form = response.context['form']
        self.assertEqual(str(form['course'].value()), str(self.mtech.pk))
        self.assertEqual(str(form['branch'].value()), str(self.cse.pk))
        self.assertEqual(str(form['specialization'].value()), str(self.ai.pk))
        self.assertEqual(list(form.fields['specialization'].queryset), [self.ai])
        self.assertRedirects(self.client.post(reverse('requester_signup'), self.data(specialization='')), reverse('requester_stock'))
        profile = RequesterProfile.objects.get()
        self.assertEqual((profile.course_option, profile.branch_option), (self.mtech, self.cse))
        self.assertIsNone(profile.specialization)
        self.assertTrue(profile.user.is_active)


class DropdownScriptTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js is optional; needed only to execute the dropdown script regression checks.')
    def test_dropdown_resets_and_restores_dependent_selections(self):
        result = subprocess.run([shutil.which('node'), str(Path(__file__).parent / 'tests_js' / 'signup-options.cjs')], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
