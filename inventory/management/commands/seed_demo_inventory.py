"""Populate existing departments with clearly marked, repeat-safe demo stock."""
from uuid import NAMESPACE_URL, uuid4, uuid5
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from inventory.quantity import receive
from inventory.models import Category, Department, Operation


# Quantities are individual pieces or units for every stock type.
DEMO_STOCK = (
    ('RES', 'Resistor 10kΩ', 'component', 100, 'ELEC', 'Electronic Components'),
    ('TRANS', 'BC547 transistor', 'component', 100, 'ELEC', 'Electronic Components'),
    ('MOUSE', 'USB mouse', 'equipment', 5, 'COMP', 'Computing Hardware'),
    ('KEYBOARD', 'USB keyboard', 'equipment', 5, 'COMP', 'Computing Hardware'),
    ('LAN', 'CAT6 LAN cable 2m', 'equipment', 10, 'NETW', 'Networking Equipment'),
    ('BATTERY', 'AA battery 1.5V', 'consumable', 40, 'SUPPLY', 'Lab Consumables'),
    ('ARDUINO', 'Arduino Uno R3', 'equipment', 5, 'DEVB', 'Development Boards'),
    ('ESP32', 'ESP32 DevKit', 'equipment', 5, 'DEVB', 'Development Boards'),
    ('RPI', 'Raspberry Pi 4 Model B', 'equipment', 3, 'DEVB', 'Development Boards'),
)


class Command(BaseCommand):
    help = 'Add DEMO inventory to existing departments, without duplicating it on later runs.'

    def add_arguments(self, parser):
        parser.add_argument('--department', action='append', dest='department_codes', help='Department code, repeatable. Default: all existing departments.')
        parser.add_argument('--user', help='Existing active superadmin username to record as the stock operator. Default: first active superadmin.')

    def handle(self, *args, **options):
        users = get_user_model().objects.filter(is_active=True, is_superuser=True).order_by('pk')
        if options['user']:
            users = users.filter(username=options['user'])
        actor = users.first()
        if actor is None:
            raise CommandError('An existing active superadmin is required. Run createsuperuser first, or select one with --user.')
        departments = Department.objects.order_by('code')
        if options['department_codes']:
            requested = {code.strip().upper() for code in options['department_codes']}
            departments = departments.filter(code__in=requested)
            missing = requested - set(departments.values_list('code', flat=True))
            if missing:
                raise CommandError('Unknown department code(s): ' + ', '.join(sorted(missing)))
        departments = list(departments)
        if not departments:
            raise CommandError('Create at least one department in the superadmin panel before seeding demo inventory.')
        try:
            summaries = self.seed(actor, departments)
        except ValidationError as error:
            raise CommandError('Demo stock was not added: ' + ' '.join(error.messages)) from error
        for department, count, skipped in summaries:
            if skipped:
                self.stdout.write(f'{department.code}: demo stock already loaded; existing stock and history were left unchanged.')
            else:
                self.stdout.write(self.style.SUCCESS(f'{department.code}: added 9 demo component types, {count} department stock records with shared item-type barcodes.'))
        self.stdout.write('Quantities are individual pieces/units. No users, loans, or requests were created.')

    @transaction.atomic
    def seed(self, actor, departments):
        summaries = []
        for department in departments:
            marker = uuid5(NAMESPACE_URL, f'iit-bhilai/inventory/demo-stock/v1/department/{department.pk}')
            if Operation.objects.filter(token=marker).exists():
                summaries.append((department, 0, True))
                continue
            # The marker and every receipt commit together, so a failed run can be retried.
            Operation.objects.create(token=marker)
            count = 0
            for key, name, kind, quantity, category_code, category_name in DEMO_STOCK:
                category = Category.objects.filter(code__iexact=category_code).first() or Category.objects.filter(name__iexact=category_name).first()
                if category is None:
                    category = Category.objects.create(code=category_code, name=category_name)
                component = receive(
                    actor, uuid4(), f'DEMO {name}', quantity,
                    department=department, category=category,
                    stock_type='consumable' if kind == 'consumable' else 'reusable',
                    unit='pcs' if kind != 'equipment' else 'units',
                    location=f'DEMO · {department.code} lab store', reference=f'DEMO-{department.code}-{key}',
                )
                count += 1
            summaries.append((department, count, False))
        return summaries
