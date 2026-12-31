from datetime import date as _d, timedelta as _td
_DUE = _d.today() + _td(days=7)
from uuid import uuid4
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.test import Client, TestCase
from django.urls import reverse
from accounts.services import submit_requester_signup
from inventory.models import Borrowing, Department, Event
from inventory.quantity import receive, issue
from inventory.test_support import make_staff
from .cart import add_item, update_item, remove_item, checkout
from .models import Cart, CartLine, StockRequest
from .services import create_request, handle_request, cancel_request, cancel_all_requests


class QuantityRequesterTests(TestCase):
    def setUp(self):
        self.staff = make_staff('request-quantity')
        self.owner = submit_requester_signup('Student', 'QTY01', 'CSE', 'qty@iitbhilai.ac.in', 'B.Tech', 'Student-pass-2026')
        self.other = submit_requester_signup('Other', 'QTY02', 'CSE', 'otherqty@iitbhilai.ac.in', 'B.Tech', 'Student-pass-2026')
        self.led = receive(self.staff, uuid4(), 'Red LED', 100)
        self.keyboard = receive(self.staff, uuid4(), 'Keyboard', 12, unit='units')
        self.client.force_login(self.owner.user)

    def test_cart_uses_individual_quantities_repeated_add_and_autosave(self):
        token = uuid4()
        line = add_item(self.owner.user, token, self.led.pk, 3)
        with self.assertRaises(IntegrityError):
            add_item(self.owner.user, token, self.led.pk, 3)
        add_item(self.owner.user, uuid4(), self.led.pk, 2)
        self.assertEqual(CartLine.objects.get().quantity, 5)
        response = self.client.post(reverse('cart_update', args=[line.pk]), {'token': uuid4(), 'quantity': 19}, follow=True, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertContains(response, self.led.barcode)
        self.assertContains(response, 'In stock')
        self.assertContains(response, 'data-autosave')
        self.assertEqual(response.context['lines'][0].quantity, 19)
        self.assertEqual(response.context['requester_cart_count'], 19)
        self.assertTrue(response.context['ready'])
        self.assertEqual(CartLine.objects.get().quantity, 19)
        self.led.refresh_from_db(); self.assertEqual(self.led.available, 100)
        remove_item(self.owner.user, uuid4(), line.pk)
        self.assertFalse(CartLine.objects.exists())

    def test_checkout_staff_fulfillment_large_and_small_same_quantity_semantics(self):
        add_item(self.owner.user, uuid4(), self.led.pk, 19)
        add_item(self.owner.user, uuid4(), self.keyboard.pk, 3)
        cart = Cart.objects.get(requester=self.owner)
        request = checkout(self.owner.user, cart.revision, expected_return_date=_DUE)
        self.assertEqual(set(request.lines.values_list('component_id', 'quantity')), {(self.led.pk,19),(self.keyboard.pk,3)})
        self.assertFalse(cart.lines.exists())
        self.led.refresh_from_db(); self.assertEqual(self.led.available, 100)
        handle_request(self.staff, request.pk, 'fulfill')
        self.led.refresh_from_db(); self.keyboard.refresh_from_db()
        self.assertEqual((self.led.available,self.keyboard.available),(81,9))
        self.assertEqual(set(Borrowing.objects.values_list('quantity', flat=True)), {19,3})
        self.assertEqual(request.lines.filter(borrowing__isnull=False).count(),2)
        with self.assertRaises(ValidationError):
            handle_request(self.staff, request.pk, 'fulfill')

    def test_stale_stock_aborts_entire_request_issue(self):
        request = create_request(self.owner.user, uuid4(), [(self.led.pk,90),(self.keyboard.pk,3)], expected_return_date=_DUE)
        issue(self.staff, uuid4(), {self.led.pk:20}, 'OTHER', due_date=_DUE)
        before = Event.objects.count()
        with self.assertRaises(ValidationError):
            handle_request(self.staff, request.pk, 'fulfill')
        self.keyboard.refresh_from_db(); self.assertEqual(self.keyboard.available,12)
        self.assertEqual(Event.objects.count(),before)
        request.refresh_from_db(); self.assertEqual(request.status,'pending')

    def test_limits_out_of_stock_buttons_and_all_department_catalogue(self):
        for amount, label in [(100,'In stock'),(9,'Few stocks'),(1,'Few stocks'),(0,'Out of stock')]:
            type(self.led).objects.filter(pk=self.led.pk).update(available=amount)
            response = self.client.get(reverse('requester_stock'), {'q': self.led.barcode})
            self.assertContains(response,label)
            if not amount:
                self.assertContains(response, 'disabled')
                with self.assertRaises(ValidationError):
                    add_item(self.owner.user,uuid4(),self.led.pk,1)
        dept = Department.objects.create(code='OTHER',name='Other department')
        other_staff = make_staff('other-quantity',department=dept)
        remote = receive(other_staff,uuid4(),'Monitor',4,unit='units')
        self.assertContains(self.client.get(reverse('requester_stock')),remote.name)
        line = add_item(self.owner.user,uuid4(),remote.pk,2)
        self.assertEqual(line.component_id,remote.pk)

    def test_request_now_custom_request_and_private_cart(self):
        own = add_item(self.owner.user,uuid4(),self.led.pk,2)
        other = add_item(self.other.user,uuid4(),self.keyboard.pk,1)
        response = self.client.post(reverse('request_now',args=[self.keyboard.pk]),{'token':uuid4(),'quantity':3,'expected_return_date':_DUE.isoformat()},follow=True)
        self.assertContains(response,'My requests')
        self.assertEqual(StockRequest.objects.get().lines.get().quantity,3)
        self.assertEqual(CartLine.objects.get(pk=own.pk).quantity,2)
        self.assertEqual(self.client.post(reverse('cart_update',args=[other.pk]),{'token':uuid4(),'quantity':2}).status_code,404)
        self.assertNotContains(self.client.get(reverse('view_cart')),self.keyboard.barcode)
        response=self.client.post(reverse('new_request'),{'token':uuid4(),'expected_return_date':_DUE.isoformat(),'lines-TOTAL_FORMS':1,'lines-INITIAL_FORMS':0,'lines-MAX_NUM_FORMS':10,'lines-0-item':self.led.pk,'lines-0-quantity':7})
        self.assertRedirects(response,reverse('my_requests'))
        self.assertEqual(StockRequest.objects.first().lines.get().quantity,7)

    def test_stale_cart_and_failed_checkout_preserve_cart(self):
        line=add_item(self.owner.user,uuid4(),self.led.pk,5)
        cart=Cart.objects.get(requester=self.owner)
        old=cart.revision
        update_item(self.owner.user,uuid4(),line.pk,10)
        with self.assertRaises(ValidationError): checkout(self.owner.user,old)
        issue(self.staff,uuid4(),{self.led.pk:95},'OTHER',due_date=_DUE)
        cart.refresh_from_db()
        with self.assertRaises(ValidationError): checkout(self.owner.user,cart.revision)
        self.assertEqual(CartLine.objects.get().quantity,10)
        self.assertFalse(self.client.get(reverse('view_cart')).context['ready'])
        self.assertFalse(StockRequest.objects.exists())

    def test_cancel_and_bulk_cancel_preserve_history_and_stock(self):
        mine=create_request(self.owner.user,uuid4(),[(self.led.pk,3)],expected_return_date=_DUE)
        other=create_request(self.other.user,uuid4(),[(self.led.pk,3)],expected_return_date=_DUE)
        self.assertEqual(self.client.post(reverse('requester_cancel',args=[other.pk])).status_code,404)
        cancel_request(self.owner.user,mine.pk)
        for _ in range(21): create_request(self.owner.user,uuid4(),[(self.led.pk,1)],expected_return_date=_DUE)
        self.assertEqual(cancel_all_requests(self.owner.user),21)
        self.assertEqual(cancel_all_requests(self.owner.user),0)
        other.refresh_from_db(); self.assertEqual(other.status,'pending')
        self.assertEqual(mine.lines.count(),1)
        with self.assertRaises(ValidationError): handle_request(self.staff,mine.pk,'fulfill')
        self.led.refresh_from_db(); self.assertEqual(self.led.available,100)
        self.assertContains(self.client.get(reverse('my_requests')),'Cancelled by you')

    def test_department_issue_scope_splits_mixed_requests(self):
        from django.contrib.auth import get_user_model
        dept=Department.objects.create(code='ME',name='Mechanical')
        other_staff=make_staff('me-quantity',department=dept)
        remote=receive(other_staff,uuid4(),'Red LED',9)
        self.assertEqual(remote.barcode,self.led.barcode)
        request=create_request(self.owner.user,uuid4(),[(self.led.pk,2),(remote.pk,3)],expected_return_date=_DUE)
        parts = StockRequest.objects.filter(submission_group=request.submission_group)
        self.assertEqual(parts.count(), 2)
        mine = parts.get(department=self.staff.staff_profile.department)
        theirs = parts.get(department=dept)
        with self.assertRaises(PermissionDenied): handle_request(self.staff,theirs.pk,'fulfill')
        handle_request(self.staff,mine.pk,'fulfill')
        handle_request(other_staff,theirs.pk,'fulfill')
        self.led.refresh_from_db(); remote.refresh_from_db()
        self.assertEqual((self.led.available,remote.available),(98,6))

    def test_requester_cannot_issue_and_csrf_is_enforced(self):
        self.assertEqual(self.client.get(reverse('issue')).status_code,403)
        self.assertEqual(self.client.get(reverse('register_stock')).status_code,403)
        secure=Client(enforce_csrf_checks=True); secure.force_login(self.owner.user)
        for name,args in [('cart_add',[self.led.pk]),('request_now',[self.led.pk]),('requester_cancel_all',[])]:
            self.assertEqual(secure.post(reverse(name,args=args),{'token':uuid4(),'quantity':1}).status_code,403)
