"""Bearer-authenticated Android API backed by the portal's quantity services."""
import hashlib
import json
import re
from datetime import date, timedelta
from functools import wraps
from uuid import UUID
from django.contrib.auth import authenticate
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, OperationalError, transaction
from django.db.models import Q, F, Sum
from django.http import JsonResponse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from inventory import quantity
from inventory.models import Borrowing, Component, Recipient
from inventory.permissions import components_for, departments_for, staff_department_id
from inventory.services.common import extract_client_ip, record_audit, reset_audit_ip, set_audit_ip
from .models import ScannerDevice, ScannerSession, ScannerTransaction, WebScanEvent, WebScanSession


class APIError(Exception):
    def __init__(self, message, status=400):
        self.message, self.status = message, status


def text(data, field, maximum=400, required=True):
    value = data.get(field, '')
    if not isinstance(value, str) or len(value) > maximum or (required and not value.strip()):
        raise APIError(f'Enter a valid {field} (up to {maximum} characters).')
    return value.strip()


def integer(data, field, minimum=1):
    value = data.get(field)
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= 1000000:
        raise APIError(f'{field} must be an integer between {minimum} and 1,000,000.')
    return value


def uuid(value):
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise APIError('A valid transaction UUID is required.')


def tokens(session):
    payload = {'session': str(session.pk)}
    return {kind: signing.dumps(payload, salt=f'inventory.scanner.{kind}') for kind in ['access', 'refresh']}


def session_for(token, kind='access'):
    try:
        value = signing.loads(token, salt=f'inventory.scanner.{kind}', max_age=3600 if kind == 'access' else 30*86400)
        session = ScannerSession.objects.select_related('device__user').get(pk=value['session'], active=True, expires_at__gt=timezone.now())
    except (signing.BadSignature, ScannerSession.DoesNotExist, ValueError, KeyError, TypeError, ValidationError):
        raise APIError('Session expired or invalid. Sign in again.', 401)
    user = session.device.user
    if not constant_time_compare(session.auth_hash, user.get_session_auth_hash()):
        raise APIError('Credentials changed. Sign in again.', 401)
    staff_department_id(user)
    return session


def department_options(user):
    result = [{'id': str(dept.pk), 'code': dept.code, 'name': dept.name} for dept in departments_for(user)]
    if user.is_superuser and Component.objects.filter(department__isnull=True).exists():
        result.append({'id':'unassigned','code':'UNASSIGNED','name':'Unassigned stock'})
    return result


def selected_department(request, user):
    value = request.headers.get('X-Department-ID', '').strip()
    if value:
        if value not in {row['id'] for row in department_options(user)}:
            raise PermissionDenied('This department is outside your assigned access.')
        return value
    return None if user.is_superuser else staff_department_id(user)


def lookup(request, user, code):
    return quantity.lookup(code, user, selected_department(request, user))


def profile(component):
    on_loan = component.borrowings.filter(closed_at__isnull=True).aggregate(n=Sum(F('quantity')-F('returned')-F('damaged')-F('missing')))['n'] or 0
    return {
        'barcode':component.barcode, 'component_code':str(component.pk), 'name':component.name,
        'department':component.department.code if component.department_id else 'UNASSIGNED',
        'department_id':str(component.department_id) if component.department_id else 'unassigned',
        'category':component.category.name if component.category_id else 'Lab essentials',
        'component_type':'NON_CONSUMABLE' if component.stock_type=='reusable' else 'CONSUMABLE',
        'total_quantity':component.available+component.blocked+on_loan,
        'available_quantity':component.available, 'damaged_quantity':component.blocked, 'maintenance_quantity':0,
        'unit':component.unit, 'return_policy':'Returnable quantities' if component.stock_type=='reusable' else 'Consumed on issue',
        'current_status':'AVAILABLE' if component.available else 'DEPLETED',
    }


def _replay_response(existing, session, operation, digest, key, client_id):
    """Return cached receipt for an identical replay or raise 409 on payload mismatch."""
    if (
        existing.device_id != session.device_id
        or existing.kind != operation
        or existing.payload_hash != digest
        or existing.key != key
        or existing.client_tx_id != client_id
    ):
        raise APIError('This transaction identifier has already been used for a different operation.', 409)
    return existing.receipt, 200


@transaction.atomic
def mutation(request, session, data, operation):
    key, client_id = uuid(request.headers.get('Idempotency-Key')), uuid(data.get('client_tx_id'))
    user = session.device.user
    if data.get('device_id') != session.device.device_id:
        raise PermissionDenied('Transaction device does not match this session.')
    department = selected_department(request, user)
    digest = hashlib.sha256(json.dumps({'kind':operation,'department':str(department),'payload':data}, sort_keys=True, separators=(',',':')).encode()).hexdigest()
    existing = ScannerTransaction.objects.select_for_update().filter(Q(key=key)|Q(client_tx_id=client_id)).first()
    if existing:
        return _replay_response(existing, session, operation, digest, key, client_id)
    try:
        with transaction.atomic():
            recorded = ScannerTransaction.objects.create(key=key,client_tx_id=client_id,device=session.device,kind=operation,payload_hash=digest)
    except IntegrityError:
        existing = ScannerTransaction.objects.select_for_update().filter(Q(key=key)|Q(client_tx_id=client_id)).first()
        if existing:
            return _replay_response(existing, session, operation, digest, key, client_id)
        raise
    if operation == 'issue':
        roll = text(data,'recipient_id',50)
        purpose = text(data,'purpose',350)
        raw_items = data.get('items')
        if not isinstance(raw_items,list) or not 1 <= len(raw_items) <= 100:
            raise APIError('Select 1–100 item types.')
        selections = {}
        for raw in raw_items:
            if not isinstance(raw,dict): raise APIError('Invalid item entry.')
            component = lookup(request,user,text(raw,'barcode',30))
            count = integer(raw,'quantity')
            selections[component.pk] = selections.get(component.pk,0)+count
            if selections[component.pk] > 1000000: raise APIError('The combined quantity is too large.')
        due = data.get('expected_return_date')
        if due:
            try: due = date.fromisoformat(due)
            except (ValueError,TypeError): raise APIError('Expected return date must use YYYY-MM-DD.')
        quantity.issue(user,key,selections,roll,due or None,f'Mobile {recorded.pk}; {purpose}'[:400])
    else:
        raw_id = text(data,'issue_transaction_id',50)
        if not re.fullmatch(r'BOR-\d+',raw_id): raise APIError('Select a valid open borrowing.')
        borrowing = Borrowing.objects.filter(pk=int(raw_id[4:]),component__in=components_for(user)).select_related('component__item_type').first()
        if not borrowing: raise APIError('Open borrowing not found.',404)
        component = lookup(request,user,text(data,'barcode',30))
        if component.pk != borrowing.component_id: raise APIError('Barcode/department does not match the selected borrowing.')
        received = integer(data,'return_quantity',0)
        condition = data.get('condition')
        if condition not in ['GOOD','DAMAGED','UNDER_MAINTENANCE']: raise APIError('Choose a valid return condition.')
        damaged = integer(data,'damaged_quantity',0) if 'damaged_quantity' in data else (0 if condition=='GOOD' else received)
        close = data.get('close_issue',False)
        if not isinstance(close,bool): raise APIError('close_issue must be true or false.')
        quantity.accept_return(user,key,borrowing.pk,received,damaged,close,text(data,'remarks',400,False))
    receipt = {'transaction_id':f'MOB-{recorded.pk}','client_tx_id':str(client_id),'idempotency_key':str(key),'transaction_type':operation.upper(),'status':'CONFIRMED','processed_at':recorded.created_at.isoformat()}
    recorded.receipt = receipt
    recorded.save(update_fields=['receipt'])
    return receipt,201




def _web_session_payload(ws):
    return {
        'session_id': str(ws.pk),
        'pairing_code': ws.pairing_code,
        'qr_payload': f'LABSCAN:WEB:{ws.pairing_code}',
        'mode': ws.mode,
        'owner_username': ws.user.username,
        'owner_name': ws.user.get_full_name() or ws.user.username,
        'department_id': str(ws.department_id) if ws.department_id else '',
        'department_code': ws.department.code if ws.department_id else '',
        'expires_at': ws.expires_at.isoformat(),
    }


def _check_web_session_access(ws, user):
    if user.is_superuser or ws.user_id == user.pk:
        return
    user_dept = staff_department_id(user)
    if ws.department_id is not None and ws.department_id != user_dept:
        raise PermissionDenied('This web session belongs to a different department.')


def _extract_pairing_code(data):
    raw = text(data, 'pairing_code', 64, False) or text(data, 'qr_payload', 128, False)
    normalized = raw.strip().upper()
    if normalized.startswith('LABSCAN:WEB:'):
        normalized = normalized[len('LABSCAN:WEB:'):].strip()
    if not re.fullmatch(r'\d{6}', normalized):
        raise APIError('Enter a valid 6-digit pairing code or scan the web QR code.')
    return normalized


def _resolve_component_name(barcode, user, department_id):
    code_num = int(barcode[4:])
    qs = components_for(user).select_related('item_type').filter(item_type_id=code_num)
    if department_id:
        qs = qs.filter(department_id=department_id)
    comp = qs.first()
    if comp:
        return comp.name
    from inventory.models import ItemType
    it = ItemType.objects.filter(pk=code_num, is_active=True).first()
    return it.name if it else ''


@csrf_exempt
def api(request, operation, key=None):
    """Session cookies never authenticate these endpoints; bearer tokens are mandatory."""
    ip_token = set_audit_ip(extract_client_ip(request))
    try:
        expected = 'GET' if operation in ['ping','departments','lookup','recipients','active','status','web_active'] else 'POST'
        if request.method != expected: return JsonResponse({'detail':f'Use {expected}.'},status=405,headers={'Allow':expected})
        data = {}
        if expected=='POST':
            if request.content_type!='application/json': raise APIError('Use application/json.',415)
            if len(request.body)>65536: raise APIError('Request is too large.',413)
            try: data=json.loads(request.body)
            except (ValueError,UnicodeError): raise APIError('Invalid JSON.')
            if not isinstance(data,dict): raise APIError('Expected a JSON object.')
        if operation=='ping':
            return JsonResponse({'status':'ok','server_time_utc':timezone.now().isoformat(),'api_version':'1','architecture':'shared-barcode-quantities'})
        if operation=='login':
            identifier=text(data,'username',150)
            bucket='scanner-login:'+hashlib.sha256((request.META.get('REMOTE_ADDR','')+identifier.casefold()).encode()).hexdigest()
            attempts=cache.get(bucket,0)
            if attempts>=10: raise APIError('Too many login attempts. Try again in a minute.',429)
            password=data.get('password')
            if not isinstance(password,str) or len(password)>1024: raise APIError('Invalid credentials.',401)
            user=authenticate(request,username=identifier,password=password)
            if user is None:
                cache.set(bucket,attempts+1,60)
                raise APIError('Invalid credentials or account awaiting approval.',401)
            staff_department_id(user)
            device_id=text(data,'device_id',64)
            if not re.fullmatch(r'[A-Za-z0-9._:-]+',device_id): raise APIError('Invalid device identifier.')
            label=text(data,'device_label',128)
            device,_=ScannerDevice.objects.update_or_create(user=user,device_id=device_id,defaults={'label':label,'last_seen_at':timezone.now()})
            session=ScannerSession.objects.create(device=device,auth_hash=user.get_session_auth_hash(),expires_at=timezone.now()+timedelta(days=30))
            cache.delete(bucket)
            record_audit(user, 'scanner', 'scanner_login', target_type='scanner_device', target_id=device.pk, target_label=device_id, details=f'Device: {label or device_id}')
            return JsonResponse({**tokens(session),'device_id':device_id,'departments':department_options(user),'user':{'username':user.username,'full_name':user.get_full_name() or user.username,'role':'SUPERADMIN' if user.is_superuser else 'STAFF'}})
        if operation=='refresh':
            return JsonResponse(tokens(session_for(text(data,'refresh',2048),'refresh')))
        authorization=request.headers.get('Authorization','')
        if not authorization.startswith('Bearer '): raise APIError('Staff sign-in is required.',401)
        session=session_for(authorization[7:]); user=session.device.user
        if request.headers.get('X-Device-ID') != session.device.device_id: raise PermissionDenied('Device header does not match this session.')
        if operation=='logout':
            session.active=False; session.save(update_fields=['active'])
            record_audit(user, 'scanner', 'scanner_logout', target_type='scanner_device', target_id=session.device_id, target_label=session.device.device_id, details='Scanner signed out')
            return JsonResponse({'status':'signed_out'})
        if operation=='device':
            if text(data,'device_id',64)!=session.device.device_id: raise PermissionDenied('Wrong device.')
            session.device.label=text(data,'device_label',128)
            session.device.public_key_pem=text(data,'public_key_pem',8192,False)
            session.device.save(update_fields=['label','public_key_pem'])
            record_audit(user, 'scanner', 'scanner_device_register', target_type='scanner_device', target_id=session.device_id, target_label=session.device.device_id, details=f'Label: {session.device.label}')
            return JsonResponse({'device_id':session.device.device_id,'device_label':session.device.label,'status':'registered'})
        if operation=='departments': return JsonResponse({'results':department_options(user)})
        if operation=='lookup': return JsonResponse(profile(lookup(request,user,request.GET.get('barcode',''))))
        if operation=='recipients':
            query=request.GET.get('q','').strip()[:150]
            recipients=Recipient.objects.select_related('department')
            field={'id':'identifier','name':'full_name','dept':'department__name','email':'email'}.get(request.GET.get('field'),'full_name')
            recipients=recipients.filter(**{field+'__icontains':query})[:30] if len(query)>=2 else []
            return JsonResponse({'results':[{'recipient_id':r.identifier,'institutional_id':r.identifier,'full_name':r.full_name,'department':r.department.code if r.department_id else '', 'email':r.email,'eligible_to_borrow':True} for r in recipients]})
        if operation=='active':
            component=lookup(request,user,request.GET.get('barcode',''))
            loans=Borrowing.objects.filter(component=component,closed_at__isnull=True).select_related('recipient')
            return JsonResponse({'component':profile(component),'active_issues':[{'issue_transaction_id':f'BOR-{b.pk}','recipient_id':b.student_roll,'recipient_name':b.recipient.full_name if b.recipient_id else b.student_roll,'issued_quantity':b.quantity,'outstanding_quantity':b.outstanding,'issued_at':b.issued_at.isoformat(),'expected_return_date':b.due_date.isoformat() if b.due_date else None} for b in loans]})
        if operation=='status':
            record=ScannerTransaction.objects.filter(key=key,device=session.device).first()
            return JsonResponse({'idempotency_key':str(key),'found':bool(record),'status':'CONFIRMED' if record else 'NOT_FOUND','receipt':record.receipt if record else None})
        if operation=='web_active':
            now = timezone.now()
            WebScanSession.objects.filter(active=True, expires_at__lte=now).update(active=False)
            mode = request.GET.get('mode', '').strip().lower()
            qs = WebScanSession.objects.select_related('user', 'department').filter(active=True, user=user, expires_at__gt=now)
            if mode in ('issue', 'return'):
                qs = qs.filter(mode=mode)
            dept_header = request.headers.get('X-Department-ID', '').strip()
            if dept_header.isdigit():
                qs = qs.filter(Q(department_id=int(dept_header)) | Q(department__isnull=True))
            ws = qs.order_by('-updated_at', '-created_at').first()
            if not ws:
                return JsonResponse({'found': False, 'session': None})
            ws.paired_device = session.device
            ws.paired_at = now
            ws.save(update_fields=['paired_device', 'paired_at', 'updated_at'])
            return JsonResponse({'found': True, 'session': _web_session_payload(ws)})
        if operation=='web_pair':
            now = timezone.now()
            WebScanSession.objects.filter(active=True, expires_at__lte=now).update(active=False)
            code = _extract_pairing_code(data)
            ws = WebScanSession.objects.select_related('user', 'department').filter(active=True, pairing_code=code, expires_at__gt=now).first()
            if not ws:
                raise APIError('Pairing code not found or expired.', 404)
            _check_web_session_access(ws, user)
            mode = text(data, 'mode', 16, False).lower()
            if mode in ('issue', 'return') and ws.mode != mode:
                raise APIError(f'This pairing code is for Web {ws.mode.capitalize()}, not Web {mode.capitalize()}.', 400)
            ws.paired_device = session.device
            ws.paired_at = now
            ws.save(update_fields=['paired_device', 'paired_at', 'updated_at'])
            record_audit(user, 'scanner', 'web_scan_pair', target_type='web_scan_session', target_id=ws.pk, target_label=f'{ws.mode}:{ws.pairing_code}', department=ws.department, details=f'Paired device {session.device.device_id}')
            return JsonResponse({'session': _web_session_payload(ws)})
        if operation=='web_push':
            now = timezone.now()
            ws_id = uuid(data.get('session_id'))
            barcode = text(data, 'barcode', 30).upper()
            if not re.fullmatch(r'TYP-\d{6,12}', barcode):
                raise APIError('Scan a shared TYP barcode.')
            ws = WebScanSession.objects.select_related('user', 'department').filter(pk=ws_id, active=True, expires_at__gt=now).first()
            if not ws:
                raise APIError('Web scan session is closed or expired. Reconnect to the web page.', 404)
            _check_web_session_access(ws, user)
            comp_name = _resolve_component_name(barcode, user, ws.department_id)
            ev = WebScanEvent.objects.create(session=ws, barcode=barcode, component_name=comp_name, device=session.device, pushed_by=user)
            ws.paired_device = session.device
            ws.paired_at = now
            ws.expires_at = now + timedelta(hours=2)
            ws.save(update_fields=['paired_device', 'paired_at', 'expires_at', 'updated_at'])
            record_audit(user, 'scanner', f'web_scan_push_{ws.mode}', target_type='web_scan_session', target_id=ws.pk, target_label=barcode, department=ws.department, details=f'Sent {barcode} ({comp_name or "unknown"}) to web {ws.mode}')
            return JsonResponse({'event_id': ev.pk, 'barcode': ev.barcode, 'component_name': ev.component_name, 'mode': ws.mode, 'session_id': str(ws.pk), 'pairing_code': ws.pairing_code, 'created_at': ev.created_at.isoformat()}, status=201)
        receipt,status=mutation(request,session,data,operation)
        return JsonResponse(receipt,status=status)
    except APIError as error: return JsonResponse({'detail':error.message},status=error.status)
    except PermissionDenied as error: return JsonResponse({'detail':str(error)},status=403)
    except ValidationError as error: return JsonResponse({'detail':' '.join(error.messages)},status=400)
    except IntegrityError: return JsonResponse({'detail':'Transaction is already processing. Verify its status before retrying.'},status=503)
    except OperationalError: return JsonResponse({'detail':'Stock is busy. Verify transaction status, then retry the same identifier.'},status=503)
    finally:
        reset_audit_ip(ip_token)
