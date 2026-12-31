from datetime import date as _d, timedelta as _td
_DUE = _d.today() + _td(days=7)
from importlib import import_module
from types import SimpleNamespace
from uuid import uuid4
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, IntegrityError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from accounts.services import submit_requester_signup
from inventory.models import Component, Department
from inventory.quantity import receive
from inventory.test_support import make_staff
from .cart import add_item, checkout
from .models import Cart, CancelledUnits, RequestCancellation, RequestLine, StockRequest
from .services import cancel_units, create_request, handle_request, requests_for


class DepartmentSplitTests(TestCase):
    def setUp(self):
        self.cse = Department.objects.create(code='CSE',name='Computer Science')
        self.me = Department.objects.create(code='ME',name='Mechanical Engineering')
        self.cse_staff = make_staff('cse-split',department=self.cse)
        self.me_staff = make_staff('me-split',department=self.me)
        self.admin = get_user_model().objects.create_superuser('split-admin',password='Admin-pass-2026')
        self.owner = submit_requester_signup('Student','SPLIT01','CSE','split@iitbhilai.ac.in','B.Tech','Student-pass-2026')
        self.led = receive(self.cse_staff,uuid4(),'CSE LED',100)
        self.keyboard = receive(self.cse_staff,uuid4(),'CSE Keyboard',10,unit='units')
        self.tool = receive(self.me_staff,uuid4(),'ME Tool',12,unit='units')
        self.selections = [(self.led.pk,7),(self.tool.pk,3),(self.keyboard.pk,2)]

    def test_submission_splits_lines_and_staff_queues_with_no_foreign_item_leaks(self):
        root = create_request(self.owner.user,uuid4(),self.selections,'Shared practical',expected_return_date=_DUE)
        parts = StockRequest.objects.filter(submission_group=root.submission_group)
        self.assertEqual(parts.count(),2)
        cse,me = parts.get(department=self.cse),parts.get(department=self.me)
        self.assertEqual(set(cse.lines.values_list('component_id','quantity')),{(self.led.pk,7),(self.keyboard.pk,2)})
        self.assertEqual(list(me.lines.values_list('component_id','quantity')),[(self.tool.pk,3)])
        self.assertEqual(cse.notes,me.notes)
        self.assertEqual(set(requests_for(self.cse_staff)),{cse})
        self.assertEqual(set(requests_for(self.me_staff)),{me})
        for staff,mine,foreign,hidden in [(self.cse_staff,cse,me,self.tool),(self.me_staff,me,cse,self.led)]:
            self.client.force_login(staff)
            page = self.client.get(reverse('staff_requests'))
            self.assertContains(page,mine.reference)
            self.assertNotContains(page,foreign.reference)
            self.assertNotContains(page,hidden.name)
            self.assertEqual(self.client.post(reverse('staff_handle_request',args=[foreign.pk]),{'decision':'fulfill'}).status_code,404)
        for user in [self.owner.user,self.admin]:
            self.client.force_login(user)
            page=self.client.get(reverse('my_requests') if user==self.owner.user else reverse('staff_requests'))
            for part in parts:
                self.assertContains(page,part.reference)
                self.assertContains(page,part.department.name)

    def test_each_department_can_issue_or_reject_its_part_independently(self):
        root=create_request(self.owner.user,uuid4(),self.selections,expected_return_date=_DUE)
        cse=StockRequest.objects.get(submission_group=root.submission_group,department=self.cse)
        me=StockRequest.objects.get(submission_group=root.submission_group,department=self.me)
        handle_request(self.cse_staff,cse.pk,'fulfill')
        me.refresh_from_db();self.assertEqual(me.status,'pending')
        self.assertEqual(Component.objects.get(pk=self.tool.pk).available,12)
        handle_request(self.me_staff,me.pk,'reject','Not required')
        self.assertEqual(Component.objects.get(pk=self.led.pk).available,93)
        self.assertEqual(Component.objects.get(pk=self.keyboard.pk).available,8)
        self.assertEqual(Component.objects.get(pk=self.tool.pk).available,12)
        with self.assertRaises(PermissionDenied):handle_request(self.me_staff,cse.pk,'fulfill')

    def test_requester_unit_cancellation_does_not_change_other_department_part(self):
        root=create_request(self.owner.user,uuid4(),self.selections,expected_return_date=_DUE)
        cse=StockRequest.objects.get(submission_group=root.submission_group,department=self.cse)
        me=StockRequest.objects.get(submission_group=root.submission_group,department=self.me)
        line=cse.lines.get(component=self.led)
        cancel_units(self.owner.user,cse.pk,uuid4(),{line.pk:2})
        self.assertEqual(me.lines.get().remaining_quantity,3)
        handle_request(self.cse_staff,cse.pk,'fulfill')
        handle_request(self.me_staff,me.pk,'fulfill')
        self.assertEqual(Component.objects.get(pk=self.led.pk).available,95)
        self.assertEqual(Component.objects.get(pk=self.tool.pk).available,9)

    def test_cart_checkout_confirms_both_references_and_repeat_is_rejected(self):
        for pk,amount in self.selections:add_item(self.owner.user,uuid4(),pk,amount)
        cart=Cart.objects.get(requester=self.owner);token=cart.revision
        self.client.force_login(self.owner.user)
        response=self.client.post(reverse('cart_checkout'),{'token':token,'notes':'Split these','expected_return_date':_DUE.isoformat()},follow=True)
        self.assertEqual(StockRequest.objects.count(),2)
        for part in StockRequest.objects.all():self.assertContains(response,part.reference)
        self.assertFalse(cart.lines.exists())
        self.assertContains(self.client.post(reverse('cart_checkout'),{'token':token},follow=True),'already submitted')
        self.assertEqual(StockRequest.objects.count(),2)
        self.assertEqual(Component.objects.get(pk=self.led.pk).available,100)

    def test_invalid_stock_and_replayed_submission_cannot_create_extra_parts(self):
        with self.assertRaises(ValidationError):create_request(self.owner.user,uuid4(),[(self.led.pk,5),(self.tool.pk,13)])
        self.assertFalse(StockRequest.objects.exists())
        token=uuid4();create_request(self.owner.user,token,self.selections,expected_return_date=_DUE)
        with self.assertRaises(IntegrityError):create_request(self.owner.user,token,self.selections,expected_return_date=_DUE)
        self.assertEqual(StockRequest.objects.count(),2)
        self.assertEqual(RequestLine.objects.count(),3)

    def test_old_pending_mixed_request_migration_preserves_cancellation_audit(self):
        old=StockRequest.objects.create(requester=self.owner,token=uuid4(),notes='Old mixed request')
        first=RequestLine.objects.create(request=old,component=self.led,quantity=10,cancelled_quantity=2)
        second=RequestLine.objects.create(request=old,component=self.tool,quantity=3,cancelled_quantity=1)
        action=RequestCancellation.objects.create(request=old,user=self.owner.user,token=uuid4())
        CancelledUnits.objects.create(cancellation=action,line=first,quantity=2)
        CancelledUnits.objects.create(cancellation=action,line=second,quantity=1)
        timestamp=old.created_at;cancel_time=action.created_at;token=old.token
        migration=import_module('requisitions.migrations.0009_split_pending_department_requests')
        migration.split_pending(apps,SimpleNamespace(connection=connection))
        old.refresh_from_db();second.refresh_from_db()
        self.assertEqual(old.department_id,self.cse.pk)
        self.assertEqual(old.token,token)
        self.assertEqual(old.submission_group,token)
        child=StockRequest.objects.get(pk=second.request_id)
        self.assertEqual(child.department_id,self.me.pk)
        self.assertEqual(child.notes,old.notes)
        self.assertEqual(child.created_at,timestamp)
        self.assertEqual(child.submission_group,old.submission_group)
        for part,line,amount in [(old,first,2),(child,second,1)]:
            audit=part.cancellations.get()
            self.assertEqual(audit.user_id,self.owner.user_id)
            self.assertEqual(audit.created_at,cancel_time)
            self.assertEqual(audit.lines.get().line_id,line.pk)
            self.assertEqual(audit.lines.get().quantity,amount)
        self.client.force_login(self.owner.user)
        response=self.client.post(reverse('requester_cancel_units',args=[old.pk]),{
            'token':uuid4(),f'line_{first.pk}':1,f'line_{second.pk}':1,
        },follow=True)
        self.assertContains(response,'The request items have changed')
        first.refresh_from_db(); self.assertEqual(first.cancelled_quantity,2)
        migration.split_pending(apps,SimpleNamespace(connection=connection))
        self.assertEqual(StockRequest.objects.count(),2)
        self.assertEqual(RequestCancellation.objects.count(),2)
        self.assertEqual(Component.objects.get(pk=self.led.pk).available,100)

    def test_migration_closes_exhausted_parts_and_leaves_completed_history_intact(self):
        old=StockRequest.objects.create(requester=self.owner,token=uuid4())
        RequestLine.objects.create(request=old,component=self.led,quantity=4)
        line=RequestLine.objects.create(request=old,component=self.tool,quantity=2,cancelled_quantity=2)
        action=RequestCancellation.objects.create(request=old,user=self.owner.user,token=uuid4())
        CancelledUnits.objects.create(cancellation=action,line=line,quantity=2)
        completed=StockRequest.objects.create(requester=self.owner,token=uuid4(),status='fulfilled',handled_by=self.admin,handled_at=timezone.now())
        RequestLine.objects.create(request=completed,component=self.led,quantity=1)
        RequestLine.objects.create(request=completed,component=self.tool,quantity=1)
        import_module('requisitions.migrations.0009_split_pending_department_requests').split_pending(apps,SimpleNamespace(connection=connection))
        line.refresh_from_db()
        self.assertEqual(line.request.status,'cancelled')
        self.assertEqual(line.request.cancelled_at,action.created_at)
        completed.refresh_from_db()
        self.assertEqual(completed.status,'fulfilled')
        self.assertEqual(completed.lines.count(),2)
        self.assertEqual(completed.handled_by,self.admin)
