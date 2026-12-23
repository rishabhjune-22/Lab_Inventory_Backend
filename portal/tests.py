from datetime import timedelta
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from accounts.models import AcademicBranch, Course, Specialization, StaffProfile, StaffAccountAction
from accounts.services import submit_signup, submit_requester_signup, review_signup
from inventory.models import Borrowing, Component, Department, Event
from inventory.quantity import receive
from inventory.test_support import make_staff
from requisitions.models import Cart, StockRequest, RequestLine
from .views import component_data

BASE='/api/portal/v1/'

class RestPortalTests(TestCase):
    password='Rest-portal-test-password-2026'
    def setUp(self):
        self.admin=get_user_model().objects.create_superuser('rest-admin',email='rest-admin@example.test',password=self.password)
        self.staff=make_staff('rest-staff',self.password)
        self.department=self.staff.staff_profile.department
        self.other_dept=Department.objects.create(code='OTHER',name='Other laboratory')
        self.other=make_staff('rest-other',self.password,self.other_dept)
        self.led=receive(self.staff,uuid4(),'Red LED',100)
        self.keyboard=receive(self.staff,uuid4(),'Keyboard',3,unit='units')
        self.foreign=receive(self.other,uuid4(),'Red LED',50)
        self.branch=AcademicBranch.objects.create(name='Computer Science',department=self.department)
        self.course=Course.objects.create(name='B.Tech')
        self.course.branches.add(self.branch)
        self.specialization=Specialization.objects.create(name='AI',course=self.course,academic_branch=self.branch)
        self.requester=submit_requester_signup('Test Student','ROLL01',self.branch,'student-rest@example.test',self.course,self.password,self.specialization).user
        self.client=APIClient();self.client.force_login(self.staff)
    def call(self,path,data=None,method='post'):
        return getattr(self.client,method)(BASE+path,data or {},format='json')
    def token(self,**kwargs):return {'token':str(uuid4()),**kwargs}
    def login_as(self,user):self.client.force_login(user)
    def issue(self,codes=None,roll='ROLL01'):
        return self.call('stock/issue/',self.token(codes=codes or self.led.barcode,roll=roll,department=self.department.pk,remarks='test'))

    def test_session_csrf_and_anonymous_access(self):
        self.client.logout()
        r=self.client.get(BASE+'session/');self.assertEqual(r.status_code,200);self.assertIsNone(r.json()['user']);self.assertTrue(r.json()['csrf'])
        for path in ('inventory/','cart/','requests/','staff/','history/','catalog/component/','labels/?ids=1'):
            self.assertEqual(self.client.get(BASE+path).status_code,403,path)
        missing=self.client.get(BASE+'not-a-resource/')
        self.assertEqual(missing.status_code,404)
        self.assertEqual(missing.headers['Content-Type'],'application/json')
        self.assertEqual(self.client.get(BASE+'options/').status_code,200)
        self.assertEqual(self.client.get(BASE+'schemas/staff-signup/').status_code,200)
        self.assertEqual(self.client.get(BASE+'schemas/receive/').status_code,403)

    def test_real_login_requires_csrf_and_accepts_email(self):
        c=APIClient(enforce_csrf_checks=True)
        failed=c.post(BASE+'auth/login/',{'username':self.staff.email,'password':self.password},format='json')
        self.assertEqual(failed.status_code,403)
        self.assertEqual(failed.headers['Content-Type'],'application/json')
        csrf=c.get(BASE+'session/').json()['csrf']
        r=c.post(BASE+'auth/login/',{'username':self.staff.email.upper(),'password':self.password},format='json',HTTP_X_CSRFTOKEN=csrf,HTTP_HOST='testserver:8000',HTTP_ORIGIN='http://testserver:8000')
        self.assertEqual(r.status_code,200,r.content);self.assertEqual(r.json()['user']['role'],'staff')
        self.assertEqual(c.post(BASE+'stock/issue/',self.token(codes=self.led.barcode,roll='R01'),format='json').status_code,403)
        csrf=c.get(BASE+'session/').json()['csrf']
        self.assertEqual(c.post(BASE+'auth/logout/',{},format='json',HTTP_X_CSRFTOKEN=csrf).status_code,200)
        self.assertIsNone(c.get(BASE+'session/').json()['user'])

    def test_pending_rejected_and_inactive_login_messages(self):
        p=submit_signup('Pending','pending-rest@example.test',self.department,'Assistant',self.password)
        self.client.logout()
        r=self.call('auth/login/',{'username':p.email,'password':self.password});self.assertEqual(r.status_code,400);self.assertIn('not approved yet',str(r.json()))
        wrong=self.call('auth/login/',{'username':p.email,'password':'wrong'});self.assertNotIn('not approved yet',str(wrong.json()))
        review_signup(self.admin,p.pk,'reject')
        self.assertIn('application was rejected',str(self.call('auth/login/',{'username':p.email,'password':self.password}).json()))

    def test_staff_signup_and_synchronized_requester_signup(self):
        self.client.logout()
        payload={'full_name':'New Staff','email':'new-rest@example.test','department':self.department.pk,'designation':'Assistant','password1':self.password,'password2':self.password,'is_superuser':True}
        r=self.call('auth/signup/staff/',payload);self.assertEqual(r.status_code,201,r.content)
        profile=StaffProfile.objects.get(email=payload['email']);self.assertFalse(profile.user.is_active);self.assertFalse(profile.user.is_superuser)
        payload={'full_name':'New Student','roll_number':'ROLL02','contact_number':'+91 9876543210','email':'new-student-rest@example.test','course':self.course.pk,'branch':self.branch.pk,'specialization':self.specialization.pk,'password1':self.password,'password2':self.password}
        r=self.call('auth/signup/requester/',payload);self.assertEqual(r.status_code,201,r.content);self.assertEqual(r.json()['user']['role'],'requester')
        self.assertEqual(self.client.get(BASE+'session/').json()['user']['roll'],'ROLL02')

    def test_requester_signup_rejects_wrong_course_branch_and_specialization(self):
        self.client.logout();other=Course.objects.create(name='M.Tech')
        r=self.call('auth/signup/requester/',{'full_name':'Bad branch','roll_number':'ROLL03','contact_number':'+91 9876543210','email':'bad-rest@example.test','course':other.pk,'branch':self.branch.pk,'specialization':self.specialization.pk,'password1':self.password,'password2':self.password})
        self.assertEqual(r.status_code,400);self.assertFalse(get_user_model().objects.filter(email='bad-rest@example.test').exists())

    def test_department_inventory_permissions_search_totals_and_schema(self):
        r=self.client.get(BASE+'inventory/');ids=[x['id'] for x in r.json()['results']];self.assertNotIn(self.foreign.pk,ids);self.assertEqual(r.json()['totals']['available'],103)
        self.assertEqual(self.client.get(BASE+f'inventory/{self.foreign.pk}/').status_code,404)
        self.assertEqual(self.client.get(BASE+'inventory/?q='+self.led.barcode).json()['count'],1)
        schema=self.client.get(BASE+'schemas/receive/').json()['fields'];dept=next(f for f in schema if f['name']=='department');self.assertTrue(dept['disabled'])
        self.login_as(self.admin);self.assertEqual(self.client.get(BASE+'inventory/').json()['count'],3)
        self.login_as(self.requester);self.assertEqual(self.client.get(BASE+'inventory/').json()['count'],3)
        for path in ('history/','borrowings/','staff/','catalog/recipient/'):
            self.assertEqual(self.client.get(BASE+path).status_code,403,path)

    def test_receive_100_units_shared_label_and_duplicate_receipt(self):
        data=self.token(name='BC547 transistor',quantity=100,stock_type='reusable',unit='pcs',condition='Good',location='Drawer',department=self.department.pk)
        r=self.call('stock/receive/',data);self.assertEqual(r.status_code,201,r.content);c=Component.objects.get(pk=r.json()['id']);self.assertEqual(c.available,100)
        self.assertEqual(self.call('stock/receive/',data).status_code,409);c.refresh_from_db();self.assertEqual(c.available,100)
        self.assertEqual(self.client.get(BASE+f'labels/?ids={c.pk}').json()[0]['barcode'],c.barcode)
        self.assertEqual(self.client.get(BASE+f'barcodes/{c.pk}.svg').status_code,200)
        self.assertEqual(self.client.get(BASE+f'barcodes/{self.foreign.pk}.svg').status_code,404)

    def test_shared_scan_issue_partial_return_missing_repair_and_closed_replay(self):
        r=self.issue(self.led.barcode+'\n'+self.led.barcode);self.assertEqual(r.status_code,200,r.content)
        self.led.refresh_from_db();self.assertEqual(self.led.available,98)
        b=Borrowing.objects.get(component=self.led);self.assertEqual(b.quantity,2)
        self.assertEqual(self.client.get(BASE+'borrowings/?roll=ROLL01').json()['count'],1)
        d=self.token(borrowing_id=b.pk,received=1,damaged=0,close_issue=True)
        self.assertEqual(self.call('stock/return/',d).status_code,200)
        b.refresh_from_db();self.assertIsNotNone(b.closed_at);self.assertEqual(b.missing,1)
        self.assertEqual(self.call('stock/return/',self.token(borrowing_id=b.pk,received=1,damaged=0,close_issue=True)).status_code,400)
        self.assertEqual(self.client.get(BASE+'history/?q=ROLL01').json()['count'],2)
        self.assertEqual(self.client.get(BASE+f'inventory/{self.led.pk}/').json()['borrowings'][0]['missing'],1)

    def test_equipment_damage_and_maintenance_are_audited(self):
        self.assertEqual(self.issue(self.keyboard.barcode).status_code,200)
        b=Borrowing.objects.get(component=self.keyboard)
        self.assertEqual(self.call('stock/return/',self.token(borrowing_id=b.pk,received=1,damaged=1,close_issue=True)).status_code,200)
        self.keyboard.refresh_from_db();self.assertEqual((self.keyboard.available,self.keyboard.blocked),(2,1))
        self.assertEqual(self.call('stock/repair/',self.token(code=self.keyboard.barcode,quantity=1,department=self.department.pk,remarks='Repaired')).status_code,200)
        self.keyboard.refresh_from_db();self.assertEqual((self.keyboard.available,self.keyboard.blocked),(3,0))

    def test_duplicate_atomic_issue_and_overstock(self):
        d=self.token(codes=self.led.barcode+' x 2',roll='ROLL01',department=self.department.pk)
        self.assertEqual(self.call('stock/issue/',d).status_code,200);self.assertEqual(self.call('stock/issue/',d).status_code,409)
        self.assertEqual(self.issue(self.led.barcode+' x 999').status_code,400)
        self.led.refresh_from_db();self.assertEqual(self.led.available,98)
        self.assertEqual(self.call('stock/issue/',self.token(codes='PKT-000001',roll='ROLL01')).status_code,400)
        self.assertEqual(self.call('stock/issue/',{'codes':self.led.barcode,'roll':'ROLL01'}).status_code,400)

    def test_cart_autosave_to_nineteen_checkout_and_request_split(self):
        self.login_as(self.requester)
        r=self.call('cart/',self.token(component=self.led.pk,quantity=1));self.assertEqual(r.status_code,201,r.content);line=r.json()['id']
        self.assertEqual(self.call(f'cart/{line}/',self.token(quantity=19),'patch').status_code,200)
        cart=self.client.get(BASE+'cart/').json();self.assertEqual(cart['total'],19);self.assertEqual(cart['lines'][0]['item']['stock_label'],'In stock')
        self.assertEqual(self.call('cart/',self.token(component=self.foreign.pk,quantity=1)).status_code,201)
        cart=self.client.get(BASE+'cart/').json();r=self.call('cart/checkout/',{'revision':cart['revision'],'notes':'Both departments'})
        self.assertEqual(r.status_code,201,r.content);self.assertEqual(len(r.json()['requests']),2)
        self.assertEqual(self.call('cart/checkout/',{'revision':cart['revision']}).status_code,400)
        self.assertEqual(self.client.get(BASE+'cart/').json()['total'],0)
        self.login_as(self.staff);r=self.client.get(BASE+'requests/');self.assertEqual(r.json()['count'],1);self.assertTrue(r.json()['results'][0]['reference'].startswith('REQ-LAB-'))
        self.login_as(self.other);self.assertEqual(self.client.get(BASE+'requests/').json()['count'],1)

    def test_cart_ownership_limits_and_stale_revision(self):
        self.login_as(self.requester);r=self.call('cart/',self.token(component=self.led.pk,quantity=1));line=r.json()['id'];old=self.client.get(BASE+'cart/').json()['revision']
        self.assertEqual(self.call(f'cart/{line}/',self.token(quantity=101),'patch').status_code,400)
        self.assertEqual(self.call(f'cart/{line}/',self.token(quantity=2),'patch').status_code,200)
        self.assertEqual(self.call('cart/checkout/',{'revision':old}).status_code,400)
        another=submit_requester_signup('Other','ROLL04',self.branch,'another-rest@example.test',self.course,self.password).user
        self.login_as(another);self.assertEqual(self.call(f'cart/{line}/',self.token(quantity=2),'patch').status_code,404)
        self.assertEqual(self.call(f'cart/{line}/',self.token(),'delete').status_code,404)

    def test_request_now_cancellation_units_all_and_audit_visibility(self):
        self.login_as(self.requester)
        r=self.call('requests/',self.token(lines=[{'component':self.led.pk,'quantity':4},{'component':self.keyboard.pk,'quantity':2}]))
        self.assertEqual(r.status_code,201,r.content);req=r.json()['requests'][0];line=req['lines'][0]
        self.assertEqual(self.call(f'requests/{req["id"]}/cancel-units/',self.token(**{f'line_{line["id"]}':True})).status_code,400)
        d=self.token(**{f'line_{line["id"]}':1});self.assertEqual(self.call(f'requests/{req["id"]}/cancel-units/',d).status_code,200)
        self.assertEqual(self.call(f'requests/{req["id"]}/cancel-units/',d).status_code,409)
        history=self.client.get(BASE+'requests/').json()['results'][0];self.assertEqual(len(history['cancellations']),1)
        self.assertEqual(self.call('requests/cancel-all/',self.token()).status_code,200)
        self.assertFalse(StockRequest.objects.filter(status='pending').exists());self.led.refresh_from_db();self.assertEqual(self.led.available,100)

    def test_staff_fulfills_only_remaining_units_and_requester_cannot_handle(self):
        self.login_as(self.requester)
        r=self.call('requests/',self.token(lines=[{'component':self.led.pk,'quantity':5}])).json()['requests'][0]
        self.assertEqual(self.call(f'requests/{r["id"]}/handle/',{'decision':'fulfill'}).status_code,403)
        self.assertEqual(self.call(f'requests/{r["id"]}/cancel-units/',self.token(**{f'line_{r["lines"][0]["id"]}':2})).status_code,200)
        self.login_as(self.other);self.assertEqual(self.call(f'requests/{r["id"]}/handle/',{'decision':'fulfill'}).status_code,403)
        self.login_as(self.staff);self.assertEqual(self.call(f'requests/{r["id"]}/handle/',{'decision':'fulfill'}).status_code,200)
        self.led.refresh_from_db();self.assertEqual(self.led.available,97)
        self.assertEqual(self.call(f'requests/{r["id"]}/handle/',{'decision':'fulfill'}).status_code,400)

    def test_catalog_and_academic_edit_permissions_and_validation(self):
        self.assertEqual(self.call('catalog/department/',self.token(name='Forbidden',code='NO')).status_code,403)
        self.login_as(self.admin)
        r=self.call('catalog/department/',self.token(name='Mechanical lab',code='ME'));self.assertEqual(r.status_code,201,r.content)
        self.assertEqual(self.call('catalog/course/',self.token(name='M.Tech',branches=[self.branch.pk],active=True)).status_code,201)
        row=self.client.get(BASE+'catalog/course/').json()['results'][-1]
        self.assertEqual(self.call(f'catalog/course/{row["id"]}/',self.token(name='M.Tech renamed',branches=[self.branch.pk],active=True),'patch').status_code,200)
        self.assertEqual(self.client.get(BASE+f'catalog/course/{row["id"]}/').json()['fields']['name'],'M.Tech renamed')
        self.assertEqual(self.call('catalog/component/',self.token(name='ESP32',stock_type='reusable',department=self.department.pk,unit='pcs',minimum_stock_level=1)).status_code,201)
        self.login_as(self.staff)
        r=self.call('catalog/recipient/',self.token(identifier='EMP01',full_name='Employee',email='emp-rest@example.test',department=self.department.pk));self.assertEqual(r.status_code,201,r.content)
        self.assertEqual(self.call('catalog/category/',self.token(name='Boards',code='BOARD')).status_code,201)

    def test_staff_management_audit_reapproval_and_session_revocation(self):
        self.login_as(self.admin);p=submit_signup('New','new-access-rest@example.test',self.department,'Assistant',self.password)
        self.assertEqual(self.call(f'staff/{p.pk}/review/',{'decision':'reject','notes':'Initial rejection'}).status_code,200)
        self.assertEqual(self.call(f'staff/{p.pk}/reapprove/',self.token(notes='Reviewed again')).status_code,200)
        self.assertEqual(self.call(f'staff/{p.pk}/deactivate/',self.token()).status_code,200)
        inactive=self.client.get(BASE+'staff/?status=inactive').json();self.assertEqual(inactive['count'],1)
        self.assertEqual(self.call(f'staff/{p.pk}/activate/',self.token()).status_code,200)
        self.assertEqual(StaffAccountAction.objects.filter(profile=p).count(),4)
        self.assertEqual(self.client.get(BASE+'staff/?status=approved').status_code,200)
        r=self.call(f'assignments/{p.user_id}/',self.token(full_name='Assigned',email=p.email,department=self.other_dept.pk,designation='Senior Assistant'));self.assertEqual(r.status_code,200,r.content)
        p.refresh_from_db();self.assertEqual(p.department_id,self.other_dept.pk)
        self.login_as(self.staff);self.assertEqual(self.call(f'staff/{p.pk}/deactivate/',self.token()).status_code,403)

    def test_shared_labels_deduplicate_and_schemas_expose_no_passwords(self):
        self.login_as(self.admin);rows=self.client.get(BASE+f'labels/?ids={self.led.pk},{self.foreign.pk}').json();self.assertEqual(len(rows),1)
        self.assertEqual(self.client.get(BASE+'labels/?ids=invalid').status_code,400)
        self.assertNotIn('password',str(self.client.get(BASE+'staff/?status=all').json()))
        fields=self.client.get(BASE+'schemas/return/').json()['fields'];self.assertEqual(next(x for x in fields if x['name']=='borrowing_id')['type'],'hidden')

    def test_consumables_use_the_same_rest_issue_without_creating_a_loan(self):
        r=self.call('stock/receive/',self.token(name='Batteries',quantity=10,stock_type='consumable',unit='pcs',condition='Good',location='Shelf',department=self.department.pk))
        self.assertEqual(r.status_code,201)
        c=Component.objects.get(pk=r.json()['id'])
        self.assertEqual(self.issue(c.barcode+' x 3').status_code,200)
        c.refresh_from_db();self.assertEqual(c.available,7)
        self.assertFalse(Borrowing.objects.filter(component=c).exists())
        self.assertEqual(Event.objects.filter(component=c,action='consume').count(),1)

    def test_existing_history_request_and_staff_page_sizes_are_preserved(self):
        Event.objects.bulk_create([Event(action='catalog',staff=self.staff,component=self.led,quantity=0) for _ in range(32)])
        self.assertEqual(len(self.client.get(BASE+'history/').json()['results']),34)
        profile=self.requester.requester_profile
        rows=StockRequest.objects.bulk_create([StockRequest(requester=profile,department=self.department,token=uuid4()) for _ in range(22)])
        RequestLine.objects.bulk_create([RequestLine(request=r,component=self.led,quantity=1) for r in rows])
        self.login_as(self.requester)
        self.assertEqual(len(self.client.get(BASE+'requests/').json()['results']),20)
        self.assertEqual(len(self.client.get(BASE+'requests/?page=2').json()['results']),2)
        users=get_user_model().objects.bulk_create([get_user_model()(username=f'pagination-{n}',email=f'pagination{n}@example.test',is_active=False) for n in range(26)])
        StaffProfile.objects.bulk_create([StaffProfile(user=u,full_name=u.username,email=u.email,department=self.department,designation='Assistant') for u in users])
        self.login_as(self.admin)
        self.assertEqual(len(self.client.get(BASE+'staff/?status=all').json()['results']),25)

    def test_partial_catalog_patch_preserves_unspecified_fields_and_requires_token(self):
        self.login_as(self.admin)
        r=self.call(f'catalog/course/{self.course.pk}/',self.token(name='B.Tech renamed'),'patch')
        self.assertEqual(r.status_code,200,r.content)
        self.course.refresh_from_db();self.assertEqual(self.course.name,'B.Tech renamed')
        self.assertTrue(self.course.active)
        self.assertEqual(list(self.course.branches.values_list('pk',flat=True)),[self.branch.pk])
        self.assertEqual(self.call(f'catalog/course/{self.course.pk}/',{'name':'Must not save'},'patch').status_code,400)
        self.course.refresh_from_db();self.assertEqual(self.course.name,'B.Tech renamed')

    def test_non_object_json_and_foreign_catalog_updates_are_rejected(self):
        r=self.client.post(BASE+'stock/issue/',[],format='json')
        self.assertEqual(r.status_code,400)
        r=self.call(f'catalog/component/{self.foreign.pk}/',self.token(name='Tampered',stock_type='reusable',unit='pcs'),'patch')
        self.assertEqual(r.status_code,404)
        self.foreign.refresh_from_db();self.assertEqual(self.foreign.name,'Red LED')
        self.login_as(self.requester)
        self.assertEqual(self.client.get(BASE+f'inventory/{self.led.pk}/').status_code,403)

    @override_settings(PORTAL_FRONTEND_URL="http://localhost:7000")
    def test_react_routes_and_legacy_compatibility_and_scanner_api(self):
        for path in ('/','/accounts/login/','/accounts/superadmin/','/requester/cart/','/issue/','/return/','/catalog/component/new/'):
            r=self.client.get(path);self.assertEqual(r.status_code,302,path);self.assertEqual(r["Location"],"http://localhost:7000"+path)
        self.assertEqual(self.client.head('/').status_code,302)
        self.assertEqual(self.client.get('/api/v1/scanner/ping/').status_code,200)
        self.assertEqual(self.client.get('/refill/').status_code,404)
        from django.urls import reverse
        self.assertTrue(reverse('inventory').startswith('/legacy/'))
        self.assertEqual(self.client.get(reverse('inventory')).status_code,200)

    def test_original_catalog_overview_preserves_role_scopes(self):
        data=self.client.get(BASE+'catalog-overview/').json()
        self.assertEqual({row['id'] for row in data['summary']},{self.led.pk,self.keyboard.pk})
        self.assertEqual([row['id'] for row in data['departments']],[self.department.pk])
        self.assertNotIn('courses',data)
        self.login_as(self.admin)
        data=self.client.get(BASE+'catalog-overview/').json()
        self.assertIn(self.foreign.pk,{row['id'] for row in data['summary']})
        self.assertIn(self.course.pk,{row['id'] for row in data['courses']})
        self.login_as(self.requester)
        self.assertEqual(self.client.get(BASE+'catalog-overview/').status_code,403)
        self.client.logout()
        self.assertEqual(self.client.get(BASE+'catalog-overview/').status_code,403)

    def test_receive_schema_returns_existing_item_types_and_scoped_component_defaults(self):
        from inventory.models import ItemType
        other_only = receive(self.other, uuid4(), 'Oscilloscope', 2, unit='units')
        data = self.client.get(BASE + 'schemas/receive/').json()
        names = [item['name'] for item in data['item_types']]
        self.assertEqual(names, ['Keyboard', 'Oscilloscope', 'Red LED'])
        self.assertTrue(all(item['barcode'].startswith('TYP-') for item in data['item_types']))
        dept_names = {(c['name'], c['department']) for c in data['existing_components']}
        self.assertEqual(dept_names, {('Red LED', str(self.department.pk)), ('Keyboard', str(self.department.pk))})
        self.assertNotIn(('Oscilloscope', str(self.other_dept.pk)), dept_names)
        keyboard = next(c for c in data['existing_components'] if c['name'] == 'Keyboard')
        self.assertEqual(keyboard['unit'], 'units')
        self.login_as(self.admin)
        admin_data = self.client.get(BASE + 'schemas/receive/').json()
        admin_pairs = {(c['name'], c['department']) for c in admin_data['existing_components']}
        self.assertIn(('Oscilloscope', str(self.other_dept.pk)), admin_pairs)
        self.assertEqual(ItemType.objects.count(), 3)
        self.assertEqual(other_only.item_type.name, 'Oscilloscope')

    def test_item_type_and_department_edit_soft_delete_restore_and_audit_logs(self):
        from inventory.models import AuditLog, ItemType
        # Staff cannot delete departments or view audit logs.
        self.assertEqual(self.call(f"catalog/department/{self.other_dept.pk}/", self.token(), "delete").status_code, 403)
        self.assertEqual(self.client.get(BASE + "audit-logs/").status_code, 403)

        # Staff edits an item type; linked components across departments update name while keeping shared barcode.
        led_type = self.led.item_type
        old_barcode = led_type.barcode
        r = self.call(f"catalog/item-type/{led_type.pk}/", self.token(name="Red LED 5mm"), "patch")
        self.assertEqual(r.status_code, 200, r.content)
        led_type.refresh_from_db(); self.led.refresh_from_db(); self.foreign.refresh_from_db()
        self.assertEqual(led_type.name, "Red LED 5mm")
        self.assertEqual(led_type.barcode, old_barcode)
        self.assertEqual(self.led.name, "Red LED 5mm")
        self.assertEqual(self.foreign.name, "Red LED 5mm")

        # Issue 1 unit before soft-deleting so we verify open loans remain returnable.
        self.assertEqual(self.issue(old_barcode).status_code, 200)
        borrowing = Borrowing.objects.get(component=self.led)

        # Soft-delete the item type: row stays in DB with is_active=False, hidden from active lists/receive/inventory.
        r = self.call(f"catalog/item-type/{led_type.pk}/", self.token(), "delete")
        self.assertEqual(r.status_code, 200, r.content)
        led_type.refresh_from_db()
        self.assertFalse(led_type.is_active)
        self.assertIsNotNone(led_type.deleted_at)
        self.assertEqual(led_type.deleted_by, self.staff)
        receive_names = [x["name"] for x in self.client.get(BASE + "schemas/receive/").json()["item_types"]]
        self.assertNotIn("Red LED 5mm", receive_names)
        inv_ids = [x["id"] for x in self.client.get(BASE + "inventory/").json()["results"]]
        self.assertNotIn(self.led.pk, inv_ids)
        overview = self.client.get(BASE + "catalog-overview/").json()
        self.assertNotIn(led_type.pk, [x["id"] for x in overview["item_types"]])
        self.assertIn(led_type.pk, [x["id"] for x in overview["archived_item_types"]])

        # Open borrowing remains visible and returnable even while item type is soft-deleted.
        self.assertEqual(self.client.get(BASE + "borrowings/?roll=ROLL01").json()["count"], 1)
        self.assertEqual(self.call("stock/return/", self.token(borrowing_id=borrowing.pk, received=1, damaged=0, close_issue=True)).status_code, 200)

        # Restore soft-deleted item type.
        r = self.call(f"catalog/item-type/{led_type.pk}/restore/", self.token())
        self.assertEqual(r.status_code, 200, r.content)
        led_type.refresh_from_db(); self.assertTrue(led_type.is_active); self.assertIsNone(led_type.deleted_at)
        self.assertIn("Red LED 5mm", [x["name"] for x in self.client.get(BASE + "schemas/receive/").json()["item_types"]])

        # Superadmin edits and soft-deletes a department, then restores it.
        self.login_as(self.admin)
        r = self.call(f"catalog/department/{self.other_dept.pk}/", self.token(name="Mechanical Lab", code="MECH", description="Updated"), "patch")
        self.assertEqual(r.status_code, 200, r.content)
        r = self.call(f"catalog/department/{self.other_dept.pk}/", self.token(), "delete")
        self.assertEqual(r.status_code, 200, r.content)
        self.other_dept.refresh_from_db()
        self.assertFalse(self.other_dept.is_active)
        self.assertNotIn(self.other_dept.pk, [d["id"] for d in self.client.get(BASE + "options/").json()["departments"]])
        self.assertNotIn(self.other_dept.pk, [d["id"] for d in self.client.get(BASE + "catalog-overview/").json()["departments"]])
        self.assertIn(self.other_dept.pk, [d["id"] for d in self.client.get(BASE + "catalog-overview/").json()["archived_departments"]])
        r = self.call(f"catalog/department/{self.other_dept.pk}/restore/", self.token())
        self.assertEqual(r.status_code, 200, r.content)
        self.other_dept.refresh_from_db(); self.assertTrue(self.other_dept.is_active)

        # Superadmin monitors comprehensive audit logs across categories.
        logs_resp = self.client.get(BASE + "audit-logs/").json()
        actions = {entry["action"] for entry in logs_resp["results"]}
        for expected in ("item_type_update", "item_type_soft_delete", "item_type_restore", "department_update", "department_soft_delete", "department_restore", "stock_issue", "stock_return"):
            self.assertIn(expected, actions)
        filtered = self.client.get(BASE + "audit-logs/?category=catalog&q=Red+LED+5mm").json()
        self.assertGreaterEqual(filtered["count"], 3)
        self.assertGreater(AuditLog.objects.count(), 0)
        self.login_as(self.requester)
        self.assertEqual(self.client.get(BASE + "audit-logs/").status_code, 403)

    def test_edit_item_type_and_component_stock_type(self):
        led_type = self.led.item_type
        self.assertEqual(led_type.stock_type, 'reusable')
        # Edit stock_type on ItemType updates the item type and linked components across departments.
        r = self.call(
            f'catalog/item-type/{led_type.pk}/',
            self.token(stock_type='consumable'),
            'patch',
        )
        self.assertEqual(r.status_code, 200, r.content)
        led_type.refresh_from_db(); self.led.refresh_from_db(); self.foreign.refresh_from_db()
        self.assertEqual(led_type.stock_type, 'consumable')
        self.assertEqual(self.led.stock_type, 'consumable')
        self.assertEqual(self.foreign.stock_type, 'consumable')
        overview = self.client.get(BASE + 'catalog-overview/').json()
        led_row = next(x for x in overview['item_types'] if x['id'] == led_type.pk)
        self.assertEqual(led_row['stock_type'], 'consumable')
        # Edit stock_type back on Component via CatalogView PATCH.
        r = self.call(
            f'catalog/component/{self.led.pk}/',
            self.token(stock_type='reusable'),
            'patch',
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.led.refresh_from_db()
        self.assertEqual(self.led.stock_type, 'reusable')
        # Receive schema exposes item type stock_type.
        schema_data = self.client.get(BASE + 'schemas/receive/').json()
        self.assertIn('stock_type', schema_data['item_types'][0])
        self.login_as(self.admin)
        logs = self.client.get(BASE + 'audit-logs/?category=catalog').json()['results']
        self.assertTrue(any('stock_type' in entry['details'] for entry in logs))

    def test_web_scan_relay_auto_link_code_qr_and_permissions(self):
        # Portal creates a Web Issue session and returns pairing code + QR payload + SVG.
        r = self.call('web-scan/sessions/', {'mode': 'issue'})
        self.assertEqual(r.status_code, 201, r.content)
        ws = r.json()
        self.assertRegex(ws['pairing_code'], r'^\d{6}$')
        self.assertEqual(ws['qr_payload'], f"LABSCAN:WEB:{ws['pairing_code']}")
        qr = self.client.get(BASE + f"web-scan/sessions/{ws['id']}/qr.svg")
        self.assertEqual(qr.status_code, 200)
        self.assertEqual(qr['Content-Type'], 'image/svg+xml')
        self.assertIn(b'<svg', qr.content)

        # Mobile login as same staff -> auto-link via web-scan/active/.
        import json as _json
        m = APIClient()
        login_res = m.post(
            '/api/v1/auth/login/',
            _json.dumps({'username': self.staff.email, 'password': self.password, 'device_id': 'WEBSCAN-PHONE', 'device_label': 'Lab Phone'}),
            content_type='application/json',
        )
        self.assertEqual(login_res.status_code, 200, login_res.content)
        headers = {'HTTP_AUTHORIZATION': 'Bearer ' + login_res.json()['access'], 'HTTP_X_DEVICE_ID': 'WEBSCAN-PHONE', 'HTTP_X_DEPARTMENT_ID': str(self.department.pk)}
        auto = m.get('/api/v1/web-scan/active/?mode=issue', **headers)
        self.assertEqual(auto.status_code, 200, auto.content)
        self.assertTrue(auto.json()['found'])
        self.assertEqual(auto.json()['session']['session_id'], ws['id'])

        # Pair by QR payload & push barcode.
        pair = m.post('/api/v1/web-scan/pair/', _json.dumps({'qr_payload': ws['qr_payload'], 'mode': 'issue'}), content_type='application/json', **headers)
        self.assertEqual(pair.status_code, 200, pair.content)
        push = m.post('/api/v1/web-scan/push/', _json.dumps({'session_id': ws['id'], 'barcode': self.led.barcode}), content_type='application/json', **headers)
        self.assertEqual(push.status_code, 201, push.content)
        self.assertEqual(push.json()['component_name'], self.led.name)

        # Portal polls events and receives the pushed scan once; after=last_id returns empty.
        ev = self.client.get(BASE + f"web-scan/sessions/{ws['id']}/events/?after=0").json()
        self.assertEqual(len(ev['events']), 1)
        self.assertEqual(ev['events'][0]['barcode'], self.led.barcode)
        self.assertEqual(ev['paired_device_label'], 'Lab Phone')
        ev2 = self.client.get(BASE + f"web-scan/sessions/{ws['id']}/events/?after={ev['last_id']}").json()
        self.assertEqual(len(ev2['events']), 0)

        # Other department staff cannot pair to CSE session.
        other_login = m.post(
            '/api/v1/auth/login/',
            _json.dumps({'username': self.other.email, 'password': self.password, 'device_id': 'OTHER-PHONE', 'device_label': 'Other Phone'}),
            content_type='application/json',
        ).json()
        other_headers = {'HTTP_AUTHORIZATION': 'Bearer ' + other_login['access'], 'HTTP_X_DEVICE_ID': 'OTHER-PHONE', 'HTTP_X_DEPARTMENT_ID': str(self.other_dept.pk)}
        denied = m.post('/api/v1/web-scan/pair/', _json.dumps({'pairing_code': ws['pairing_code'], 'mode': 'issue'}), content_type='application/json', **other_headers)
        self.assertEqual(denied.status_code, 403)

        # Closing the session prevents further pushes.
        closed = self.call(f"web-scan/sessions/{ws['id']}/", {}, 'delete')
        self.assertEqual(closed.status_code, 200)
        after_close = m.post('/api/v1/web-scan/push/', _json.dumps({'session_id': ws['id'], 'barcode': self.led.barcode}), content_type='application/json', **headers)
        self.assertEqual(after_close.status_code, 404)

        # Requesters cannot create sessions.
        self.login_as(self.requester)
        self.assertEqual(self.call('web-scan/sessions/', {'mode': 'issue'}).status_code, 403)

    def test_soft_delete_courses_branches_specializations_and_staff(self):
        from accounts.models import AcademicBranch, Course, Specialization, StaffProfile
        from inventory.models import AuditLog

        # Staff cannot delete academic options or staff accounts.
        self.assertEqual(self.call(f'catalog/course/{self.course.pk}/', self.token(), 'delete').status_code, 403)
        self.assertEqual(self.call(f'catalog/branch/{self.branch.pk}/', self.token(), 'delete').status_code, 403)
        self.assertEqual(self.call(f'catalog/specialization/{self.specialization.pk}/', self.token(), 'delete').status_code, 403)
        self.assertEqual(self.call(f'staff/{self.other.staff_profile.pk}/delete/', self.token()).status_code, 403)

        # Superadmin soft-deletes specialization, branch, course -> is_deleted=True in DB and hidden from options/overview.
        self.login_as(self.admin)
        for kind, model, obj in (
            ('specialization', Specialization, self.specialization),
            ('branch', AcademicBranch, self.branch),
            ('course', Course, self.course),
        ):
            r = self.call(f'catalog/{kind}/{obj.pk}/', self.token(), 'delete')
            self.assertEqual(r.status_code, 200, r.content)
            self.assertTrue(r.json()['is_deleted'])
            obj.refresh_from_db()
            self.assertTrue(obj.is_deleted)
            self.assertFalse(obj.active)
            self.assertIsNotNone(obj.deleted_at)
            self.assertEqual(obj.deleted_by, self.admin)
            self.assertTrue(model.objects.filter(pk=obj.pk, is_deleted=True).exists())

        opts = self.client.get(BASE + 'options/').json()
        self.assertNotIn(self.course.pk, [x['id'] for x in opts['courses']])
        self.assertNotIn(self.branch.pk, [x['id'] for x in opts['branches']])
        self.assertNotIn(self.specialization.pk, [x['id'] for x in opts['specializations']])
        ov = self.client.get(BASE + 'catalog-overview/').json()
        self.assertNotIn(self.course.pk, [x['id'] for x in ov['courses']])
        self.assertNotIn(self.branch.pk, [x['id'] for x in ov['branches']])
        self.assertNotIn(self.specialization.pk, [x['id'] for x in ov['specializations']])

        # Superadmin soft-deletes a staff account -> is_deleted=True, user inactive, excluded from staff lists/counts.
        target_profile = self.other.staff_profile
        r = self.call(f'staff/{target_profile.pk}/delete/', self.token(notes='Left institute'))
        self.assertEqual(r.status_code, 200, r.content)
        target_profile.refresh_from_db()
        self.other.refresh_from_db()
        self.assertTrue(target_profile.is_deleted)
        self.assertFalse(self.other.is_active)
        self.assertIsNotNone(target_profile.deleted_at)
        self.assertEqual(target_profile.deleted_by, self.admin)
        self.assertTrue(StaffProfile.objects.filter(pk=target_profile.pk, is_deleted=True).exists())
        staff_list = self.client.get(BASE + 'staff/?status=all').json()
        self.assertNotIn(target_profile.pk, [x['id'] for x in staff_list['results']])
        actions = set(AuditLog.objects.values_list('action', flat=True))
        for expected in ('specialization_soft_delete', 'branch_soft_delete', 'course_soft_delete', 'staff_soft_delete'):
            self.assertIn(expected, actions)

    def test_superadmin_requester_crud_and_soft_delete(self):
        from accounts.models import RequesterProfile
        from inventory.models import AuditLog

        # Non-superadmin cannot access requester admin endpoints
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(BASE + 'requesters/').status_code, 403)

        self.client.force_login(self.admin)
        # Create requester with invalid contact number -> 400
        bad = self.call('requesters/', {
            'token': str(uuid4()), 'full_name': 'Bad Phone', 'roll_number': 'R999',
            'email': 'badphone@example.test', 'contact_number': 'abc',
            'course': self.course.pk, 'branch': self.branch.pk, 'specialization': '',
            'password1': self.password, 'password2': self.password,
        })
        self.assertEqual(bad.status_code, 400)

        # Create requester -> 201
        r = self.call('requesters/', {
            'token': str(uuid4()), 'full_name': 'Alice Student', 'roll_number': '2026CS101',
            'email': 'alice@example.test', 'contact_number': '+91 9876543210',
            'course': self.course.pk, 'branch': self.branch.pk, 'specialization': self.specialization.pk,
            'password1': self.password, 'password2': self.password,
        })
        self.assertEqual(r.status_code, 201, r.content)
        rid = r.json()['id']
        self.assertEqual(r.json()['contact_number'], '+91 9876543210')

        # List & search
        listing = self.client.get(BASE + 'requesters/?q=2026CS101').json()
        self.assertEqual(listing['count'], 1)
        self.assertEqual(listing['results'][0]['id'], rid)

        # Edit requester & confirm synced User and Recipient
        ed = self.call(f'requesters/{rid}/', {
            'token': str(uuid4()), 'full_name': 'Alice Updated', 'roll_number': '2026CS102',
            'email': 'alice.updated@example.test', 'contact_number': '+91 9123456789',
            'course': self.course.pk, 'branch': self.branch.pk, 'specialization': '',
        }, 'patch')
        self.assertEqual(ed.status_code, 200, ed.content)
        prof = RequesterProfile.objects.select_related('user', 'recipient').get(pk=rid)
        self.assertEqual(prof.full_name, 'Alice Updated')
        self.assertEqual(prof.contact_number, '+91 9123456789')
        self.assertEqual(prof.user.email, 'alice.updated@example.test')
        self.assertEqual(prof.recipient.identifier, '2026CS102')

        # Deactivate & reactivate
        deact = self.call(f'requesters/{rid}/deactivate/', {'token': str(uuid4())})
        self.assertEqual(deact.status_code, 200, deact.content)
        prof.user.refresh_from_db()
        self.assertFalse(prof.user.is_active)
        act = self.call(f'requesters/{rid}/activate/', {'token': str(uuid4())})
        self.assertEqual(act.status_code, 200, act.content)
        prof.user.refresh_from_db()
        self.assertTrue(prof.user.is_active)

        # Soft delete (is_deleted=True, hidden from list, user inactive, audit logged)
        dl = self.call(f'requesters/{rid}/delete/', {'token': str(uuid4()), 'notes': 'Graduated'})
        self.assertEqual(dl.status_code, 200, dl.content)
        prof.refresh_from_db()
        self.assertTrue(prof.is_deleted)
        self.assertIsNotNone(prof.deleted_at)
        self.assertEqual(prof.deleted_by_id, self.admin.pk)
        prof.user.refresh_from_db()
        self.assertFalse(prof.user.is_active)
        self.assertEqual(self.client.get(BASE + 'requesters/?q=2026CS102').json()['count'], 0)
        self.assertTrue(AuditLog.objects.filter(action='requester_soft_delete', target_id=str(rid)).exists())

    def test_automated_emails_skipped_when_unconfigured_and_sent_when_configured(self):
        from datetime import date, timedelta
        from django.core import mail
        from django.core.management import call_command
        from django.test import override_settings
        from inventory import quantity as stock
        from inventory.models import EmailLog

        # 1. With SMTP blank, email logging records 'skipped' and never breaks transactions
        with override_settings(
            EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
            EMAIL_HOST='',
            DEFAULT_FROM_EMAIL='',
        ):
            with self.captureOnCommitCallbacks(execute=True):
                req_p = submit_requester_signup(
                    'Email Skip', 'ESKIP1', self.branch, 'eskip@example.test',
                    self.course, self.password, contact_number='+91 9000000001',
                )
            log = EmailLog.objects.get(event_type=EmailLog.EventType.ACCOUNT_CREATED, requester=req_p)
            self.assertEqual(log.status, EmailLog.Status.SKIPPED)

        # 2. With locmem backend, all lifecycle & reminder emails send cleanly
        due = date(2026, 12, 30)
        with override_settings(
            EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
            DEFAULT_FROM_EMAIL='lab-inventory@iitbhilai.test',
        ):
            mail.outbox.clear()
            with self.captureOnCommitCallbacks(execute=True):
                req_p2 = submit_requester_signup(
                    'Email Live', 'ELIVE1', self.branch, 'elive@example.test',
                    self.course, self.password, contact_number='+91 9000000002',
                )
            self.assertEqual(len(mail.outbox), 1)
            self.assertIn('account', mail.outbox[0].subject.lower())

            with self.captureOnCommitCallbacks(execute=True):
                comp = stock.receive(self.staff, uuid4(), 'Oscilloscope Probe', 5, self.department)
                res = stock.issue(self.staff, uuid4(), {comp.pk: 2}, 'ELIVE1', due_date=due, remarks='Lab 2')
            borrowing = res[comp.pk][0]
            # Expect item_issued + due_date_notice
            self.assertEqual(len(mail.outbox), 3)
            self.assertTrue(EmailLog.objects.filter(event_type=EmailLog.EventType.ITEM_ISSUED, borrowing=borrowing, status='sent').exists())
            self.assertTrue(EmailLog.objects.filter(event_type=EmailLog.EventType.DUE_DATE_NOTICE, borrowing=borrowing, status='sent').exists())

            # 5 days remaining reminder (idempotent on repeat run)
            call_command('send_due_reminders', date=(due - timedelta(days=5)).isoformat())
            call_command('send_due_reminders', date=(due - timedelta(days=5)).isoformat())
            self.assertEqual(EmailLog.objects.filter(event_type=EmailLog.EventType.DUE_REMINDER_5D, borrowing=borrowing, status='sent').count(), 1)
            self.assertEqual(len(mail.outbox), 4)

            # Due today reminder (idempotent on repeat run)
            call_command('send_due_reminders', date=due.isoformat())
            call_command('send_due_reminders', date=due.isoformat())
            self.assertEqual(EmailLog.objects.filter(event_type=EmailLog.EventType.DUE_REMINDER_TODAY, borrowing=borrowing, status='sent').count(), 1)
            self.assertEqual(len(mail.outbox), 5)

            # Return successful email
            with self.captureOnCommitCallbacks(execute=True):
                stock.accept_return(self.staff, uuid4(), borrowing.pk, 2, 0, True, 'All good')
            self.assertTrue(EmailLog.objects.filter(event_type=EmailLog.EventType.RETURN_SUCCESS, borrowing=borrowing, status='sent').exists())
            self.assertEqual(len(mail.outbox), 6)

    def test_issue_requester_dropdown_and_reports_analytics(self):
        import io, zipfile
        from datetime import date, timedelta
        from django.contrib.auth.models import Group
        from accounts.models import RequesterProfile
        from inventory import quantity as stock
        from inventory.models import Department

        # Migration created the Reports/Analytics group
        self.assertTrue(Group.objects.filter(name='Reports/Analytics').exists())

        # Issue schema includes formatted requester dropdown options
        self.client.force_login(self.staff)
        sc = self.client.get(BASE + 'schemas/issue/').json()
        self.assertIn('requesters', sc)
        req_obj = RequesterProfile.objects.get(user=self.requester)
        match = next(x for x in sc['requesters'] if x['id'] == req_obj.pk)
        self.assertEqual(match['label'], f'{req_obj.roll_number}-{req_obj.full_name}-{req_obj.course}')

        # Staff can fetch read-only requester profile lookup; requester cannot
        self.assertEqual(self.client.get(BASE + f'requester-lookup/{req_obj.pk}/').status_code, 200)
        self.client.force_login(self.requester)
        self.assertEqual(self.client.get(BASE + f'requester-lookup/{req_obj.pk}/').status_code, 403)

        # Create component & issue in self.department and another department
        other_dept = Department.objects.create(name='Physics Lab', code='PHY')
        c1 = stock.receive(self.admin, uuid4(), 'Multimeter', 5, self.department)
        c2 = stock.receive(self.admin, uuid4(), 'Laser Diode', 5, other_dept)
        due = date.today() + timedelta(days=3)
        stock.issue(self.admin, uuid4(), {c1.pk: 2}, req_obj.roll_number, due_date=due, remarks='Exp 1')
        stock.issue(self.admin, uuid4(), {c2.pk: 1}, req_obj.roll_number, due_date=due, remarks='Exp 2')

        # Regular staff without Reports/Analytics group is denied
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(BASE + 'reports/').status_code, 403)
        self.assertEqual(self.client.get(BASE + 'reports/export/?export_format=csv').status_code, 403)

        # Superadmin grants Reports/Analytics group via API
        self.client.force_login(self.admin)
        staff_prof = StaffProfile.objects.get(user=self.staff)
        gr = self.call(f'staff/{staff_prof.pk}/reports/', {'token': str(uuid4()), 'enabled': True})
        self.assertEqual(gr.status_code, 200, gr.content)

        # Staff with group sees ONLY their own department
        self.client.force_login(self.staff)
        self.assertTrue(self.client.get(BASE + 'session/').json()['user']['can_reports'])
        rep_staff = self.client.get(BASE + f'reports/?department={other_dept.pk}')
        self.assertEqual(rep_staff.status_code, 200)
        self.assertEqual(rep_staff.json()['count'], 1)
        self.assertEqual(rep_staff.json()['results'][0]['component_name'], 'Multimeter')
        self.assertEqual(rep_staff.json()['results'][0]['status'], 'due_soon')

        # Superadmin sees ALL departments and can filter by department
        self.client.force_login(self.admin)
        rep_all = self.client.get(BASE + 'reports/').json()
        self.assertEqual(rep_all['count'], 2)
        rep_phy = self.client.get(BASE + f'reports/?department={other_dept.pk}').json()
        self.assertEqual(rep_phy['count'], 1)
        self.assertEqual(rep_phy['results'][0]['component_name'], 'Laser Diode')

        # Export CSV
        csv_resp = self.client.get(BASE + 'reports/export/?export_format=csv')
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn('text/csv', csv_resp['Content-Type'])
        csv_text = csv_resp.content.decode('utf-8-sig')
        self.assertIn('Multimeter', csv_text)
        self.assertIn('Laser Diode', csv_text)

        # Export Excel (.xlsx)
        xlsx_resp = self.client.get(BASE + 'reports/export/?export_format=xlsx')
        self.assertEqual(xlsx_resp.status_code, 200)
        self.assertIn('spreadsheetml.sheet', xlsx_resp['Content-Type'])
        with zipfile.ZipFile(io.BytesIO(xlsx_resp.content)) as zf:
            names = zf.namelist()
            self.assertIn('xl/worksheets/sheet1.xml', names)
            self.assertIn('xl/styles.xml', names)
            sheet_xml = zf.read('xl/worksheets/sheet1.xml').decode('utf-8')
            self.assertIn('Multimeter', sheet_xml)
            self.assertIn('Laser Diode', sheet_xml)

        # Superadmin revokes Reports/Analytics group
        rv = self.call(f'staff/{staff_prof.pk}/reports/', {'token': str(uuid4()), 'enabled': False})
        self.assertEqual(rv.status_code, 200, rv.content)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(BASE + 'reports/').status_code, 403)

    def test_all_models_have_and_enforce_soft_delete(self):
        from django.apps import apps
        from django.contrib import admin
        from django.test import RequestFactory
        from inventory.admin_mixins import SoftDeleteAdminMixin
        from inventory.models import Category, Recipient

        all_models = [
            m
            for app in ('accounts', 'inventory', 'requisitions', 'scanner')
            for m in apps.get_app_config(app).get_models()
        ]
        self.assertGreaterEqual(len(all_models), 27)
        for m in all_models:
            field_names = {f.name for f in m._meta.fields}
            self.assertTrue(
                {'is_deleted', 'deleted_at', 'deleted_by'}.issubset(field_names),
                f'{m._meta.app_label}.{m.__name__} missing soft delete fields',
            )
            self.assertIn(m, admin.site._registry, f'{m.__name__} not registered in admin')
            self.assertIsInstance(
                admin.site._registry[m], SoftDeleteAdminMixin,
                f'{m.__name__} admin missing SoftDeleteAdminMixin',
            )

        # Admin delete_model soft-deletes instead of hard-deleting
        cat = Category.objects.create(name='Test Cat SD', code='TCSD')
        req = RequestFactory().post('/admin/inventory/category/')
        req.user = self.admin
        admin.site._registry[Category].delete_model(req, cat)
        cat.refresh_from_db()
        self.assertTrue(cat.is_deleted)
        self.assertIsNotNone(cat.deleted_at)
        self.assertEqual(cat.deleted_by_id, self.admin.pk)

        # API soft delete for category and recipient hides them from active lists
        self.client.force_login(self.admin)
        cat2 = Category.objects.create(name='API Cat SD', code='ACSD')
        rec = Recipient.objects.create(identifier='SDREC01', full_name='SD Rec', email='sdrec@example.test', department=self.department)
        self.assertEqual(self.call(f'catalog/category/{cat2.pk}/', {'token': str(uuid4())}, 'delete').status_code, 200)
        self.assertEqual(self.call(f'catalog/recipient/{rec.pk}/', {'token': str(uuid4())}, 'delete').status_code, 200)
        cat2.refresh_from_db(); rec.refresh_from_db()
        self.assertTrue(cat2.is_deleted); self.assertTrue(rec.is_deleted)
        ov = self.client.get(BASE + 'catalog-overview/').json()
        self.assertFalse(any(x['id'] == cat2.pk for x in ov['categories']))
        self.assertFalse(any(x['id'] == rec.pk for x in ov['recipients']['results']))
