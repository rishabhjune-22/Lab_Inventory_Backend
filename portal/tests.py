from datetime import date as _d, timedelta as _td
_DUE = _d.today() + _td(days=7)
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
        self.requester=submit_requester_signup('Test Student','ROLL01',self.branch,'student-rest@iitbhilai.ac.in',self.course,self.password,self.specialization).user
        self.client=APIClient();self.client.force_login(self.staff)
    def call(self,path,data=None,method='post'):
        return getattr(self.client,method)(BASE+path,data or {},format='json')
    def token(self,**kwargs):return {'token':str(uuid4()),**kwargs}
    def login_as(self,user):self.client.force_login(user)
    def issue(self,codes=None,roll='ROLL01'):
        return self.call('stock/issue/',self.token(codes=codes or self.led.barcode,roll=roll,department=self.department.pk,expected_return_date=_DUE.isoformat(),remarks='test'))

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
        p=submit_signup('Pending','pending-rest@iitbhilai.ac.in',self.department,'Assistant',self.password)
        self.client.logout()
        r=self.call('auth/login/',{'username':p.email,'password':self.password});self.assertEqual(r.status_code,400);self.assertIn('not approved yet',str(r.json()))
        wrong=self.call('auth/login/',{'username':p.email,'password':'wrong'});self.assertNotIn('not approved yet',str(wrong.json()))
        review_signup(self.admin,p.pk,'reject')
        self.assertIn('application was rejected',str(self.call('auth/login/',{'username':p.email,'password':self.password}).json()))

    def test_staff_signup_and_synchronized_requester_signup(self):
        self.client.logout()
        payload={'full_name':'New Staff','email':'new-rest@iitbhilai.ac.in','department':self.department.pk,'designation':'Assistant','password1':self.password,'password2':self.password,'is_superuser':True}
        r=self.call('auth/signup/staff/',payload);self.assertEqual(r.status_code,201,r.content)
        profile=StaffProfile.objects.get(email=payload['email']);self.assertFalse(profile.user.is_active);self.assertFalse(profile.user.is_superuser)
        payload={'full_name':'New Student','roll_number':'ROLL02','contact_number':'+91 9876543210','email':'new-student-rest@iitbhilai.ac.in','course':self.course.pk,'branch':self.branch.pk,'specialization':self.specialization.pk,'password1':self.password,'password2':self.password}
        r=self.call('auth/signup/requester/',payload);self.assertEqual(r.status_code,201,r.content);self.assertEqual(r.json()['user']['role'],'requester')
        self.assertEqual(self.client.get(BASE+'session/').json()['user']['roll'],'ROLL02')

    def test_requester_signup_rejects_wrong_course_branch_and_specialization(self):
        self.client.logout();other=Course.objects.create(name='M.Tech')
        r=self.call('auth/signup/requester/',{'full_name':'Bad branch','roll_number':'ROLL03','contact_number':'+91 9876543210','email':'bad-rest@iitbhilai.ac.in','course':other.pk,'branch':self.branch.pk,'specialization':self.specialization.pk,'password1':self.password,'password2':self.password})
        self.assertEqual(r.status_code,400);self.assertFalse(get_user_model().objects.filter(email='bad-rest@iitbhilai.ac.in').exists())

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
        d=self.token(codes=self.led.barcode+' x 2',roll='ROLL01',department=self.department.pk,expected_return_date=_DUE.isoformat())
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
        cart=self.client.get(BASE+'cart/').json();r=self.call('cart/checkout/',{'revision':cart['revision'],'notes':'Both departments','expected_return_date':_DUE.isoformat()})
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
        another=submit_requester_signup('Other','ROLL04',self.branch,'another-rest@iitbhilai.ac.in',self.course,self.password).user
        self.login_as(another);self.assertEqual(self.call(f'cart/{line}/',self.token(quantity=2),'patch').status_code,404)
        self.assertEqual(self.call(f'cart/{line}/',self.token(),'delete').status_code,404)

    def test_request_now_cancellation_units_all_and_audit_visibility(self):
        self.login_as(self.requester)
        r=self.call('requests/',self.token(lines=[{'component':self.led.pk,'quantity':4},{'component':self.keyboard.pk,'quantity':2}],expected_return_date=_DUE.isoformat()))
        self.assertEqual(r.status_code,201,r.content);req=r.json()['requests'][0];line=req['lines'][0]
        self.assertEqual(self.call(f'requests/{req["id"]}/cancel-units/',self.token(**{f'line_{line["id"]}':True})).status_code,400)
        d=self.token(**{f'line_{line["id"]}':1});self.assertEqual(self.call(f'requests/{req["id"]}/cancel-units/',d).status_code,200)
        self.assertEqual(self.call(f'requests/{req["id"]}/cancel-units/',d).status_code,409)
        history=self.client.get(BASE+'requests/').json()['results'][0];self.assertEqual(len(history['cancellations']),1)
        self.assertEqual(self.call('requests/cancel-all/',self.token()).status_code,200)
        self.assertFalse(StockRequest.objects.filter(status='pending').exists());self.led.refresh_from_db();self.assertEqual(self.led.available,100)

    def test_staff_fulfills_only_remaining_units_and_requester_cannot_handle(self):
        self.login_as(self.requester)
        r=self.call('requests/',self.token(lines=[{'component':self.led.pk,'quantity':5}],expected_return_date=_DUE.isoformat())).json()['requests'][0]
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
        r=self.call('catalog/recipient/',self.token(identifier='EMP01',full_name='Employee',email='emp-rest@iitbhilai.ac.in',department=self.department.pk));self.assertEqual(r.status_code,201,r.content)
        self.assertEqual(self.call('catalog/category/',self.token(name='Boards',code='BOARD')).status_code,201)

    def test_staff_management_audit_reapproval_and_session_revocation(self):
        self.login_as(self.admin);p=submit_signup('New','new-access-rest@iitbhilai.ac.in',self.department,'Assistant',self.password)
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
        self.assertEqual(len(self.client.get(BASE+'history/').json()['results']),10)
        self.assertEqual(len(self.client.get(BASE+'history/?page_size=50&sort=action&order=asc').json()['results']),34)
        profile=self.requester.requester_profile
        rows=StockRequest.objects.bulk_create([StockRequest(requester=profile,department=self.department,token=uuid4()) for _ in range(22)])
        RequestLine.objects.bulk_create([RequestLine(request=r,component=self.led,quantity=1) for r in rows])
        self.login_as(self.requester)
        self.assertEqual(len(self.client.get(BASE+'requests/').json()['results']),10)
        self.assertEqual(len(self.client.get(BASE+'requests/?page_size=20').json()['results']),20)
        self.assertEqual(len(self.client.get(BASE+'requests/?page_size=20&page=2').json()['results']),2)
        users=get_user_model().objects.bulk_create([get_user_model()(username=f'pagination-{n}',email=f'pagination{n}@example.test',is_active=False) for n in range(26)])
        StaffProfile.objects.bulk_create([StaffProfile(user=u,full_name=u.username,email=u.email,department=self.department,designation='Assistant') for u in users])
        self.login_as(self.admin)
        self.assertEqual(len(self.client.get(BASE+'staff/?status=all').json()['results']),10)
        self.assertEqual(len(self.client.get(BASE+'staff/?status=all&page_size=20').json()['results']),20)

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
            'email': 'badphone@iitbhilai.ac.in', 'contact_number': 'abc',
            'course': self.course.pk, 'branch': self.branch.pk, 'specialization': '',
            'password1': self.password, 'password2': self.password,
        })
        self.assertEqual(bad.status_code, 400)

        # Create requester -> 201
        r = self.call('requesters/', {
            'token': str(uuid4()), 'full_name': 'Alice Student', 'roll_number': '2026CS101',
            'email': 'alice@iitbhilai.ac.in', 'contact_number': '+91 9876543210',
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
            'email': 'alice.updated@iitbhilai.ac.in', 'contact_number': '+91 9123456789',
            'course': self.course.pk, 'branch': self.branch.pk, 'specialization': '',
        }, 'patch')
        self.assertEqual(ed.status_code, 200, ed.content)
        prof = RequesterProfile.objects.select_related('user', 'recipient').get(pk=rid)
        self.assertEqual(prof.full_name, 'Alice Updated')
        self.assertEqual(prof.contact_number, '+91 9123456789')
        self.assertEqual(prof.user.email, 'alice.updated@iitbhilai.ac.in')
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
                    'Email Skip', 'ESKIP1', self.branch, 'eskip@iitbhilai.ac.in',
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
                    'Email Live', 'ELIVE1', self.branch, 'elive@iitbhilai.ac.in',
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
        rec = Recipient.objects.create(identifier='SDREC01', full_name='SD Rec', email='sdrec@iitbhilai.ac.in', department=self.department)
        self.assertEqual(self.call(f'catalog/category/{cat2.pk}/', {'token': str(uuid4())}, 'delete').status_code, 200)
        self.assertEqual(self.call(f'catalog/recipient/{rec.pk}/', {'token': str(uuid4())}, 'delete').status_code, 200)
        cat2.refresh_from_db(); rec.refresh_from_db()
        self.assertTrue(cat2.is_deleted); self.assertTrue(rec.is_deleted)
        ov = self.client.get(BASE + 'catalog-overview/').json()
        self.assertFalse(any(x['id'] == cat2.pk for x in ov['categories']))
        self.assertFalse(any(x['id'] == rec.pk for x in ov['recipients']['results']))

    def test_item_type_multiple_images_upload_replace_delete(self):
        import tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from inventory import quantity as stock
        from inventory.models import AuditLog, ItemTypeImage

        # Minimal valid 1x1 PNG & JPEG magic-byte payloads
        png_bytes = bytes.fromhex(
            '89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de'
            '0000000c4944415408d763f8ffff3f0005fe02fea7d92e540000000049454e44ae426082'
        )
        jpg_bytes = b'\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9'
        svg_bytes = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'

        with tempfile.TemporaryDirectory() as tmpdir, override_settings(MEDIA_ROOT=tmpdir):
            self.client.force_login(self.staff)
            comp = stock.receive(self.staff, uuid4(), 'Arduino Uno R4', 5, self.department)
            it_id = comp.item_type_id

            # Reject fake SVG disguised as PNG
            bad = self.client.post(
                BASE + f'item-types/{it_id}/images/',
                {'images': [SimpleUploadedFile('fake.png', svg_bytes, content_type='image/png')]},
                format='multipart',
            )
            self.assertEqual(bad.status_code, 400)

            # Staff uploads 2 images at once (with box, without box)
            up = self.client.post(
                BASE + f'item-types/{it_id}/images/',
                {
                    'images': [
                        SimpleUploadedFile('with_box.png', png_bytes, content_type='image/png'),
                        SimpleUploadedFile('without_box.jpg', jpg_bytes, content_type='image/jpeg'),
                    ],
                    'labels': ['With box', 'Without box'],
                },
                format='multipart',
            )
            self.assertEqual(up.status_code, 201, up.content)
            imgs = up.json()['results']
            self.assertEqual(len(imgs), 2)
            self.assertEqual(imgs[0]['label'], 'With box')
            self.assertEqual(imgs[1]['label'], 'Without box')
            self.assertTrue(imgs[0]['url'].startswith('/media/item-types/'))

            # Requester can READ images & sees primary_image on inventory, cannot UPLOAD/DELETE
            self.client.force_login(self.requester)
            inv = self.client.get(BASE + 'inventory/').json()['results']
            row = next(x for x in inv if x['id'] == comp.pk)
            self.assertEqual(row['primary_image'], imgs[0]['url'])
            self.assertEqual(row['image_count'], 2)
            self.assertEqual(self.client.get(BASE + f'item-types/{it_id}/images/').status_code, 200)
            self.assertEqual(self.client.post(
                BASE + f'item-types/{it_id}/images/',
                {'image': SimpleUploadedFile('r.png', png_bytes, content_type='image/png')},
                format='multipart',
            ).status_code, 403)
            self.assertEqual(self.client.delete(BASE + f'item-types/{it_id}/images/{imgs[0]["id"]}/', {}, format='json').status_code, 403)

            # Media URL serves file with nosniff & sandbox CSP
            mf = self.client.get(imgs[0]['url'])
            self.assertEqual(mf.status_code, 200)
            self.assertEqual(mf['X-Content-Type-Options'], 'nosniff')
            self.assertIn('sandbox', mf['Content-Security-Policy'])

            # Staff replaces image #1 with a new JPEG & updates label
            self.client.force_login(self.staff)
            rep = self.client.patch(
                BASE + f'item-types/{it_id}/images/{imgs[0]["id"]}/',
                {'image': SimpleUploadedFile('new.jpg', jpg_bytes, content_type='image/jpeg'), 'label': 'With sealed box'},
                format='multipart',
            )
            self.assertEqual(rep.status_code, 200, rep.content)
            self.assertEqual(rep.json()['label'], 'With sealed box')
            self.assertNotEqual(rep.json()['url'], imgs[0]['url'])

            # Staff soft-deletes image #2
            dl = self.client.delete(BASE + f'item-types/{it_id}/images/{imgs[1]["id"]}/', {}, format='json')
            self.assertEqual(dl.status_code, 200, dl.content)
            img2 = ItemTypeImage.objects.get(pk=imgs[1]['id'])
            self.assertTrue(img2.is_deleted)
            self.assertIsNotNone(img2.deleted_at)
            self.assertEqual(img2.deleted_by_id, self.staff.pk)
            self.assertEqual(len(self.client.get(BASE + f'item-types/{it_id}/images/').json()['results']), 1)
            self.assertTrue(AuditLog.objects.filter(action='item_type_image_upload').exists())
            self.assertTrue(AuditLog.objects.filter(action='item_type_image_replace').exists())
            self.assertTrue(AuditLog.objects.filter(action='item_type_image_soft_delete').exists())

    def test_search_suggestions_min_3_chars_and_scoping(self):
        from inventory import quantity as stock
        self.client.force_login(self.staff)
        stock.receive(self.staff, uuid4(), 'Ultrasonic Sensor', 4, self.department)

        # Less than 3 chars -> empty
        self.assertEqual(self.client.get(BASE + 'search-suggestions/?q=ul').json()['results'], [])
        self.assertEqual(self.client.get(BASE + 'search-suggestions/?q=').json()['results'], [])

        # 3+ chars -> returns matching item & item type
        res = self.client.get(BASE + 'search-suggestions/?q=ult&scope=inventory').json()['results']
        self.assertTrue(any(r['kind'] == 'item' and 'Ultrasonic' in r['label'] for r in res))

        # Staff can search requesters in history/requests scope
        req_res = self.client.get(BASE + 'search-suggestions/?q=ROLL01&scope=requests').json()['results']
        self.assertTrue(any(r['kind'] == 'requester' and 'ROLL01' in r['label'] for r in req_res))

        # Requester cannot see other requesters or staff in suggestions
        self.client.force_login(self.requester)
        r_res = self.client.get(BASE + 'search-suggestions/?q=ROLL01&scope=all').json()['results']
        self.assertFalse(any(r['kind'] in ('requester', 'staff', 'audit') for r in r_res))
        r_item = self.client.get(BASE + 'search-suggestions/?q=ult&scope=inventory').json()['results']
        self.assertTrue(any(r['kind'] == 'item' and 'Ultrasonic' in r['label'] for r in r_item))

    def test_sub_category_crud_cascade_reports_and_soft_delete(self):
        from inventory import quantity as stock
        from inventory.models import Category, SubCategory

        self.client.force_login(self.staff)
        c1 = Category.objects.create(name='Department Consumables', code='DCON')
        c2 = Category.objects.create(name='Lab Equipment', code='LEQP')

        # Create sub category via API
        r = self.call('catalog/sub-category/', {
            'token': str(uuid4()), 'category': c1.pk,
            'name': 'Computer Peripherals', 'code': 'CPER',
            'description': 'Keyboards, mice, cables',
        })
        self.assertEqual(r.status_code, 201, r.content)
        sub_id = r.json()['id']

        # Mismatched category / sub_category is rejected
        bad_rcv = self.call('stock/receive/', {
            'token': str(uuid4()), 'name': 'USB Mouse', 'quantity': 3,
            'department': self.department.pk, 'category': c2.pk, 'sub_category': sub_id,
            'stock_type': 'consumable', 'unit': 'pcs', 'condition': 'Good', 'location': 'Lab',
        })
        self.assertEqual(bad_rcv.status_code, 400)

        # Receive stock with matching category + sub_category
        ok_rcv = self.call('stock/receive/', {
            'token': str(uuid4()), 'name': 'USB Mouse', 'quantity': 3,
            'department': self.department.pk, 'category': c1.pk, 'sub_category': sub_id,
            'stock_type': 'consumable', 'unit': 'pcs', 'condition': 'Good', 'location': 'Lab',
        })
        self.assertEqual(ok_rcv.status_code, 201, ok_rcv.content)
        self.assertEqual(ok_rcv.json()['sub_category'], 'Computer Peripherals')

        # Search suggestions find sub category after 3 chars
        sug = self.client.get(BASE + 'search-suggestions/?q=periph&scope=inventory').json()['results']
        self.assertTrue(any(x['kind'] == 'sub_category' and x['label'] == 'Computer Peripherals' for x in sug))

        # Reports filter by sub_category and export includes it
        self.client.force_login(self.admin)
        stock.issue(self.admin, uuid4(), {ok_rcv.json()['id']: 1}, 'ROLL01', due_date=_DUE, remarks='Mouse')
        rep = self.client.get(BASE + f'reports/?sub_category={sub_id}').json()
        self.assertEqual(rep['count'], 1)
        self.assertEqual(rep['results'][0]['sub_category'], 'Computer Peripherals')
        csv_text = self.client.get(BASE + 'reports/export/?export_format=csv').content.decode('utf-8-sig')
        self.assertIn('Sub category', csv_text)
        self.assertIn('Computer Peripherals', csv_text)

        # Soft delete hides sub category from active lists
        self.assertEqual(self.call(f'catalog/sub-category/{sub_id}/', {'token': str(uuid4())}, 'delete').status_code, 200)
        self.assertTrue(SubCategory.objects.get(pk=sub_id).is_deleted)
        ov = self.client.get(BASE + 'catalog-overview/').json()
        self.assertFalse(any(x['id'] == sub_id for x in ov['sub_categories']))

    def test_dual_authorization_flow(self):
        from accounts.models import AcademicBranch, Course, RequesterProfile, StaffProfile
        from inventory import quantity as stock

        course = Course.objects.create(name='BTech Dual', active=True)
        branch = AcademicBranch.objects.create(name='CSE Dual', department=self.department, active=True)
        course.branches.add(branch)
        comp = stock.receive(self.staff, uuid4(), 'Logic Analyzer', 5, self.department)

        # 1. Single-role requester logs in directly without role prompt
        self.client.logout()
        r = self.call('auth/login/', {'username': self.requester.username, 'password': self.password})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn('requires_role_selection', r.json())
        self.assertEqual(r.json()['user']['role'], 'requester')
        self.assertFalse(r.json()['user']['dual_role'])

        # 2. Single-role staff logs in directly without role prompt
        self.client.logout()
        r = self.call('auth/login/', {'username': self.staff.username, 'password': self.password})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn('requires_role_selection', r.json())
        self.assertEqual(r.json()['user']['role'], 'staff')
        self.assertFalse(r.json()['user']['dual_role'])

        # 3. Non-superadmin cannot grant requester or staff access
        self.assertEqual(self.call(f'users/{self.staff.pk}/grant-requester/', {
            'token': str(uuid4()), 'roll_number': 'EMP900',
            'course': course.pk, 'branch': branch.pk,
        }).status_code, 403)
        self.assertEqual(self.call(f'users/{self.requester.pk}/grant-staff/', {
            'token': str(uuid4()), 'department': self.department.pk, 'designation': 'TA',
        }).status_code, 403)

        # 4. Superadmin grants requester access to staff user
        self.client.force_login(self.admin)
        gr = self.call(f'users/{self.staff.pk}/grant-requester/', {
            'token': str(uuid4()), 'roll_number': 'EMP900', 'contact_number': '9998887776',
            'course': course.pk, 'branch': branch.pk,
        })
        self.assertEqual(gr.status_code, 201, gr.content)
        self.assertTrue(RequesterProfile.objects.filter(user=self.staff, is_deleted=False).exists())

        sl = self.client.get(BASE + 'staff/?status=approved').json()['results']
        staff_row = next(x for x in sl if x['user_id'] == self.staff.pk)
        self.assertTrue(staff_row['has_requester'])

        # 5. Dual-role user logs in WITHOUT role -> requires_role_selection
        self.client.logout()
        lr = self.call('auth/login/', {'username': self.staff.username, 'password': self.password})
        self.assertEqual(lr.status_code, 200, lr.content)
        self.assertTrue(lr.json().get('requires_role_selection'))
        self.assertEqual(set(lr.json()['available_roles']), {'staff', 'requester'})
        self.assertIsNone(self.client.get(BASE + 'session/').json()['user'])

        # Invalid role choice rejected
        self.assertEqual(self.call('auth/select-role/', {'role': 'superadmin'}).status_code, 400)

        # Select requester role -> logged in as requester
        sr = self.call('auth/select-role/', {'role': 'requester'})
        self.assertEqual(sr.status_code, 200, sr.content)
        self.assertEqual(sr.json()['user']['role'], 'requester')
        self.assertTrue(sr.json()['user']['dual_role'])
        self.assertEqual(set(sr.json()['user']['available_roles']), {'staff', 'requester'})

        # Requester-mode endpoints work even though is_staff=True
        self.assertEqual(self.call('cart/', {'token': str(uuid4()), 'component': comp.pk, 'quantity': 1}).status_code, 201)
        rev = self.client.get(BASE + 'cart/').json()['revision']
        chk = self.call('cart/checkout/', {'token': str(uuid4()), 'revision': rev, 'notes': 'Dual role test', 'expected_return_date': _DUE.isoformat()})
        self.assertEqual(chk.status_code, 201, chk.content)
        req_id = chk.json()['requests'][0]['id']
        rq = self.client.get(BASE + 'requests/').json()
        self.assertIn('pending_count', rq)
        self.assertTrue(any(x['id'] == req_id for x in rq['results']))
        sug = self.client.get(BASE + 'search-suggestions/?q=ROLL01&scope=all').json()['results']
        self.assertFalse(any(x['kind'] in ('requester', 'staff', 'audit') for x in sug))
        self.assertEqual(self.call(f'requests/{req_id}/cancel/', {'token': str(uuid4())}).status_code, 200)

        # 6. Switch role to staff -> active_role becomes staff and staff suggestions work
        sw = self.call('auth/switch-role/', {'role': 'staff'})
        self.assertEqual(sw.status_code, 200, sw.content)
        self.assertEqual(sw.json()['user']['role'], 'staff')
        sug_staff = self.client.get(BASE + 'search-suggestions/?q=ROLL01&scope=requests').json()['results']
        self.assertTrue(any(x['kind'] == 'requester' and 'ROLL01' in x['label'] for x in sug_staff))

        # 7. Superadmin grants staff access to requester, then revokes staff (keeps requester active)
        self.client.force_login(self.admin)
        gs = self.call(f'users/{self.requester.pk}/grant-staff/', {
            'token': str(uuid4()), 'department': self.department.pk, 'designation': 'Lab Assistant',
        })
        self.assertEqual(gs.status_code, 201, gs.content)
        self.requester.refresh_from_db()
        self.assertTrue(self.requester.is_staff)
        rl = self.client.get(BASE + 'requesters/?status=active').json()['results']
        req_row = next(x for x in rl if x['user_id'] == self.requester.pk)
        self.assertTrue(req_row['has_staff'])

        rv_staff = self.call(f'users/{self.requester.pk}/revoke-staff/', {'token': str(uuid4())})
        self.assertEqual(rv_staff.status_code, 200, rv_staff.content)
        self.requester.refresh_from_db()
        self.assertFalse(self.requester.is_staff)
        self.assertTrue(self.requester.is_active)
        self.assertTrue(StaffProfile.objects.get(user=self.requester).is_deleted)

        # 8. Superadmin revokes requester access from staff (keeps staff active)
        rv_req = self.call(f'users/{self.staff.pk}/revoke-requester/', {'token': str(uuid4())})
        self.assertEqual(rv_req.status_code, 200, rv_req.content)
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.is_active)
        self.assertTrue(self.staff.is_staff)
        self.assertTrue(RequesterProfile.objects.get(user=self.staff).is_deleted)

    def test_institute_email_validation_and_short_username_login(self):
        from accounts.models import RequesterProfile
        from inventory.models import Recipient

        # 1. Superadmin with non-iitbhilai email can still sign in by username OR email
        self.client.logout()
        r = self.call('auth/login/', {'username': 'rest-admin', 'password': self.password})
        self.assertEqual(r.status_code, 200, r.content)
        self.client.logout()
        r = self.call('auth/login/', {'username': 'rest-admin@example.test', 'password': self.password})
        self.assertEqual(r.status_code, 200, r.content)

        # 2. Staff signup rejects non-iitbhilai domains & spoofed suffixes
        self.client.logout()
        for bad_email in ('user@gmail.com', 'user@fakeiitbhilai.ac.in', 'user@sub.iitbhilai.ac.in'):
            rs = self.call('auth/signup/staff/', {
                'full_name': 'Bad Domain', 'email': bad_email,
                'department': self.department.pk, 'designation': 'TA',
                'password1': self.password, 'password2': self.password,
            })
            self.assertEqual(rs.status_code, 400, (bad_email, rs.content))
            self.assertIn('iitbhilai.ac.in', rs.content.decode())

        # 3. Requester signup rejects non-iitbhilai domain
        rr = self.call('auth/signup/requester/', {
            'full_name': 'Bad Req', 'roll_number': 'BADREQ1', 'contact_number': '+91 9876543210',
            'email': 'badreq@gmail.com', 'course': self.course.pk,
            'branch': self.branch.pk, 'specialization': self.specialization.pk,
            'password1': self.password, 'password2': self.password,
        })
        self.assertEqual(rr.status_code, 400, rr.content)
        self.assertIn('iitbhilai.ac.in', rr.content.decode())

        # 4. Recipient creation rejects non-iitbhilai domain
        self.client.force_login(self.staff)
        rec = self.call('catalog/recipient/', self.token(
            identifier='BADEMP', full_name='Bad Emp', email='bademp@yahoo.com', department=self.department.pk,
        ))
        self.assertEqual(rec.status_code, 400, rec.content)
        self.assertIn('iitbhilai.ac.in', rec.content.decode())

        # 5. Admin requester create & edit reject non-iitbhilai domain
        self.client.force_login(self.admin)
        cr = self.call('requesters/', {
            'token': str(uuid4()), 'full_name': 'Bad Admin Req', 'roll_number': 'BAR1',
            'email': 'bar1@gmail.com', 'contact_number': '+91 9876543210',
            'course': self.course.pk, 'branch': self.branch.pk,
            'password1': self.password, 'password2': self.password,
        })
        self.assertEqual(cr.status_code, 400, cr.content)
        prof = RequesterProfile.objects.get(user=self.requester)
        ed = self.client.patch(BASE + f'requesters/{prof.pk}/', {
            'token': str(uuid4()), 'full_name': prof.full_name, 'roll_number': prof.roll_number,
            'email': 'changed@gmail.com', 'contact_number': '+91 9876543210',
            'course': self.course.pk, 'branch': self.branch.pk,
        }, format='json')
        self.assertEqual(ed.status_code, 400, ed.content)

        # 6. Assignment rejects non-iitbhilai domain for staff
        asg = self.call(f'assignments/{self.staff.pk}/', {
            'token': str(uuid4()), 'full_name': 'Staff', 'email': 'staff@gmail.com',
            'department': self.department.pk, 'designation': 'TA',
        })
        self.assertEqual(asg.status_code, 400, asg.content)

        # 7. Signup with abhigyats@iitbhilai.ac.in -> BOTH 'abhigyats' and 'abhigyats@iitbhilai.ac.in' log in!
        self.client.logout()
        ok = self.call('auth/signup/requester/', {
            'full_name': 'Abhigyat S', 'roll_number': '2026AB01', 'contact_number': '+91 9876543211',
            'email': 'abhigyats@iitbhilai.ac.in', 'course': self.course.pk,
            'branch': self.branch.pk, 'specialization': self.specialization.pk,
            'password1': self.password, 'password2': self.password,
        })
        self.assertEqual(ok.status_code, 201, ok.content)

        for ident in ('abhigyats', 'ABHIGYATS', 'abhigyats@iitbhilai.ac.in', 'ABHIGYATS@IITBHILAI.AC.IN'):
            self.client.logout()
            lg = self.call('auth/login/', {'username': ident, 'password': self.password})
            self.assertEqual(lg.status_code, 200, (ident, lg.content))
            self.assertEqual(lg.json()['user']['email'], 'abhigyats@iitbhilai.ac.in')

        # 8. Separate user with plain username='legacyuser' and email='legacyuser@iitbhilai.ac.in' works both ways too
        get_user_model().objects.create_user(
            username='legacyuser', email='legacyuser@iitbhilai.ac.in', password=self.password, is_staff=True,
        )
        for ident in ('legacyuser', 'legacyuser@iitbhilai.ac.in'):
            self.client.logout()
            lg = self.call('auth/login/', {'username': ident, 'password': self.password})
            self.assertEqual(lg.status_code, 200, (ident, lg.content))

    def test_pagination_page_size_and_sorting(self):
        from inventory import quantity as stock

        self.client.force_login(self.staff)
        # Create 14 distinct components so default page_size=10 splits across 2 pages
        for i in range(14):
            stock.receive(self.staff, uuid4(), f'Sensor {i:02d}', i + 1, self.department)

        # Default page size is 10
        r = self.client.get(BASE + 'inventory/').json()
        self.assertEqual(r['page_size'], 10)
        self.assertEqual(len(r['results']), 10)
        self.assertGreaterEqual(r['pages'], 2)

        # page_size=20 returns all rows on 1 page; invalid page_size falls back to 10
        r20 = self.client.get(BASE + 'inventory/?page_size=20').json()
        self.assertEqual(r20['page_size'], 20)
        self.assertEqual(r20['pages'], 1)
        rbad = self.client.get(BASE + 'inventory/?page_size=9999').json()
        self.assertEqual(rbad['page_size'], 10)
        self.assertEqual(len(rbad['results']), 10)

        # Sorting asc/desc by available
        r_asc = self.client.get(BASE + 'inventory/?sort=available&order=asc&page_size=20').json()['results']
        r_desc = self.client.get(BASE + 'inventory/?sort=available&order=desc&page_size=20').json()['results']
        self.assertLessEqual(r_asc[0]['available'], r_asc[-1]['available'])
        self.assertGreaterEqual(r_desc[0]['available'], r_desc[-1]['available'])

        # Invalid sort field safely falls back without error
        self.assertEqual(self.client.get(BASE + 'inventory/?sort=nonexistent&order=bogus').status_code, 200)

        # Requesters, Reports, Audit logs, CatalogOverview recipients default to page_size=10
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(BASE + 'requesters/').json()['page_size'], 10)
        self.assertEqual(self.client.get(BASE + 'audit-logs/?sort=actor&order=asc').json()['page_size'], 10)
        self.assertEqual(self.client.get(BASE + 'catalog-overview/?sort=name&order=desc').json()['recipients']['page_size'], 10)
        rep = self.client.get(BASE + 'reports/?sort=component_name&order=asc&page_size=20').json()
        self.assertEqual(rep['page_size'], 20)

    def test_single_session_and_force_logout(self):
        from accounts.models import UserSession
        from inventory.models import AuditLog

        # Two separate browser clients for the same user
        pc1 = APIClient()
        pc2 = APIClient()

        r1 = pc1.post(BASE + 'auth/login/', {'username': self.staff.username, 'password': self.password}, format='json', HTTP_USER_AGENT='Mozilla/5.0 Chrome/120 Windows')
        self.assertEqual(r1.status_code, 200, r1.content)
        self.assertEqual(pc1.get(BASE + 'session/').json()['user']['username'], self.staff.username)

        # Sign in from PC 2 -> PC 1 must be force-logged out immediately
        r2 = pc2.post(BASE + 'auth/login/', {'username': self.staff.username, 'password': self.password}, format='json', HTTP_USER_AGENT='Mozilla/5.0 Firefox/121 Linux')
        self.assertEqual(r2.status_code, 200, r2.content)
        self.assertIsNone(pc1.get(BASE + 'session/').json()['user'])
        self.assertEqual(pc2.get(BASE + 'session/').json()['user']['username'], self.staff.username)
        self.assertTrue(AuditLog.objects.filter(action='session_replaced').exists())
        self.assertEqual(UserSession.objects.filter(user=self.staff, ended_at__isnull=True).count(), 1)
        self.assertEqual(UserSession.objects.filter(user=self.staff, ended_reason='new_login').count(), 1)

        # Non-superadmin cannot list or force-logout active sessions
        self.assertEqual(pc2.get(BASE + 'active-sessions/').status_code, 403)

        # Superadmin signs in and sees both superadmin & staff active sessions (no raw session_key leaked)
        adm = APIClient()
        self.assertEqual(adm.post(BASE + 'auth/login/', {'username': self.admin.username, 'password': self.password}, format='json').status_code, 200)
        res = adm.get(BASE + 'active-sessions/').json()
        self.assertEqual(res['page_size'], 10)
        self.assertGreaterEqual(res['counts']['all'], 2)
        for row in res['results']:
            self.assertNotIn('session_key', row)

        # Superadmin cannot force-logout their own current session
        own_row = next(x for x in res['results'] if x['is_current'])
        bad_own = adm.post(BASE + f"active-sessions/{own_row['id']}/force-logout/", {'token': str(uuid4())}, format='json')
        self.assertEqual(bad_own.status_code, 400)

        # Superadmin force-logouts staff session on PC 2 -> PC 2 immediately loses auth
        staff_row = next(x for x in res['results'] if x['user_id'] == self.staff.pk)
        fl = adm.post(BASE + f"active-sessions/{staff_row['id']}/force-logout/", {'token': str(uuid4())}, format='json')
        self.assertEqual(fl.status_code, 200, fl.content)
        self.assertIsNone(pc2.get(BASE + 'session/').json()['user'])
        self.assertEqual(pc2.get(BASE + 'inventory/').status_code, 403)
        self.assertTrue(AuditLog.objects.filter(action='session_force_logout').exists())

    def test_admin_reset_password_and_forced_change(self):
        from accounts.models import PasswordSecurity
        from inventory.models import AuditLog

        # 1. Non-superadmin cannot reset passwords
        self.client.force_login(self.staff)
        self.assertEqual(self.call(f'users/{self.requester.pk}/reset-password/', {
            'token': str(uuid4()), 'mode': 'random',
        }).status_code, 403)

        # 2. Superadmin cannot self-reset via this endpoint
        self.client.force_login(self.admin)
        self.assertEqual(self.call(f'users/{self.admin.pk}/reset-password/', {
            'token': str(uuid4()), 'mode': 'random',
        }).status_code, 400)

        # 3. Staff has an active session; superadmin issues a random temp password
        staff_cli = APIClient()
        self.assertEqual(staff_cli.post(BASE + 'auth/login/', {'username': self.staff.username, 'password': self.password}, format='json').status_code, 200)
        res = self.call(f'users/{self.staff.pk}/reset-password/', {
            'token': str(uuid4()), 'mode': 'random',
        })
        self.assertEqual(res.status_code, 200, res.content)
        temp_pw = res.json()['temporary_password']
        self.assertTrue(temp_pw and len(temp_pw) >= 12)
        self.assertTrue(res.json()['must_change_password'])
        # Audit log must NOT leak plaintext temp password
        log = AuditLog.objects.filter(action='password_reset').latest('id')
        self.assertNotIn(temp_pw, log.details)
        # Previous staff session was force-logged out
        self.assertIsNone(staff_cli.get(BASE + 'session/').json()['user'])

        # 4. Old password fails; temp password logs in with must_change_password=True
        self.assertEqual(staff_cli.post(BASE + 'auth/login/', {'username': self.staff.username, 'password': self.password}, format='json').status_code, 400)
        lg = staff_cli.post(BASE + 'auth/login/', {'username': self.staff.username, 'password': temp_pw}, format='json')
        self.assertEqual(lg.status_code, 200, lg.content)
        self.assertTrue(lg.json()['user']['must_change_password'])

        # 5. Protected endpoints blocked until password is changed
        inv = staff_cli.get(BASE + 'inventory/')
        self.assertEqual(inv.status_code, 403)
        self.assertEqual(inv.json().get('code'), 'password_change_required')

        # 6. Cannot reuse the temp password or submit mismatched passwords
        self.assertEqual(staff_cli.post(BASE + 'auth/change-password/', {
            'new_password1': temp_pw, 'new_password2': temp_pw,
        }, format='json').status_code, 400)
        self.assertEqual(staff_cli.post(BASE + 'auth/change-password/', {
            'new_password1': 'NewStrongPass#2027', 'new_password2': 'Mismatch#2027',
        }, format='json').status_code, 400)

        # 7. Setting valid new password clears must_change_password and keeps session logged in
        ch = staff_cli.post(BASE + 'auth/change-password/', {
            'new_password1': 'NewStrongPass#2027', 'new_password2': 'NewStrongPass#2027',
        }, format='json')
        self.assertEqual(ch.status_code, 200, ch.content)
        self.assertFalse(ch.json()['user']['must_change_password'])
        self.assertFalse(PasswordSecurity.objects.get(user=self.staff).must_change_password)
        self.assertEqual(staff_cli.get(BASE + 'inventory/').status_code, 200)

        # 8. Superadmin custom password with must_change=False logs in without forced prompt
        c_res = self.call(f'users/{self.requester.pk}/reset-password/', {
            'token': str(uuid4()), 'mode': 'custom',
            'new_password': 'DirectSetPass#2027', 'must_change': False,
        })
        self.assertEqual(c_res.status_code, 200, c_res.content)
        self.assertIsNone(c_res.json()['temporary_password'])
        req_cli = APIClient()
        lg2 = req_cli.post(BASE + 'auth/login/', {'username': self.requester.username, 'password': 'DirectSetPass#2027'}, format='json')
        self.assertEqual(lg2.status_code, 200, lg2.content)
        self.assertFalse(lg2.json()['user']['must_change_password'])
        self.assertEqual(req_cli.get(BASE + 'inventory/').status_code, 200)

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
        DEFAULT_FROM_EMAIL='Lab Inventory <dept_cse@iitbhilai.ac.in>',
        PORTAL_FRONTEND_URL='https://10.10.218.119:7443',
    )
    def test_shared_email_template_manual_reminder_and_temp_password_email(self):
        from django.core import mail
        from inventory import quantity as stock
        from inventory.models import Borrowing, EmailLog

        # 1. Issue reusable item -> HTML+text email sent using shared template
        mail.outbox.clear()
        comp = stock.receive(self.staff, uuid4(), 'Oscilloscope', 2, self.department)
        due = timezone.localdate() + timedelta(days=5)
        with self.captureOnCommitCallbacks(execute=True):
            stock.issue(self.staff, uuid4(), {comp.pk: 1}, 'ROLL01', due_date=due, remarks='Lab 2')
        self.assertGreaterEqual(len(mail.outbox), 1)
        self.assertTrue(any(m.alternatives and 'Indian Institute of Technology Bhilai' in m.alternatives[0][0] for m in mail.outbox))

        # 2. Manual return reminder button endpoint (staff & superadmin)
        b = Borrowing.objects.get(component=comp)
        mail.outbox.clear()
        self.client.force_login(self.staff)
        mr = self.call(f'borrowings/{b.pk}/send-reminder/', {'token': str(uuid4())})
        self.assertEqual(mr.status_code, 200, mr.content)
        self.assertEqual(mr.json()['status'], 'sent')
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Return Reminder', mail.outbox[0].alternatives[0][0])
        self.assertTrue(EmailLog.objects.filter(event_type=EmailLog.EventType.MANUAL_REMINDER, status='sent').exists())

        # Requester cannot send manual reminders
        self.client.force_login(self.requester)
        self.assertEqual(self.call(f'borrowings/{b.pk}/send-reminder/', {'token': str(uuid4())}).status_code, 403)

        # 3. Superadmin generates temp password -> emails it -> plaintext password REDACTED in EmailLog
        self.client.force_login(self.admin)
        rp = self.call(f'users/{self.staff.pk}/reset-password/', {'token': str(uuid4()), 'mode': 'random'})
        self.assertEqual(rp.status_code, 200, rp.content)
        temp_pw = rp.json()['temporary_password']

        mail.outbox.clear()
        em = self.call(f'users/{self.staff.pk}/send-temp-password/', {
            'token': str(uuid4()), 'temporary_password': temp_pw,
        })
        self.assertEqual(em.status_code, 200, em.content)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(temp_pw, mail.outbox[0].body)
        self.assertIn(temp_pw, mail.outbox[0].alternatives[0][0])
        el = EmailLog.objects.filter(event_type=EmailLog.EventType.TEMP_PASSWORD).latest('id')
        self.assertNotIn(temp_pw, el.body)
        self.assertIn('[REDACTED]', el.body)

        # Wrong temp password is rejected
        bad = self.call(f'users/{self.staff.pk}/send-temp-password/', {
            'token': str(uuid4()), 'temporary_password': 'WrongTempPassword1!',
        })
        self.assertEqual(bad.status_code, 400)

    def test_issue_schema_items_and_product_name_suggestions(self):
        from inventory import quantity as stock
        self.client.force_login(self.staff)
        comp = stock.receive(self.staff, uuid4(), 'Raspberry Pi 5', 6, self.department)

        # Issue schema includes scoped items lookup with barcode & name
        sc = self.client.get(BASE + 'schemas/issue/').json()
        self.assertIn('items', sc)
        match = next(x for x in sc['items'] if x['barcode'] == comp.barcode)
        self.assertEqual(match['name'], 'Raspberry Pi 5')
        self.assertEqual(match['available'], 6)

        # search-suggestions with scope=issue returns barcode & respects department
        sug = self.client.get(BASE + f'search-suggestions/?q=rasp&scope=issue&department={self.department.pk}').json()['results']
        self.assertTrue(any(x.get('barcode') == comp.barcode and x['label'] == 'Raspberry Pi 5' for x in sug))
        sug_other = self.client.get(BASE + f'search-suggestions/?q=rasp&scope=issue&department={self.other_dept.pk}').json()['results']
        self.assertFalse(any(x['kind'] == 'item' for x in sug_other))

    def test_department_admin_rbac_and_auto_creation(self):
        from accounts.models import AcademicBranch, Course, PasswordSecurity, RequesterProfile, Specialization, StaffProfile, UserSession
        from inventory.models import AuditLog, Category, Department, Recipient, SubCategory
        from inventory import quantity as stock

        User = get_user_model()
        # 1. Superadmin creates a new department -> auto-creates dept_ee@iitbhilai.ac.in
        self.client.force_login(self.admin)
        resp = self.call('catalog/department/', {
            'token': str(uuid4()),
            'name': 'Electrical Engineering',
            'code': 'EE',
            'description': 'EE Dept',
            'create_dept_admin': True,
            'admin_email': '',
            'admin_password': '',
        })
        self.assertEqual(resp.status_code, 201, resp.content)
        payload = resp.json()
        self.assertIn('dept_admin', payload)
        ee_email = payload['dept_admin']['email']
        ee_temp_pw = payload['dept_admin']['temporary_password']
        self.assertEqual(ee_email, 'dept_ee@iitbhilai.ac.in')
        self.assertTrue(ee_temp_pw)
        self.assertTrue(payload['dept_admin']['must_change_password'])
        ee_dept = Department.objects.get(pk=payload['id'])
        ee_admin_user = User.objects.get(email=ee_email)
        self.assertTrue(ee_admin_user.staff_profile.is_department_admin)
        self.assertEqual(ee_admin_user.staff_profile.department_id, ee_dept.pk)
        self.assertTrue(PasswordSecurity.objects.get(user=ee_admin_user).must_change_password)

        # Clear forced password change for EE dept admin so we can test endpoints directly
        PasswordSecurity.objects.filter(user=ee_admin_user).update(must_change_password=False)

        # Create a CSE Dept Admin (using self.department)
        cse_da_user = User.objects.create_user(
            username='dept_cse@iitbhilai.ac.in', email='dept_cse@iitbhilai.ac.in',
            first_name='CSE Dept Admin', password='SafePassword1!', is_staff=True, is_active=True,
        )
        cse_da_profile = StaffProfile.objects.create(
            user=cse_da_user, full_name='CSE Dept Admin', email='dept_cse@iitbhilai.ac.in',
            department=self.department, designation='Department Admin',
            status=StaffProfile.Status.APPROVED, is_department_admin=True,
        )
        # Create pending staff in CSE and EE
        p_cse_user = User.objects.create_user(username='new_cse@iitbhilai.ac.in', email='new_cse@iitbhilai.ac.in', password='SafePassword1!', is_active=False)
        p_cse = StaffProfile.objects.create(
            user=p_cse_user, full_name='New CSE Staff', email='new_cse@iitbhilai.ac.in',
            department=self.department, designation='TA', status=StaffProfile.Status.PENDING,
        )
        p_ee_user = User.objects.create_user(username='new_ee@iitbhilai.ac.in', email='new_ee@iitbhilai.ac.in', password='SafePassword1!', is_active=False)
        p_ee = StaffProfile.objects.create(
            user=p_ee_user, full_name='New EE Staff', email='new_ee@iitbhilai.ac.in',
            department=ee_dept, designation='TA', status=StaffProfile.Status.PENDING,
        )

        # Setup academic branches & requesters in CSE and EE
        br_cse = AcademicBranch.objects.create(name='CSE Test Branch', department=self.department, active=True)
        br_ee = AcademicBranch.objects.create(name='EE Test Branch', department=ee_dept, active=True)
        course = Course.objects.create(name='BTech DA Test', active=True)
        course.branches.add(br_cse)

        rec_cse = Recipient.objects.create(identifier='12340001', full_name='CSE Student', email='req_cse@iitbhilai.ac.in', department=self.department)
        rec_ee = Recipient.objects.create(identifier='12340002', full_name='EE Student', email='req_ee@iitbhilai.ac.in', department=ee_dept)
        req_cse_user = User.objects.create_user(username='req_cse@iitbhilai.ac.in', email='req_cse@iitbhilai.ac.in', password='SafePassword1!', is_active=True)
        req_cse = RequesterProfile.objects.create(
            user=req_cse_user, recipient=rec_cse, full_name='CSE Student', roll_number='12340001',
            email='req_cse@iitbhilai.ac.in', course=course.name, course_option=course,
            branch=br_cse.name, branch_option=br_cse,
        )
        req_ee_user = User.objects.create_user(username='req_ee@iitbhilai.ac.in', email='req_ee@iitbhilai.ac.in', password='SafePassword1!', is_active=True)
        req_ee = RequesterProfile.objects.create(
            user=req_ee_user, recipient=rec_ee, full_name='EE Student', roll_number='12340002',
            email='req_ee@iitbhilai.ac.in', course=course.name, course_option=course,
            branch=br_ee.name, branch_option=br_ee,
        )

        # Seed audit logs & active sessions in both depts
        AuditLog.objects.create(actor=self.staff, actor_name=self.staff.username, actor_role='staff', category='stock', action='cse_event', department=self.department, department_code=self.department.code)
        AuditLog.objects.create(actor=ee_admin_user, actor_name=ee_admin_user.username, actor_role='dept_admin', category='stock', action='ee_event', department=ee_dept, department_code=ee_dept.code)
        from datetime import timedelta
        from django.contrib.sessions.models import Session
        from django.utils import timezone as dj_tz
        exp = dj_tz.now() + timedelta(days=1)
        for sk in ('k_cse_1', 'k_ee_1', 'k_sup_1'):
            Session.objects.create(session_key=sk, session_data='{}', expire_date=exp)
        sess_cse = UserSession.objects.create(user=self.staff, session_key='k_cse_1', active_role='staff')
        sess_ee = UserSession.objects.create(user=ee_admin_user, session_key='k_ee_1', active_role='dept_admin')
        sess_super = UserSession.objects.create(user=self.admin, session_key='k_sup_1', active_role='superadmin')

        # 2. Switch to CSE Dept Admin
        self.client.force_login(cse_da_user)
        sess = self.client.get(BASE + 'session/').json()
        self.assertEqual(sess['user']['role'], 'dept_admin')
        self.assertTrue(sess['user']['is_dept_admin'])
        self.assertTrue(sess['user']['can_reports'])

        # 3. Can receive stock & create item type; CANNOT issue or return
        rec = self.call('stock/receive/', {
            'token': str(uuid4()), 'name': 'Logic Analyzer DA', 'quantity': 4,
            'department': self.department.pk, 'stock_type': 'reusable', 'unit': 'pcs',
            'condition': 'Good', 'location': 'Lab A',
        })
        self.assertEqual(rec.status_code, 201, rec.content)
        self.assertEqual(self.client.get(BASE + 'schemas/issue/').status_code, 403)
        self.assertEqual(self.client.get(BASE + 'schemas/return/').status_code, 403)
        self.assertEqual(self.call('stock/issue/', {'token': str(uuid4())}).status_code, 403)
        self.assertEqual(self.call('stock/return/', {'token': str(uuid4())}).status_code, 403)
        self.assertEqual(self.call('catalog/department/', {'token': str(uuid4()), 'name': 'ME', 'code': 'ME'}).status_code, 403)
        # Can create item type
        it = self.call('catalog/item-type/', {'token': str(uuid4()), 'name': 'Oscilloscope Probe DA', 'stock_type': 'reusable'})
        self.assertEqual(it.status_code, 201, it.content)

        # 4. Staff approval scoped to own dept
        staff_list = self.client.get(BASE + 'staff/?status=all').json()['results']
        staff_ids = {row['id'] for row in staff_list}
        self.assertIn(p_cse.pk, staff_ids)
        self.assertNotIn(p_ee.pk, staff_ids)
        self.assertEqual(self.call(f'staff/{p_cse.pk}/review/', {'decision': 'approve', 'notes': 'Welcome'}).status_code, 200)
        self.assertEqual(self.call(f'staff/{p_ee.pk}/review/', {'decision': 'approve', 'notes': 'No'}).status_code, 403)

        # 5. Audit logs scoped to own dept
        audits = self.client.get(BASE + 'audit-logs/').json()['results']
        actions = {a['action'] for a in audits}
        self.assertIn('cse_event', actions)
        self.assertNotIn('ee_event', actions)

        # 6. Requesters scoped to own dept
        reqs = self.client.get(BASE + 'requesters/').json()['results']
        req_ids = {r['id'] for r in reqs}
        self.assertIn(req_cse.pk, req_ids)
        self.assertNotIn(req_ee.pk, req_ids)
        self.assertEqual(self.call(f'requesters/{req_ee.pk}/deactivate/', {'token': str(uuid4())}).status_code, 403)

        # 7. Active sessions scoped to own dept & excludes superadmin/other dept_admin
        asess = self.client.get(BASE + 'active-sessions/').json()['results']
        asess_ids = {s['id'] for s in asess}
        self.assertIn(sess_cse.pk, asess_ids)
        self.assertNotIn(sess_ee.pk, asess_ids)
        self.assertNotIn(sess_super.pk, asess_ids)
        self.assertEqual(self.call(f'active-sessions/{sess_super.pk}/force-logout/', {'token': str(uuid4())}).status_code, 403)
        self.assertEqual(self.call(f'active-sessions/{sess_ee.pk}/force-logout/', {'token': str(uuid4())}).status_code, 403)
        self.assertEqual(self.call(f'active-sessions/{sess_cse.pk}/force-logout/', {'token': str(uuid4())}).status_code, 200)

        # 8. Password reset scoped (cannot reset superadmin or other dept_admin or self-level dept_admin)
        self.assertEqual(self.call(f'users/{self.admin.pk}/reset-password/', {'token': str(uuid4()), 'mode': 'random'}).status_code, 403)
        self.assertEqual(self.call(f'users/{ee_admin_user.pk}/reset-password/', {'token': str(uuid4()), 'mode': 'random'}).status_code, 403)
        self.assertEqual(self.call(f'users/{self.staff.pk}/reset-password/', {'token': str(uuid4()), 'mode': 'random'}).status_code, 200)

        # 9. Category & SubCategory creation auto-scoped to dept admin's department
        cat_resp = self.call('catalog/category/', {'token': str(uuid4()), 'name': 'CSE Hardware DA', 'code': 'CSEHD'})
        self.assertEqual(cat_resp.status_code, 201, cat_resp.content)
        cat = Category.objects.get(pk=cat_resp.json()['id'])
        self.assertEqual(cat.department_id, self.department.pk)
        sub_resp = self.call('catalog/sub-category/', {'token': str(uuid4()), 'category': cat.pk, 'name': 'Cables DA', 'code': 'CBLDA'})
        self.assertEqual(sub_resp.status_code, 201, sub_resp.content)
        sub = SubCategory.objects.get(pk=sub_resp.json()['id'])
        self.assertEqual(sub.category_id, cat.pk)

    def test_dept_admin_view_only_requests_return_date_and_bell(self):
        from accounts.models import StaffProfile
        from inventory import quantity as stock
        from datetime import date, timedelta

        User = get_user_model()
        due = (date.today() + timedelta(days=10)).isoformat()
        consumable = stock.receive(self.staff, uuid4(), 'Solder Wire', 50, self.department, stock_type='consumable')
        other_item = stock.receive(self.other, uuid4(), 'Multimeter', 5, self.other_dept, stock_type='reusable')

        # Create CSE Department Admin
        da_user = User.objects.create_user(
            username='da_req@iitbhilai.ac.in', email='da_req@iitbhilai.ac.in',
            password=self.password, is_staff=True, is_active=True,
        )
        StaffProfile.objects.create(
            user=da_user, full_name='CSE DA', email='da_req@iitbhilai.ac.in',
            department=self.department, designation='Department Admin',
            status=StaffProfile.Status.APPROVED, is_department_admin=True,
        )

        # 1. Requester: returnable item without expected_return_date is rejected (400)
        self.login_as(self.requester)
        bad_req = self.call('requests/', self.token(lines=[{'component': self.led.pk, 'quantity': 2}]))
        self.assertEqual(bad_req.status_code, 400, bad_req.content)
        self.assertIn('Expected return date', bad_req.content.decode())

        # Consumable item without expected_return_date succeeds (201)
        ok_cons = self.call('requests/', self.token(lines=[{'component': consumable.pk, 'quantity': 2}]))
        self.assertEqual(ok_cons.status_code, 201, ok_cons.content)
        self.assertFalse(ok_cons.json()['requests'][0]['has_returnable'])

        # Cart checkout with returnable item without expected_return_date fails (400)
        self.assertEqual(self.call('cart/', self.token(component=self.led.pk, quantity=2)).status_code, 201)
        rev = self.client.get(BASE + 'cart/').json()['revision']
        self.assertEqual(self.call('cart/checkout/', {'revision': rev, 'notes': 'No due'}).status_code, 400)
        ok_chk = self.call('cart/checkout/', {'revision': rev, 'notes': 'With due', 'expected_return_date': due})
        self.assertEqual(ok_chk.status_code, 201, ok_chk.content)
        cse_req = ok_chk.json()['requests'][0]
        self.assertEqual(cse_req['expected_return_date'], due)
        self.assertTrue(cse_req['has_returnable'])

        # Also create an EE/other-dept request
        ok_other = self.call('requests/', self.token(lines=[{'component': other_item.pk, 'quantity': 1}], expected_return_date=due))
        self.assertEqual(ok_other.status_code, 201, ok_other.content)

        # Requester cannot access notification bell endpoint
        self.assertEqual(self.client.get(BASE + 'notifications/pending-requests/').status_code, 403)

        # 2. Dept Admin can VIEW CSE requests, sees CSE bell count, CANNOT issue or reject (403)
        self.login_as(da_user)
        req_list = self.client.get(BASE + 'requests/?status=pending')
        self.assertEqual(req_list.status_code, 200)
        self.assertTrue(any(x['id'] == cse_req['id'] for x in req_list.json()['results']))
        self.assertEqual(self.call(f"requests/{cse_req['id']}/handle/", {'decision': 'fulfill', 'expected_return_date': due}).status_code, 403)
        self.assertEqual(self.call(f"requests/{cse_req['id']}/handle/", {'decision': 'reject'}).status_code, 403)

        bell_da = self.client.get(BASE + 'notifications/pending-requests/')
        self.assertEqual(bell_da.status_code, 200)
        self.assertEqual(bell_da.json()['count'], 2)  # cse_req + ok_cons (excludes other_dept)

        # 3. Staff & Superadmin bell scoping
        self.login_as(self.staff)
        bell_staff = self.client.get(BASE + 'notifications/pending-requests/').json()
        self.assertEqual(bell_staff['count'], 2)
        self.login_as(self.other)
        bell_other = self.client.get(BASE + 'notifications/pending-requests/').json()
        self.assertEqual(bell_other['count'], 1)
        self.login_as(self.admin)
        bell_super = self.client.get(BASE + 'notifications/pending-requests/').json()
        self.assertEqual(bell_super['count'], 3)

        # 4. Staff direct issue: returnable without due date fails (400), consumable succeeds (200)
        self.login_as(self.staff)
        self.assertEqual(
            self.call('stock/issue/', self.token(codes=self.led.barcode, roll='ROLL01', department=self.department.pk, remarks='No due')).status_code,
            400,
        )
        self.assertEqual(
            self.call('stock/issue/', self.token(codes=consumable.barcode, roll='ROLL01', department=self.department.pk, remarks='Wire ok')).status_code,
            200,
        )

        # 5. Staff fulfills returnable request using requester's expected_return_date fallback -> bell decrements
        fulfill = self.call(f"requests/{cse_req['id']}/handle/", {'decision': 'fulfill'})
        self.assertEqual(fulfill.status_code, 200, fulfill.content)
        self.assertEqual(self.client.get(BASE + 'notifications/pending-requests/').json()['count'], 1)

    def test_image_auto_compression_and_command(self):
        import io
        import tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.core.management import call_command
        from django.test import override_settings
        from PIL import Image
        from inventory import quantity as stock
        from inventory.models import ItemTypeImage

        # Build a large 2400x1800 photographic gradient JPEG & PNG
        def make_big_image(fmt, quality=98):
            im = Image.new('RGB', (2400, 1800))
            pixels = im.load()
            for y in range(0, 1800, 4):
                for x in range(0, 2400, 4):
                    r = (x * 255) // 2400
                    g = (y * 255) // 1800
                    b = ((x ^ y) * 255) // 2400
                    for dy in range(4):
                        for dx in range(4):
                            pixels[x + dx, y + dy] = (r, g, b)
            buf = io.BytesIO()
            if fmt == 'JPEG':
                im.save(buf, format='JPEG', quality=quality)
            else:
                im.save(buf, format='PNG', compress_level=1)
            return buf.getvalue()

        big_jpg = make_big_image('JPEG', quality=98)
        big_png = make_big_image('PNG')

        with tempfile.TemporaryDirectory() as tmpdir, override_settings(MEDIA_ROOT=tmpdir):
            self.client.force_login(self.staff)
            comp = stock.receive(self.staff, uuid4(), 'Sensor Array Compress', 3, self.department)
            it_id = comp.item_type_id

            # 1. Auto-compression on upload
            up = self.client.post(
                BASE + f'item-types/{it_id}/images/',
                {
                    'images': [
                        SimpleUploadedFile('big.jpg', big_jpg, content_type='image/jpeg'),
                        SimpleUploadedFile('big.png', big_png, content_type='image/png'),
                    ],
                },
                format='multipart',
            )
            self.assertEqual(up.status_code, 201, up.content)
            imgs = ItemTypeImage.objects.filter(item_type_id=it_id).order_by('pk')
            self.assertEqual(imgs.count(), 2)
            with open(imgs[0].image.path, 'rb') as f:
                saved_jpg = f.read()
            self.assertLess(len(saved_jpg), len(big_jpg))
            with Image.open(io.BytesIO(saved_jpg)) as out_im:
                self.assertLessEqual(max(out_im.size), 1600)
                self.assertEqual(out_im.format, 'JPEG')

            with open(imgs[1].image.path, 'rb') as f:
                saved_png = f.read()
            self.assertLess(len(saved_png), len(big_png))
            with Image.open(io.BytesIO(saved_png)) as out_im:
                self.assertLessEqual(max(out_im.size), 1600)
                self.assertEqual(out_im.format, 'PNG')

            # 2. Management command compresses pre-existing oversized image on disk
            legacy = ItemTypeImage.objects.create(
                item_type_id=it_id,
                image=SimpleUploadedFile('legacy.jpg', big_jpg, content_type='image/jpeg'),
                label='Legacy',
                uploaded_by=self.staff,
            )
            orig_size = len(open(legacy.image.path, 'rb').read())
            self.assertEqual(orig_size, len(big_jpg))

            # Dry run leaves file untouched
            out_dry = io.StringIO()
            call_command('compress_existing_images', '--dry-run', stdout=out_dry)
            self.assertIn('[DRY-RUN]', out_dry.getvalue())
            self.assertEqual(len(open(legacy.image.path, 'rb').read()), orig_size)

            # Real run shrinks file in place
            out_real = io.StringIO()
            call_command('compress_existing_images', stdout=out_real)
            new_size = len(open(legacy.image.path, 'rb').read())
            self.assertLess(new_size, orig_size)
            with Image.open(legacy.image.path) as out_im:
                self.assertLessEqual(max(out_im.size), 1600)
            # Re-run is idempotent (already optimal)
            out_again = io.StringIO()
            call_command('compress_existing_images', stdout=out_again)
            self.assertIn('compressed=0', out_again.getvalue())

    def test_inventory_filters_category_subcategory_and_images(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        import tempfile
        from inventory import quantity as stock
        from inventory.models import Category, ItemTypeImage, SubCategory

        cat_a = Category.objects.create(name='Electronics Filter', code='ELCF')
        cat_b = Category.objects.create(name='Tools Filter', code='TLSF')
        sub_a1 = SubCategory.objects.create(category=cat_a, name='Sensors Filter', code='SNSF')
        sub_a2 = SubCategory.objects.create(category=cat_a, name='Cables Filter', code='CBLF')

        c1 = stock.receive(self.staff, uuid4(), 'Ultrasonic Filter', 5, self.department, category=cat_a, sub_category=sub_a1)
        c2 = stock.receive(self.staff, uuid4(), 'USB Cable Filter', 8, self.department, category=cat_a, sub_category=sub_a2)
        c3 = stock.receive(self.staff, uuid4(), 'Plier Filter', 4, self.department, category=cat_b)

        png_bytes = bytes.fromhex(
            '89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de'
            '0000000c4944415408d763f8ffff3f0005fe02fea7d92e540000000049454e44ae426082'
        )
        with tempfile.TemporaryDirectory() as tmpdir, override_settings(MEDIA_ROOT=tmpdir):
            self.client.force_login(self.staff)
            ItemTypeImage.objects.create(
                item_type=c1.item_type,
                image=SimpleUploadedFile('c1.png', png_bytes, content_type='image/png'),
                uploaded_by=self.staff,
            )
            # Options includes categories & sub_categories
            opts = self.client.get(BASE + 'options/').json()
            self.assertTrue(any(x['id'] == cat_a.pk for x in opts['categories']))
            self.assertTrue(any(x['id'] == sub_a1.pk for x in opts['sub_categories']))

            # Filter by category
            by_cat = {r['id'] for r in self.client.get(BASE + f'inventory/?category={cat_a.pk}').json()['results']}
            self.assertEqual(by_cat, {c1.pk, c2.pk})

            # Filter by sub_category
            by_sub = {r['id'] for r in self.client.get(BASE + f'inventory/?sub_category={sub_a1.pk}').json()['results']}
            self.assertEqual(by_sub, {c1.pk})

            # Filter without image
            no_img = {r['id'] for r in self.client.get(BASE + 'inventory/?has_image=without').json()['results']}
            self.assertNotIn(c1.pk, no_img)
            self.assertIn(c2.pk, no_img)
            self.assertIn(c3.pk, no_img)

            # Filter with image
            with_img = {r['id'] for r in self.client.get(BASE + 'inventory/?has_image=with').json()['results']}
            self.assertEqual(with_img, {c1.pk})

            # Combined filter: category + without image
            comb = {r['id'] for r in self.client.get(BASE + f'inventory/?category={cat_a.pk}&has_image=without').json()['results']}
            self.assertEqual(comb, {c2.pk})
