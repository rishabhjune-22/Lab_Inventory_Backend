from datetime import date as _d, timedelta as _td
_DUE = _d.today() + _td(days=7)
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections, IntegrityError, connection
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from .models import Borrowing, Component, Department, Event, Operation
from .test_support import make_staff
from .quantity import accept_return, issue, lookup, receive, release_blocked, scanned_quantities


class QuantityStockTests(TestCase):
    def setUp(self):
        self.staff = make_staff('quantity-staff')
        self.department = self.staff.staff_profile.department
        self.other_dept = Department.objects.create(code='ME', name='Mechanical')
        self.other_staff = make_staff('mechanical-staff', department=self.other_dept)
        self.admin = get_user_model().objects.create_superuser('quantity-admin', password='Admin-password-2026')
        self.led = receive(self.staff, uuid4(), 'Red LED', 100)
        self.keyboard = receive(self.staff, uuid4(), 'Keyboard', 12, unit='units')
        self.client.force_login(self.staff)

    def test_individual_receipt_shared_barcode_and_no_unit_records(self):
        code = self.led.barcode
        receive(self.staff, uuid4(), 'Red LED', 3)
        self.led.refresh_from_db()
        self.assertEqual(self.led.available, 103)
        self.assertEqual(self.led.barcode, code)
        self.assertNotIn('inventory_item', connection.introspection.table_names())
        second = receive(self.other_staff, uuid4(), 'red led', 9)
        self.assertEqual(second.barcode, code)
        self.assertNotEqual(second.pk, self.led.pk)
        self.assertEqual(lookup(code.lower(), self.staff).pk, self.led.pk)
        self.assertEqual(lookup(code, self.other_staff).pk, second.pk)
        with self.assertRaises(ValidationError):
            lookup(code, self.admin)
        self.assertEqual(lookup(code, self.admin, self.department).pk, self.led.pk)
        labels = self.client.get(reverse('labels'), {'ids': f'{self.led.pk},{self.keyboard.pk}'})
        self.assertContains(labels, '1 scan = 1 individual unit', count=2)
        self.assertContains(self.client.get(reverse('barcode', args=[self.led.pk])), code)

    def test_retired_tracking_routes_and_tables_are_removed(self):
        tables = connection.introspection.table_names()
        self.assertNotIn('inventory_item', tables)
        self.assertNotIn('inventory_loan', tables)
        for path in ('/register/packets/', '/register/equipment/', '/register/consumables/', '/refill/', '/spares/'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)
        for name in ('inventory', 'history', 'issue', 'return', 'repair'):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, 'Legacy loans')

    def test_duplicate_scans_add_quantities_for_large_and_small_items(self):
        counts = scanned_quantities(f'{self.led.barcode}\n{self.keyboard.barcode}\n{self.led.barcode}\n{self.keyboard.barcode} x 2')
        self.assertEqual(counts[self.led.barcode], 2)
        self.assertEqual(counts[self.keyboard.barcode], 3)
        result = issue(self.staff, uuid4(), {self.led.pk: 2, self.keyboard.pk: 3}, 'ROLL01', due_date=_DUE)
        self.led.refresh_from_db(); self.keyboard.refresh_from_db()
        self.assertEqual(self.led.available, 98)
        self.assertEqual(self.keyboard.available, 9)
        self.assertEqual(result[self.keyboard.pk][0].quantity, 3)
        self.assertEqual(Borrowing.objects.filter(student_roll='ROLL01').count(), 2)

    def test_atomic_failure_repeated_issue_and_quantity_limits(self):
        before = Event.objects.count()
        with self.assertRaises(ValidationError):
            issue(self.staff, uuid4(), {self.led.pk: 4, self.keyboard.pk: 13}, 'ROLL01')
        self.led.refresh_from_db(); self.assertEqual(self.led.available, 100)
        self.assertEqual(Event.objects.count(), before)
        self.assertFalse(Borrowing.objects.exists())
        token = uuid4()
        issue(self.staff, token, {self.led.pk: 4}, 'ROLL01', due_date=_DUE)
        with self.assertRaises(IntegrityError):
            issue(self.staff, token, {self.led.pk: 4}, 'ROLL01', due_date=_DUE)
        self.led.refresh_from_db(); self.assertEqual(self.led.available, 96)
        for qty in [0, -1, True, 1.5]:
            with self.assertRaises(ValidationError):
                issue(self.staff, uuid4(), {self.led.pk: qty}, 'ROLL01')

    def test_partial_return_final_shortage_damage_repair_and_duplicate(self):
        loan = issue(self.staff, uuid4(), {self.keyboard.pk: 5}, 'ROLL01', due_date=_DUE)[self.keyboard.pk][0]
        accept_return(self.staff, uuid4(), loan.pk, 2, close_issue=False)
        loan.refresh_from_db(); self.assertEqual(loan.outstanding, 3); self.assertIsNone(loan.closed_at)
        accept_return(self.staff, uuid4(), loan.pk, 2, damaged=1, close_issue=True)
        loan.refresh_from_db(); self.keyboard.refresh_from_db()
        self.assertEqual((loan.returned, loan.damaged, loan.missing, loan.outstanding), (3, 1, 1, 0))
        self.assertEqual((self.keyboard.available, self.keyboard.blocked), (10, 1))
        with self.assertRaises(ValidationError):
            accept_return(self.staff, uuid4(), loan.pk, 1)
        release_blocked(self.staff, uuid4(), self.keyboard, 1, 'Repaired')
        self.keyboard.refresh_from_db(); self.assertEqual((self.keyboard.available, self.keyboard.blocked), (11, 0))
        self.assertEqual(Borrowing.objects.get(pk=loan.pk).missing, 1)
        history = self.client.get(reverse('history'), {'q': 'ROLL01'})
        self.assertContains(history, 'ROLL01')
        self.assertContains(history, self.keyboard.barcode)

    def test_invalid_and_repeated_partial_returns_do_not_change_stock(self):
        loan = issue(self.staff, uuid4(), {self.led.pk: 5}, 'ROLL01', due_date=_DUE)[self.led.pk][0]
        for received, damaged in [(6,0), (-1,0), (2,3)]:
            with self.assertRaises(ValidationError):
                accept_return(self.staff, uuid4(), loan.pk, received, damaged)
        token = uuid4()
        accept_return(self.staff, token, loan.pk, 1, close_issue=False)
        with self.assertRaises(IntegrityError):
            accept_return(self.staff, token, loan.pk, 1, close_issue=False)
        self.led.refresh_from_db(); self.assertEqual(self.led.available, 96)
        accept_return(self.staff, uuid4(), loan.pk, 0, close_issue=True)
        self.assertEqual(Borrowing.objects.get(pk=loan.pk).missing, 4)

    def test_department_permissions_and_web_issue_return(self):
        with self.assertRaises(PermissionDenied):
            issue(self.other_staff, uuid4(), {self.led.pk: 1}, 'ROLL01')
        response = self.client.post(reverse('issue'), {'token': uuid4(), 'roll': 'ROLL01', 'codes': f'{self.led.barcode}\n{self.led.barcode}\n{self.led.barcode}', 'department': self.other_dept.pk, 'expected_return_date': _DUE.isoformat()})
        self.assertRedirects(response, reverse('inventory'))
        self.assertEqual(Borrowing.objects.get().quantity, 3)
        loan = Borrowing.objects.get()
        response = self.client.post(reverse('return'), {'token': uuid4(), 'borrowing_id': loan.pk, 'received': 2, 'damaged': 0, 'close_issue': 'on'})
        self.assertRedirects(response, reverse('detail', args=[self.led.pk]))
        self.assertEqual(Borrowing.objects.get().missing, 1)
        self.client.force_login(self.other_staff)
        self.assertEqual(self.client.get(reverse('detail', args=[self.led.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('return'), {'borrowing_id': loan.pk}).status_code, 404)
        self.assertNotContains(self.client.get(reverse('history')), 'ROLL01')

    def test_consumables_use_same_barcode_and_quantity_without_loan(self):
        batteries = receive(self.staff, uuid4(), 'Batteries', 20, stock_type='consumable')
        result = issue(self.staff, uuid4(), {batteries.pk: 4}, 'ROLL01')
        batteries.refresh_from_db(); self.assertEqual(batteries.available, 16)
        self.assertIsNone(result[batteries.pk][0])
        self.assertEqual(result[batteries.pk][1].action, 'consume')

    def test_receipt_forms_permissions_and_csrf(self):
        response = self.client.post(reverse('register_stock'), {'token': uuid4(), 'name': 'Monitor', 'quantity': 7, 'stock_type': 'reusable', 'unit': 'units', 'condition': 'Good', 'location': 'Room 1'})
        self.assertEqual(response.status_code, 302)
        monitor = Component.objects.get(name='Monitor')
        self.assertEqual(monitor.available, 7)
        self.assertEqual(monitor.department_id, self.department.pk)
        secure = Client(enforce_csrf_checks=True); secure.force_login(self.staff)
        self.assertEqual(secure.post(reverse('issue'), {}).status_code, 403)


    def test_catalogue_creation_receipt_replay_and_normalized_type_identity(self):
        response = self.client.post(reverse('catalog_add', args=['component']), {
            'token': uuid4(), 'name': 'Green LED', 'stock_type': 'reusable', 'unit': 'pcs', 'minimum_stock_level': 10,
        })
        self.assertRedirects(response, reverse('catalog'))
        component = Component.objects.get(name='Green LED')
        self.assertTrue(component.barcode.startswith('TYP-'))
        token = uuid4()
        receive(self.staff, token, ' green   LED ', 7)
        with self.assertRaises(IntegrityError):
            receive(self.staff, token, 'Green LED', 7)
        component.refresh_from_db()
        self.assertEqual(component.available, 7)
        self.assertEqual(Component.objects.filter(item_type=component.item_type, department=self.department).count(), 1)

    def test_demo_seed_uses_quantity_balances_and_is_repeat_safe(self):
        from django.core.management import call_command
        from io import StringIO
        call_command('seed_demo_inventory', department_codes=['ME'], stdout=StringIO())
        demo = Component.objects.filter(department=self.other_dept, name__startswith='DEMO ')
        self.assertEqual(demo.count(), 9)
        before = list(demo.order_by('pk').values_list('pk', 'available', 'blocked'))
        self.assertEqual(sum(value[1] for value in before), 273)
        call_command('seed_demo_inventory', department_codes=['ME'], stdout=StringIO())
        self.assertEqual(list(demo.order_by('pk').values_list('pk', 'available', 'blocked')), before)
        self.assertNotIn('inventory_item', connection.introspection.table_names())


class ConcurrentQuantityTests(TransactionTestCase):
    def test_two_issues_cannot_overdraw_shared_stock(self):
        staff = make_staff('concurrent-quantity')
        component = receive(staff, uuid4(), 'Monitor', 3)
        barrier = Barrier(2)
        def attempt(_):
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                issue(staff, uuid4(), {component.pk: 2}, 'ROLL01', due_date=_DUE)
                return 'issued'
            except ValidationError:
                return 'insufficient'
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(attempt, [1, 2]))
        self.assertCountEqual(outcomes, ['issued', 'insufficient'])
        component.refresh_from_db(); self.assertEqual(component.available, 1)
        self.assertEqual(Borrowing.objects.count(), 1)

    def test_simultaneous_returns_cannot_restock_a_closed_issue_twice(self):
        staff = make_staff('concurrent-return')
        component = receive(staff, uuid4(), 'Keyboard', 3, unit='units')
        loan = issue(staff, uuid4(), {component.pk: 2}, 'ROLL01', due_date=_DUE)[component.pk][0]
        barrier = Barrier(2)
        def attempt(_):
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                accept_return(staff, uuid4(), loan.pk, 2)
                return 'returned'
            except ValidationError:
                return 'closed'
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(attempt, [1, 2]))
        self.assertCountEqual(outcomes, ['returned', 'closed'])
        component.refresh_from_db(); self.assertEqual(component.available, 3)
        self.assertEqual(Event.objects.filter(action='return').count(), 1)
