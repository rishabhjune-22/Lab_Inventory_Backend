from datetime import date, timedelta
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from inventory.models import Borrowing, EmailLog
from inventory.services.emails import send_due_reminder_email


class Command(BaseCommand):
    help = 'Send automated due-date reminders (5 days remaining and on the due date) for open borrowings.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--date',
            dest='target_date',
            default='',
            help='Override today date (YYYY-MM-DD) for testing.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='List matching borrowings without writing EmailLog rows or sending mail.',
        )

    def handle(self, *args, **options):
        raw_date = (options['target_date'] or '').strip()
        if raw_date:
            try:
                today = date.fromisoformat(raw_date)
            except ValueError as exc:
                raise CommandError(f'Invalid --date value: {raw_date}. Use YYYY-MM-DD.') from exc
        else:
            today = timezone.localdate()

        five_days_date = today + timedelta(days=5)
        qs = Borrowing.objects.select_related(
            'component', 'component__item_type', 'component__department', 'recipient',
        ).filter(closed_at__isnull=True)

        targets = [
            (EmailLog.EventType.DUE_REMINDER_5D, qs.filter(due_date=five_days_date)),
            (EmailLog.EventType.DUE_REMINDER_TODAY, qs.filter(due_date=today)),
        ]
        counts = {'matched': 0, 'sent': 0, 'skipped': 0, 'failed': 0, 'already_sent': 0, 'no_email': 0}

        for kind, queryset in targets:
            for borrowing in queryset.order_by('pk'):
                if borrowing.outstanding <= 0:
                    continue
                counts['matched'] += 1
                if options['dry_run']:
                    self.stdout.write(f'[DRY-RUN] {kind} -> borrowing #{borrowing.pk} ({borrowing.student_roll}, due {borrowing.due_date})')
                    continue
                dedupe_key = f'{kind}:{borrowing.pk}:{borrowing.due_date.isoformat()}'
                existing = EmailLog.objects.filter(dedupe_key=dedupe_key, status=EmailLog.Status.SENT).exists()
                if existing:
                    counts['already_sent'] += 1
                    continue
                log = send_due_reminder_email(borrowing, kind)
                if log is None:
                    counts['no_email'] += 1
                elif log.status == EmailLog.Status.SENT:
                    counts['sent'] += 1
                elif log.status == EmailLog.Status.SKIPPED:
                    counts['skipped'] += 1
                else:
                    counts['failed'] += 1

        self.stdout.write(
            f'Due reminders for {today} (5-day target {five_days_date}): '
            f'matched={counts["matched"]}, sent={counts["sent"]}, skipped={counts["skipped"]}, '
            f'failed={counts["failed"]}, already_sent={counts["already_sent"]}, no_email={counts["no_email"]}'
        )
