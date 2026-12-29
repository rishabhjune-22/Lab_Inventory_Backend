from io import StringIO
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from inventory import services
from inventory.models import Component, Department, Event, ItemType, Operation
from .catalog_import import import_catalog, read_catalog
from .models import AcademicBranch, Course, RequesterProfile, Specialization
from .services import submit_requester_signup


class OfficialAcademicCatalogTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('admin', 'admin@example.test', 'Admin-pass-2026')
        self.cse = Department.objects.create(name='Computer Science and Engineering', code='CSE')
        self.me = Department.objects.create(name='Mechanical Engineering', code='ME')
        self.mtech = Course.objects.create(name='mtech')
        self.packet = services.receive(self.admin, uuid4(), 'Existing resistor', 5, department=self.cse)

    def snapshot(self):
        return {model.__name__: list(model.objects.order_by('pk').values()) for model in [Department, AcademicBranch, Course, Specialization, Component, ItemType, Event, Operation, get_user_model()]}

    def test_import_preserves_department_ids_stock_and_existing_course_alias(self):
        data = read_catalog()
        self.assertEqual(len(data['departments']), 11)
        self.assertEqual(len(data['branches']), 25)
        self.assertEqual([len(course['branches']) for course in data['courses']], [7, 13, 3, 12, 4, 0, 0])
        before_item_types = list(ItemType.objects.values())
        before_component = list(Component.objects.values())
        before_events = list(Event.objects.values())
        result = import_catalog(self.admin)
        self.assertEqual((result['departments_matched'], result['branches_matched'], result['courses_matched'], result['programme_branches']), (11, 25, 7, 39))
        self.assertEqual(Department.objects.count(), 11)
        self.assertEqual(AcademicBranch.objects.count(), 25)
        self.assertEqual(Course.objects.count(), 7)
        self.assertEqual(Specialization.objects.count(), 39)
        self.assertEqual(Department.objects.get(pk=self.cse.pk).code, 'CSE')
        self.assertEqual(Department.objects.get(pk=self.me.pk).code, 'ME')
        self.assertEqual(Course.objects.get(pk=self.mtech.pk).name, 'mtech')
        self.assertEqual(Specialization.objects.filter(course=self.mtech).count(), 13)
        dsai = AcademicBranch.objects.get(name='Data Science and Artificial Intelligence')
        self.assertEqual(dsai.department, self.cse)
        self.assertFalse(Department.objects.filter(name=dsai.name).exists())
        self.assertEqual(list(ItemType.objects.values()), before_item_types)
        self.assertEqual(list(Component.objects.values()), before_component)
        self.assertEqual(list(Event.objects.values()), before_events)
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(AcademicBranch.objects.filter(department__isnull=True).count(), 4)

    def test_rerun_is_idempotent_preserves_custom_data_and_inactive_settings(self):
        custom = Course.objects.create(name='Custom local programme', active=False)
        import_catalog(self.admin)
        self.mtech.active = False
        self.mtech.save()
        branch = AcademicBranch.objects.get(name='Bioengineering')
        branch.active = False
        branch.save()
        before = self.snapshot()
        import_catalog(self.admin)
        self.assertEqual(before, self.snapshot())
        self.assertFalse(Course.objects.get(pk=custom.pk).active)
        self.assertFalse(Course.objects.get(pk=self.mtech.pk).active)
        self.assertFalse(AcademicBranch.objects.get(pk=branch.pk).active)

    def test_dry_run_and_conflicting_aliases_roll_back_all_writes(self):
        before = self.snapshot()
        call_command('import_iitbhilai_academics', dry_run=True, stdout=StringIO())
        self.assertEqual(before, self.snapshot())
        Course.objects.create(name='M.Tech')
        before = self.snapshot()
        with self.assertRaises(ValidationError):
            import_catalog(self.admin)
        self.assertEqual(before, self.snapshot())
        staff = get_user_model().objects.create_user('staff', is_staff=True)
        with self.assertRaises(PermissionDenied):
            import_catalog(staff)

    def test_all_official_branch_choices_are_available_without_creating_fake_departments(self):
        import_catalog(self.admin)
        btech = Course.objects.get(name='B.Tech')
        branch = AcademicBranch.objects.get(name='Data Science and Artificial Intelligence')
        specialization = Specialization.objects.get(course=btech, academic_branch=branch)
        response = self.client.get(reverse('requester_signup'))
        self.assertEqual(len(response.context['branch_options']), 25)
        self.assertContains(response, 'Data Science and Artificial Intelligence')
        self.assertRedirects(self.client.post(reverse('requester_signup'), {
            'full_name': 'Student', 'roll_number': 'ROLL01', 'contact_number': '+91 9876543210', 'branch': branch.pk,
            'email': 'student@iitbhilai.ac.in', 'course': btech.pk, 'specialization': specialization.pk,
            'password1': 'Student-pass-2026', 'password2': 'Student-pass-2026',
        }), reverse('requester_stock'))
        profile = RequesterProfile.objects.get()
        self.assertEqual(profile.branch, branch.name)
        self.assertEqual(profile.branch_option, branch)
        self.assertTrue(profile.user.is_active)
        self.assertFalse(profile.user.is_staff)

    def test_existing_branch_snapshots_and_accounts_are_preserved_when_linked(self):
        profile = submit_requester_signup('Student', 'ROLL01', 'CSE', 'student@iitbhilai.ac.in', 'mtech', 'Student-pass-2026')
        password_hash = profile.user.password
        import_catalog(self.admin)
        profile.refresh_from_db()
        self.assertEqual((profile.branch, profile.course), ('CSE', 'mtech'))
        self.assertEqual(profile.branch_option.department, self.cse)
        self.assertEqual(profile.user.password, password_hash)
        self.assertEqual(profile.course_option, self.mtech)
