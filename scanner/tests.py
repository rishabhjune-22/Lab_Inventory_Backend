from datetime import date as _d, timedelta as _td
_DUE = _d.today() + _td(days=7)
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from accounts.services import submit_requester_signup
from inventory.models import Borrowing, Component, Department, Event, Recipient
from inventory.quantity import issue, receive
from inventory.test_support import make_staff
from .models import ScannerSession, ScannerTransaction


class ScannerAPITests(TestCase):
    def setUp(self):
        cache.clear()
        self.password='Scanner-staff-2026'
        self.staff=make_staff('mobile-staff',password=self.password)
        self.other_dept=Department.objects.create(code='ME',name='Mechanical')
        self.other=make_staff('other-mobile',password=self.password,department=self.other_dept)
        self.admin=get_user_model().objects.create_superuser('scanner-admin',password=self.password)
        self.led=receive(self.staff,uuid4(),'Red LED',100)
        self.keyboard=receive(self.staff,uuid4(),'Keyboard',10,unit='units')
        self.foreign=receive(self.other,uuid4(),'Red LED',9)
        self.recipient=Recipient.objects.create(identifier='ROLL01',full_name='Student One',email='roll@iitbhilai.ac.in')
        self.client=Client(enforce_csrf_checks=True)
        self.session=self.login(self.staff)
        self.headers=self.auth_headers(self.session)

    def post(self,path,data,headers=None):
        return self.client.post('/api/v1/'+path,json.dumps(data),content_type='application/json',**(self.headers if headers is None else headers))

    def login(self,user,device='ANDROID-TEST'):
        response=self.client.post('/api/v1/auth/login/',json.dumps({'username':user.email or user.username,'password':self.password,'device_id':device,'device_label':'Test phone'}),content_type='application/json')
        self.assertEqual(response.status_code,200,response.content)
        return response.json()

    def auth_headers(self,session,department=None):
        return {'HTTP_AUTHORIZATION':'Bearer '+session['access'],'HTTP_X_DEVICE_ID':session['device_id'],'HTTP_X_DEPARTMENT_ID':str(department or self.staff.staff_profile.department_id)}

    def payload(self,items=None):
        return {'client_tx_id':str(uuid4()),'device_id':'ANDROID-TEST','recipient_id':'ROLL01','purpose':'Lab practical','expected_return_date':_DUE.isoformat(),'items':items or [{'barcode':self.led.barcode,'quantity':3},{'barcode':self.keyboard.barcode,'quantity':2}]}

    def submit(self,payload=None,key=None,headers=None):
        headers=dict(headers or self.headers); headers['HTTP_IDEMPOTENCY_KEY']=str(key or uuid4())
        return self.post('transactions/issue/',payload or self.payload(),headers)

    def test_login_existing_accounts_departments_lookup_and_web_stock_sync(self):
        self.assertEqual(len(self.session['departments']),1)
        response=self.client.get('/api/v1/inventory/components/lookup/',{'barcode':self.led.barcode},**self.headers)
        self.assertEqual(response.json()['available_quantity'],100)
        response=self.submit()
        self.assertEqual(response.status_code,201,response.content)
        self.assertEqual(Component.objects.get(pk=self.led.pk).available,97)
        self.assertEqual(Component.objects.get(pk=self.keyboard.pk).available,8)
        self.assertEqual(set(Borrowing.objects.values_list('quantity',flat=True)),{2,3})
        web=Client();web.force_login(self.staff)
        history=web.get(reverse('history'),{'q':'ROLL01'})
        self.assertContains(history,'Mobile')
        self.assertContains(history,self.keyboard.barcode)
        self.assertEqual(Event.objects.filter(action='issue').count(),2)
        lookup=self.client.get('/api/v1/inventory/components/lookup/',{'barcode':self.keyboard.barcode},**self.headers)
        self.assertEqual(lookup.json()['available_quantity'],8)

    def test_repeat_issue_and_changed_payload_cannot_deduct_twice(self):
        payload=self.payload(); key=uuid4()
        response=self.submit(payload,key)
        repeated=self.submit(payload,key)
        self.assertEqual(repeated.status_code,200)
        self.assertEqual(response.json(),repeated.json())
        payload['items'][0]['quantity']=4
        self.assertEqual(self.submit(payload,key).status_code,409)
        self.assertEqual(Component.objects.get(pk=self.led.pk).available,97)
        self.assertEqual(ScannerTransaction.objects.count(),1)
        status=self.client.get(f'/api/v1/transactions/status/{key}/',**self.headers)
        self.assertTrue(status.json()['found'])
        self.assertEqual(status.json()['receipt'],response.json())

    def test_client_transaction_id_and_user_device_binding(self):
        payload=self.payload();key=uuid4();self.submit(payload,key)
        self.assertEqual(self.submit(payload,uuid4()).status_code,409)
        other_session=self.login(self.other)
        other_headers=self.auth_headers(other_session,self.other_dept.pk)
        self.assertEqual(self.submit(payload,key,other_headers).status_code,409)
        self.assertFalse(self.client.get(f'/api/v1/transactions/status/{key}/',**other_headers).json()['found'])
        headers=dict(self.headers);headers['HTTP_X_DEVICE_ID']='SOMEONE-ELSE'
        self.assertEqual(self.submit(headers=headers).status_code,403)

    def test_shared_barcode_uses_staff_department_and_admin_selection(self):
        self.assertEqual(self.foreign.barcode,self.led.barcode)
        other_headers=self.auth_headers(self.login(self.other),self.other_dept.pk)
        self.assertEqual(self.client.get('/api/v1/inventory/components/lookup/',{'barcode':self.led.barcode},**other_headers).json()['available_quantity'],9)
        forbidden=dict(self.headers);forbidden['HTTP_X_DEPARTMENT_ID']=str(self.other_dept.pk)
        self.assertEqual(self.submit(headers=forbidden).status_code,403)
        admin=self.login(self.admin)
        admin_headers=self.auth_headers(admin,self.other_dept.pk)
        self.assertEqual(self.submit(self.payload([{'barcode':self.led.barcode,'quantity':2}]),headers=admin_headers).status_code,201)
        self.assertEqual(Component.objects.get(pk=self.foreign.pk).available,7)
        self.assertEqual(Component.objects.get(pk=self.led.pk).available,100)

    def test_stock_limits_atomic_rollback_and_duplicate_barcode_quantities(self):
        response=self.submit(self.payload([{'barcode':self.led.barcode,'quantity':5},{'barcode':self.keyboard.barcode,'quantity':11}]))
        self.assertEqual(response.status_code,400)
        self.assertEqual(Component.objects.get(pk=self.led.pk).available,100)
        self.assertFalse(ScannerTransaction.objects.exists())
        self.assertFalse(Borrowing.objects.exists())
        response=self.submit(self.payload([{'barcode':self.keyboard.barcode,'quantity':1},{'barcode':self.keyboard.barcode,'quantity':2}]))
        self.assertEqual(response.status_code,201,response.content)
        self.assertEqual(Borrowing.objects.get().quantity,3)
        for quantity in [0,-1,True,1.5,'3']:
            self.assertEqual(self.submit(self.payload([{'barcode':self.led.barcode,'quantity':quantity}])).status_code,400)

    def test_web_issue_is_visible_in_app_and_returns_update_web_borrowing(self):
        loan=issue(self.staff,uuid4(),{self.keyboard.pk:3},'ROLL01',due_date=_DUE)[self.keyboard.pk][0]
        active=self.client.get('/api/v1/transactions/active-issues/',{'barcode':self.keyboard.barcode},**self.headers).json()
        self.assertEqual(active['active_issues'][0]['issue_transaction_id'],f'BOR-{loan.pk}')
        key=uuid4();headers=dict(self.headers,HTTP_IDEMPOTENCY_KEY=str(key))
        body={'client_tx_id':str(uuid4()),'device_id':'ANDROID-TEST','issue_transaction_id':f'BOR-{loan.pk}','barcode':self.keyboard.barcode,'return_quantity':2,'condition':'GOOD','damaged_quantity':1,'close_issue':True,'remarks':'One damaged; one missing'}
        response=self.post('transactions/return/',body,headers)
        self.assertEqual(response.status_code,201,response.content)
        self.assertEqual(self.post('transactions/return/',body,headers).status_code,200)
        loan.refresh_from_db()
        self.assertEqual((loan.returned,loan.damaged,loan.missing),(1,1,1))
        self.assertIsNotNone(loan.closed_at)
        self.assertEqual(Component.objects.get(pk=self.keyboard.pk).available,8)
        self.assertEqual(Component.objects.get(pk=self.keyboard.pk).blocked,1)
        body['client_tx_id']=str(uuid4());headers['HTTP_IDEMPOTENCY_KEY']=str(uuid4())
        self.assertEqual(self.post('transactions/return/',body,headers).status_code,400)

    def test_partial_return_leaves_remainder_open_and_cannot_access_foreign_loan(self):
        loan=issue(self.staff,uuid4(),{self.led.pk:5},'ROLL01',due_date=_DUE)[self.led.pk][0]
        body={'client_tx_id':str(uuid4()),'device_id':'ANDROID-TEST','issue_transaction_id':f'BOR-{loan.pk}','barcode':self.led.barcode,'return_quantity':2,'condition':'GOOD'}
        headers=dict(self.headers,HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        self.assertEqual(self.post('transactions/return/',body,headers).status_code,201)
        loan.refresh_from_db();self.assertEqual(loan.outstanding,3);self.assertIsNone(loan.closed_at)
        other_headers=self.auth_headers(self.login(self.other),self.other_dept.pk);other_headers['HTTP_IDEMPOTENCY_KEY']=str(uuid4())
        body['client_tx_id']=str(uuid4())
        self.assertEqual(self.post('transactions/return/',body,other_headers).status_code,404)

    def test_auth_revocation_password_change_and_refresh(self):
        refresh=self.post('auth/refresh/',{'refresh':self.session['refresh']},{}).json()
        self.assertIn('access',refresh)
        self.assertEqual(self.post('auth/refresh/',{'refresh':self.session['access']},{}).status_code,401)
        self.staff.set_password('Changed-pass-2026');self.staff.save()
        self.assertEqual(self.client.get('/api/v1/departments/',**self.headers).status_code,401)
        self.assertEqual(self.post('auth/refresh/',{'refresh':self.session['refresh']},{}).status_code,401)

    def test_logout_and_expired_sessions_and_cookie_only_denial(self):
        web=Client();web.force_login(self.staff)
        self.assertEqual(web.get('/api/v1/departments/').status_code,401)
        self.assertEqual(self.post('auth/logout/',{}).status_code,200)
        self.assertEqual(self.client.get('/api/v1/departments/',**self.headers).status_code,401)
        new=self.login(self.staff)
        ScannerSession.objects.update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.client.get('/api/v1/departments/',**self.auth_headers(new)).status_code,401)

    def test_requesters_unapproved_staff_and_unauthenticated_clients_cannot_issue(self):
        requester=submit_requester_signup('Student','STU01','CSE','student-scan@iitbhilai.ac.in','B.Tech',self.password)
        body={'username':requester.email,'password':self.password,'device_id':'ANDROID-TEST','device_label':'Phone'}
        self.assertEqual(self.post('auth/login/',body,{}).status_code,403)
        self.assertEqual(self.client.get('/api/v1/inventory/components/lookup/',{'barcode':self.led.barcode}).status_code,401)
        profile=self.staff.staff_profile;profile.status='pending';profile.save()
        self.assertEqual(self.submit().status_code,403)

    def test_directory_api_device_registration_and_validation(self):
        result=self.client.get('/api/v1/directory/recipients/',{'q':'ROLL','field':'id'},**self.headers).json()
        self.assertEqual(result['results'][0]['recipient_id'],'ROLL01')
        self.assertEqual(self.post('devices/register/',{'device_id':'ANDROID-TEST','device_label':'Lab phone','public_key_pem':''}).status_code,200)
        self.assertEqual(self.client.get('/api/v1/transactions/issue/',**self.headers).status_code,405)
        self.assertEqual(self.client.post('/api/v1/auth/login/','{',content_type='application/json').status_code,400)
        self.assertEqual(self.client.post('/api/v1/auth/login/',{}).status_code,415)


class ConcurrentScannerTests(TransactionTestCase):
    def test_concurrent_replay_commits_one_shared_stock_issue(self):
        cache.clear()
        staff=make_staff('scan-race',password='Scanner-pass-2026')
        component=receive(staff,uuid4(),'Red LED',3)
        login=Client().post('/api/v1/auth/login/',json.dumps({'username':staff.email,'password':'Scanner-pass-2026','device_id':'PHONE','device_label':'Phone'}),content_type='application/json').json()
        headers={'HTTP_AUTHORIZATION':'Bearer '+login['access'],'HTTP_X_DEVICE_ID':'PHONE','HTTP_IDEMPOTENCY_KEY':str(uuid4())}
        body=json.dumps({'client_tx_id':str(uuid4()),'device_id':'PHONE','recipient_id':'ROLL01','purpose':'Race test','expected_return_date':_DUE.isoformat(),'items':[{'barcode':component.barcode,'quantity':2}]})
        barrier=Barrier(2)
        def attempt(_):
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                return Client().post('/api/v1/transactions/issue/',body,content_type='application/json',**headers).status_code
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(attempt,[1,2]))
        self.assertCountEqual(results,[201,200])
        component.refresh_from_db();self.assertEqual(component.available,1)
        self.assertEqual(Borrowing.objects.count(),1)
        self.assertEqual(ScannerTransaction.objects.count(),1)
