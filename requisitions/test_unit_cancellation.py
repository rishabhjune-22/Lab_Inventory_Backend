from datetime import date as _d, timedelta as _td
_DUE = _d.today() + _td(days=7)
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
from django.core.exceptions import ValidationError
from django.db import close_old_connections, IntegrityError
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from accounts.services import submit_requester_signup
from inventory.models import Borrowing, Component, Event
from inventory.quantity import receive
from inventory.test_support import make_staff
from .models import RequestCancellation, StockRequest
from .services import cancel_all_requests, cancel_request, cancel_units, create_request, handle_request


class UnitCancellationTests(TestCase):
    def setUp(self):
        self.staff = make_staff('unit-cancel-staff')
        self.owner = submit_requester_signup('Student', 'UNIT01', 'CSE', 'unit1@iitbhilai.ac.in', 'B.Tech', 'Student-pass-2026')
        self.other = submit_requester_signup('Other', 'UNIT02', 'CSE', 'unit2@iitbhilai.ac.in', 'B.Tech', 'Student-pass-2026')
        self.led = receive(self.staff, uuid4(), 'Red LED', 100)
        self.keyboard = receive(self.staff, uuid4(), 'Keyboard', 12, unit='units')
        self.request = create_request(self.owner.user, uuid4(), [(self.led.pk,10),(self.keyboard.pk,3)], expected_return_date=_DUE)
        self.led_line = self.request.lines.get(component=self.led)
        self.keyboard_line = self.request.lines.get(component=self.keyboard)
        self.url = reverse('requester_cancel_units', args=[self.request.pk])
        self.client.force_login(self.owner.user)

    def test_multi_item_partial_cancellation_preserves_originals_and_issues_remaining_only(self):
        before = Event.objects.count()
        response = self.client.post(self.url, {
            'token': uuid4(), f'line_{self.led_line.pk}': 3, f'line_{self.keyboard_line.pk}': 1,
        }, follow=True, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertContains(response, '4 units cancelled')
        self.assertContains(response, 'Cancellation history')
        self.assertContains(response, 'Cancel selected units')
        self.led_line.refresh_from_db(); self.keyboard_line.refresh_from_db(); self.request.refresh_from_db()
        self.assertEqual((self.led_line.quantity,self.led_line.cancelled_quantity,self.led_line.remaining_quantity),(10,3,7))
        self.assertEqual((self.keyboard_line.quantity,self.keyboard_line.cancelled_quantity,self.keyboard_line.remaining_quantity),(3,1,2))
        self.assertEqual(self.request.status,'pending')
        self.assertIsNone(self.request.cancelled_at)
        self.assertEqual(Event.objects.count(),before)
        self.assertEqual(Component.objects.get(pk=self.led.pk).available,100)
        cancellation=self.request.cancellations.get()
        self.assertEqual(cancellation.user,self.owner.user)
        self.assertEqual(cancellation.lines.count(),2)
        self.client.force_login(self.staff)
        queue=self.client.get(reverse('staff_requests'))
        self.assertContains(queue,'Cancellation history')
        self.assertNotContains(queue,'Cancel selected units')
        handle_request(self.staff,self.request.pk,'fulfill')
        self.assertEqual(Component.objects.get(pk=self.led.pk).available,93)
        self.assertEqual(Component.objects.get(pk=self.keyboard.pk).available,10)
        self.assertEqual(set(Borrowing.objects.values_list('quantity',flat=True)),{7,2})

    def test_staff_and_superadmin_hide_cancelled_rows_but_keep_history(self):
        from django.contrib.auth import get_user_model
        admin = get_user_model().objects.create_superuser('row-visibility-admin', password='Admin-pass-2026')
        cancel_units(self.owner.user, self.request.pk, uuid4(), {self.led_line.pk: 10, self.keyboard_line.pk: 1})
        for user in [self.staff, admin]:
            self.client.force_login(user)
            response = self.client.get(reverse('staff_requests'))
            self.assertNotContains(response, self.led.barcode)
            self.assertContains(response, self.keyboard.barcode)
            self.assertContains(response, 'Cancellation history')
            self.assertContains(response, '10 pcs of Red LED')
            self.assertEqual([line.pk for line in response.context['page'][0].visible_lines], [self.keyboard_line.pk])
        cancel_request(self.owner.user, self.request.pk)
        response = self.client.get(reverse('staff_requests'), {'status': 'cancelled'})
        self.assertContains(response, 'Cancellation history')
        self.assertNotContains(response, '<table>')
        self.assertNotContains(response, 'Issue requested items</button>')
        self.client.force_login(self.owner.user)
        response = self.client.get(reverse('my_requests'))
        self.assertNotContains(response, self.led.barcode)
        self.assertNotContains(response, self.keyboard.barcode)
        self.assertNotContains(response, '<table>')
        self.assertContains(response, 'Cancellation history')

    def test_requester_hides_cancelled_rows_and_controls_but_keeps_partial_rows(self):
        cancel_units(self.owner.user, self.request.pk, uuid4(), {self.led_line.pk: 10, self.keyboard_line.pk: 1})
        response = self.client.get(reverse('my_requests'))
        self.assertNotContains(response, self.led.barcode)
        self.assertContains(response, self.keyboard.barcode)
        self.assertContains(response, '10 pcs of Red LED')
        self.assertContains(response, 'Cancellation history')
        requisition = response.context['page'][0]
        self.assertEqual([line.pk for line in requisition.visible_lines], [self.keyboard_line.pk])
        self.assertEqual(requisition.visible_lines[0].remaining_quantity, 2)
        self.assertNotIn(f'line_{self.led_line.pk}', requisition.cancel_units_form.fields)
        self.assertIn(f'line_{self.keyboard_line.pk}', requisition.cancel_units_form.fields)

    def test_fully_cancelled_item_is_excluded_even_if_now_out_of_stock(self):
        cancel_units(self.owner.user,self.request.pk,uuid4(),{self.led_line.pk:10})
        Component.objects.filter(pk=self.led.pk).update(available=0)
        handle_request(self.staff,self.request.pk,'fulfill')
        self.led_line.refresh_from_db()
        self.assertIsNone(self.led_line.borrowing_id)
        self.assertIsNone(self.led_line.event_id)
        self.assertEqual(Borrowing.objects.get().component_id,self.keyboard.pk)
        self.assertEqual(Borrowing.objects.get().quantity,3)

    def test_cancelling_all_remaining_units_closes_request_and_preserves_history(self):
        cancel_units(self.owner.user,self.request.pk,uuid4(),{self.led_line.pk:4})
        cancel_units(self.owner.user,self.request.pk,uuid4(),{self.led_line.pk:6,self.keyboard_line.pk:3})
        self.request.refresh_from_db()
        self.assertEqual(self.request.status,'cancelled')
        self.assertIsNotNone(self.request.cancelled_at)
        self.assertIsNone(self.request.handled_by_id)
        self.assertEqual(self.request.cancellations.count(),2)
        self.assertEqual(sum(line.remaining_quantity for line in self.request.lines.all()),0)
        with self.assertRaises(ValidationError): handle_request(self.staff,self.request.pk,'fulfill')
        response=self.client.get(reverse('my_requests'))
        self.assertNotContains(response,'Cancel selected units')
        self.assertContains(response,'Cancellation history')

    def test_invalid_batch_is_atomic_and_duplicates_cannot_cancel_twice(self):
        for selections in [{}, {self.led_line.pk:0}, {self.led_line.pk:-1}, {self.led_line.pk:1.5}, {self.led_line.pk:True}, {self.led_line.pk:2,self.keyboard_line.pk:4}]:
            with self.assertRaises(ValidationError): cancel_units(self.owner.user,self.request.pk,uuid4(),selections)
        self.assertFalse(RequestCancellation.objects.exists())
        self.led_line.refresh_from_db(); self.assertEqual(self.led_line.cancelled_quantity,0)
        token=uuid4()
        cancel_units(self.owner.user,self.request.pk,token,{self.led_line.pk:2})
        with self.assertRaises(IntegrityError): cancel_units(self.owner.user,self.request.pk,token,{self.led_line.pk:2})
        self.led_line.refresh_from_db(); self.assertEqual(self.led_line.cancelled_quantity,2)
        with self.assertRaises(ValidationError): cancel_units(self.owner.user,self.request.pk,uuid4(),{self.led_line.pk:9})
        self.assertEqual(self.request.cancellations.count(),1)

    def test_ownership_foreign_lines_roles_post_and_csrf(self):
        other_request=create_request(self.other.user,uuid4(),[(self.led.pk,3)],expected_return_date=_DUE)
        foreign_line=other_request.lines.get()
        with self.assertRaises(ValidationError): cancel_units(self.owner.user,self.request.pk,uuid4(),{self.led_line.pk:1,foreign_line.pk:1})
        self.assertEqual(self.client.get(self.url).status_code,405)
        secure=Client(enforce_csrf_checks=True); secure.force_login(self.owner.user)
        self.assertEqual(secure.post(self.url,{'token':uuid4(),f'line_{self.led_line.pk}':1}).status_code,403)
        self.client.force_login(self.other.user)
        self.assertEqual(self.client.post(self.url,{}).status_code,404)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(self.url,{}).status_code,403)
        self.client.logout()
        self.assertEqual(self.client.post(self.url,{}).status_code,302)
        self.assertFalse(RequestCancellation.objects.exists())

    def test_closed_requests_cannot_be_partially_cancelled(self):
        for decision in ['fulfill','reject']:
            request=create_request(self.owner.user,uuid4(),[(self.keyboard.pk,1)],expected_return_date=_DUE)
            line=request.lines.get()
            handle_request(self.staff,request.pk,decision)
            with self.assertRaises(ValidationError): cancel_units(self.owner.user,request.pk,uuid4(),{line.pk:1})
            line.refresh_from_db(); self.assertEqual(line.cancelled_quantity,0)

    def test_whole_and_bulk_cancellation_account_for_remaining_units_after_partial(self):
        cancel_units(self.owner.user,self.request.pk,uuid4(),{self.led_line.pk:2})
        cancel_request(self.owner.user,self.request.pk)
        self.led_line.refresh_from_db(); self.assertEqual(self.led_line.cancelled_quantity,10)
        totals=sum(entry.quantity for action in self.request.cancellations.all() for entry in action.lines.all())
        self.assertEqual(totals,13)
        request=create_request(self.owner.user,uuid4(),[(self.led.pk,4)],expected_return_date=_DUE)
        line=request.lines.get()
        cancel_units(self.owner.user,request.pk,uuid4(),{line.pk:1})
        self.assertEqual(cancel_all_requests(self.owner.user),1)
        self.assertEqual(cancel_all_requests(self.owner.user),0)
        line.refresh_from_db(); self.assertEqual(line.cancelled_quantity,4)

    def test_form_limits_zero_selection_and_repeated_submission(self):
        page=self.client.get(reverse('my_requests'))
        self.assertContains(page,'Cancel units from this request')
        for amount in [0,-1,11]:
            self.client.post(self.url,{'token':uuid4(),f'line_{self.led_line.pk}':amount})
        self.assertFalse(RequestCancellation.objects.exists())
        token=uuid4()
        self.client.post(self.url,{'token':token,f'line_{self.led_line.pk}':1})
        self.assertContains(self.client.post(self.url,{'token':token,f'line_{self.led_line.pk}':1},follow=True),'already submitted')
        self.led_line.refresh_from_db(); self.assertEqual(self.led_line.cancelled_quantity,1)


class ConcurrentUnitCancellationTests(TransactionTestCase):
    def test_simultaneous_cancellation_cannot_exceed_requested_units(self):
        staff=make_staff('concurrent-unit-cancel')
        owner=submit_requester_signup('Student','RACE01','CSE','unitrace@iitbhilai.ac.in','B.Tech','Student-pass-2026')
        component=receive(staff,uuid4(),'Keyboard',5,unit='units')
        request=create_request(owner.user,uuid4(),[(component.pk,5)],expected_return_date=_DUE)
        line=request.lines.get()
        barrier=Barrier(2)
        def attempt(_):
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                cancel_units(owner.user,request.pk,uuid4(),{line.pk:4})
                return 'cancelled'
            except ValidationError:
                return 'insufficient'
            finally: close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(attempt,[1,2]))
        self.assertCountEqual(results,['cancelled','insufficient'])
        line.refresh_from_db(); self.assertEqual(line.cancelled_quantity,4)
        self.assertEqual(RequestCancellation.objects.count(),1)
        self.assertEqual(Component.objects.get(pk=component.pk).available,5)

    def test_cancellation_racing_issue_never_issues_cancelled_units(self):
        staff=make_staff('cancel-issue-race')
        owner=submit_requester_signup('Student','RACE02','CSE','unitissuerace@iitbhilai.ac.in','B.Tech','Student-pass-2026')
        component=receive(staff,uuid4(),'Red LED',100)
        request=create_request(owner.user,uuid4(),[(component.pk,10)],expected_return_date=_DUE)
        line=request.lines.get()
        barrier=Barrier(2)
        def attempt(cancel):
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                if cancel: cancel_units(owner.user,request.pk,uuid4(),{line.pk:3})
                else: handle_request(staff,request.pk,'fulfill')
                return 'completed'
            except ValidationError: return 'closed'
            finally: close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool: list(pool.map(attempt,[True,False]))
        line.refresh_from_db(); request.refresh_from_db()
        self.assertEqual(request.status,'fulfilled')
        self.assertIn(line.cancelled_quantity,[0,3])
        self.assertEqual(Borrowing.objects.get().quantity,10-line.cancelled_quantity)
        self.assertEqual(Component.objects.get(pk=component.pk).available,90+line.cancelled_quantity)
