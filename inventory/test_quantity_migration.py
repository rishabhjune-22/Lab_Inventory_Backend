"""Upgrade an independent empty database, avoiding any reversal of live quantity history."""
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4
from django.db import connections
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone


def check_quantity_upgrade():
    alias = 'quantity_migration_check'
    with tempfile.TemporaryDirectory(prefix='quantity-migration-') as folder:
        config = {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': str(Path(folder) / 'upgrade.sqlite3'),
            'ATOMIC_REQUESTS': False,
            'AUTOCOMMIT': True,
            'CONN_MAX_AGE': 0,
            'CONN_HEALTH_CHECKS': False,
            'OPTIONS': {},
            'TIME_ZONE': connections['default'].settings_dict.get('TIME_ZONE'),
        }
        connections.databases[alias] = config
        connection = connections[alias]
        try:
            executor = MigrationExecutor(connection)
            old = [('inventory', '0003_alter_component_name_and_more'), ('accounts', '0002_requesterprofile')]
            executor.migrate(old)
            apps = executor.loader.project_state(old).apps
            def model(app, name): return apps.get_model(app, name).objects.using(alias)
            user = model('auth','User').create(username='preserved',password='unchanged-hash',is_staff=True)
            dept = model('inventory','Department').create(code='LAB',name='Pilot laboratory')
            component = model('inventory','Component').create(name='Red LED',department_id=dept.pk,spare_pieces=2)
            available = model('inventory','Item').create(component_id=component.pk,kind='packet',status='available',pieces=5,initial_quantity=5)
            incomplete = model('inventory','Item').create(component_id=component.pk,kind='packet',status='incomplete',pieces=4,initial_quantity=5)
            issued = model('inventory','Item').create(component_id=component.pk,kind='packet',status='issued',pieces=5,initial_quantity=5)
            keyboard = model('inventory','Component').create(name='Keyboard',department_id=dept.pk)
            model('inventory','Item').create(component_id=keyboard.pk,kind='equipment',status='damaged',pieces=1,initial_quantity=1,asset_tag='OLD-TAG')
            loan = model('inventory','Loan').create(item_id=issued.pk,student_roll='OLD01',issued_by_id=user.pk)
            closed = model('inventory','Loan').create(item_id=incomplete.pk,student_roll='OLD02',issued_by_id=user.pk,returned_at=timezone.now(),returned_by_id=user.pk,received=4,missing=1)
            event = model('inventory','Event').create(action='issue',staff_id=user.pk,component_id=component.pk,item_id=issued.pk,loan_id=loan.pk,quantity=5)
            profiles = []
            for index, course in enumerate(['B.Tech','b.tech']):
                student = model('auth','User').create(username=f'student{index}',password='unchanged-student-hash')
                recipient = model('inventory','Recipient').create(identifier=f'ROLL{index}',full_name='Student',email=f'old{index}@iitbhilai.ac.in')
                profiles.append(model('accounts','RequesterProfile').create(user_id=student.pk,recipient_id=recipient.pk,full_name='Student',roll_number=f'ROLL{index}',branch='LAB',course=course,email=recipient.email))
            # Cart migration depends on the academic catalog; upgrade it after seeding legacy courses.
            executor = MigrationExecutor(connection)
            cart_stage = [('requisitions', '0003_stockrequest_cancelled_at_alter_stockrequest_status')]
            executor.migrate(cart_stage)
            apps = executor.loader.project_state(cart_stage).apps
            cart = model('requisitions','Cart').create(requester_id=profiles[0].pk)
            old_revision = cart.revision
            model('requisitions','CartLine').create(cart_id=cart.pk,item_id=available.pk,quantity=1)
            model('requisitions','CartLine').create(cart_id=cart.pk,item_id=issued.pk,quantity=1)
            request = model('requisitions','StockRequest').create(requester_id=profiles[0].pk,token=uuid4())
            model('requisitions','RequestLine').create(request_id=request.pk,item_id=available.pk,quantity=1)
            cancelled_at=timezone.now()
            cancelled_request=model('requisitions','StockRequest').create(requester_id=profiles[0].pk,token=uuid4(),status='cancelled',cancelled_at=cancelled_at)
            model('requisitions','RequestLine').create(request_id=cancelled_request.pk,item_id=available.pk,quantity=1)
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
            apps = executor.loader.project_state(executor.loader.graph.leaf_nodes()).apps
            converted = model('inventory','Component').get(pk=component.pk)
            assert converted.available == 11  # 5 full + 4 loose + 2 recorded spares.
            assert model('inventory','Component').get(pk=keyboard.pk).blocked == 1
            assert 'inventory_item' not in connection.introspection.table_names()
            assert 'inventory_loan' not in connection.introspection.table_names()
            assert 'spare_pieces' not in {field.name for field in apps.get_model('inventory', 'Component')._meta.fields}
            assert model('inventory','Event').get(pk=event.pk).quantity == 5
            assert model('inventory','Event').get(pk=event.pk).borrowing_id is not None
            assert model('inventory','Event').get(pk=event.pk).student_roll == 'OLD01'
            assert 'legacy_loan' not in {field.name for field in apps.get_model('inventory', 'Borrowing')._meta.fields}
            assert model('inventory','Borrowing').get(student_roll='OLD01').quantity == 5
            shortage = model('inventory','Borrowing').get(student_roll='OLD02')
            assert (shortage.returned,shortage.missing) == (4,1)
            cartline = model('requisitions','CartLine').get()
            assert cartline.component_id == component.pk and cartline.quantity == 10
            assert model('requisitions','Cart').get(pk=cart.pk).revision != old_revision
            assert model('requisitions','RequestLine').get(request_id=request.pk).quantity == 5
            cancelled_line=model('requisitions','RequestLine').get(request_id=cancelled_request.pk)
            assert cancelled_line.cancelled_quantity == 5 and cancelled_line.quantity == 5
            cancellation=model('requisitions','RequestCancellation').get(request_id=cancelled_request.pk)
            assert cancellation.created_at == cancelled_at and cancellation.user_id == profiles[0].user_id
            assert model('requisitions','CancelledUnits').get(cancellation_id=cancellation.pk).quantity == 5
            assert model('auth','User').get(pk=user.pk).password == 'unchanged-hash'
            assert model('accounts','Course').count() == 1
            for profile, original in zip(profiles,['B.Tech','b.tech']):
                actual=model('accounts','RequesterProfile').get(pk=profile.pk)
                assert actual.course == original
                assert actual.course_option_id is not None
                assert model('auth','User').get(pk=actual.user_id).password == 'unchanged-student-hash'
        finally:
            connection.close()
            del connections[alias]
            connections.databases.pop(alias, None)


class QuantityMigrationTests(unittest.TestCase):
    def test_preserves_history_accounts_shortages_and_converts_stock_cart_and_requests(self):
        check_quantity_upgrade()
