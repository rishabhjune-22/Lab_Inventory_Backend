from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from accounts.catalog_import import import_catalog


class Command(BaseCommand):
    help = 'Import the reviewed official IIT Bhilai academic catalogue snapshot, preserving existing records and stock ownership.'

    def add_arguments(self, parser):
        parser.add_argument('--user', help='Active superadmin username. Default: first active superadmin.')
        parser.add_argument('--dry-run', action='store_true', help='Validate and report changes without committing.')

    def handle(self, *args, **options):
        users = get_user_model().objects.filter(is_active=True, is_superuser=True).order_by('pk')
        if options['user']:
            users = users.filter(username=options['user'])
        actor = users.first()
        if actor is None:
            raise CommandError('An existing active superadmin is required.')
        try:
            result = import_catalog(actor, dry_run=options['dry_run'])
        except ValidationError as error:
            raise CommandError(' '.join(error.messages)) from error
        self.stdout.write(('DRY RUN: ' if options['dry_run'] else 'Imported: ') + ', '.join(f'{key}={value}' for key, value in result.items()))
        self.stdout.write('Existing IDs, names/codes, inactive settings, students, and inventory ownership were retained. Programme branches include the separately advertised executive tracks; dual-degree conversion options have no inferred specialization mappings.')
