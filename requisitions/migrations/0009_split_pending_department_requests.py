"""Make existing pending requests visible to each department without exposing foreign lines."""
from uuid import uuid4
from django.db import migrations


def split_pending(apps, schema_editor):
    alias = schema_editor.connection.alias
    Request = apps.get_model('requisitions', 'StockRequest')
    Line = apps.get_model('requisitions', 'RequestLine')
    Cancellation = apps.get_model('requisitions', 'RequestCancellation')
    Units = apps.get_model('requisitions', 'CancelledUnits')
    for original in list(Request.objects.using(alias).all().order_by('pk')):
        groups = {}
        for line in Line.objects.using(alias).filter(request_id=original.pk).select_related('component').order_by('pk'):
            groups.setdefault(line.component.department_id, []).append(line)
        group = original.submission_group or original.token
        if len(groups) <= 1:
            Request.objects.using(alias).filter(pk=original.pk).update(department_id=next(iter(groups), None), submission_group=group)
            continue
        if original.status != 'pending':
            # Completed mixed requests retain the original approval/issue history.
            Request.objects.using(alias).filter(pk=original.pk).update(submission_group=group)
            continue
        parts, by_line = [], {}
        for index, (department_id, lines) in enumerate(groups.items()):
            if index == 0:
                part = original
                Request.objects.using(alias).filter(pk=part.pk).update(department_id=department_id, submission_group=group)
            else:
                part = Request.objects.using(alias).create(
                    requester_id=original.requester_id, token=uuid4(), submission_group=group,
                    department_id=department_id, status='pending', notes=original.notes, staff_notes=original.staff_notes,
                )
                Request.objects.using(alias).filter(pk=part.pk).update(created_at=original.created_at)
                Line.objects.using(alias).filter(pk__in=[line.pk for line in lines]).update(request_id=part.pk)
            parts.append((part.pk, lines))
            by_line.update({line.pk: part.pk for line in lines})
        # A past cancellation may have affected lines from multiple departments. Keep
        # its actor/time/quantities, moving each entry with its request line.
        for action in list(Cancellation.objects.using(alias).filter(request_id=original.pk)):
            entries = {}
            for entry in Units.objects.using(alias).filter(cancellation_id=action.pk):
                entries.setdefault(by_line[entry.line_id], []).append(entry.pk)
            for index, (request_id, entry_ids) in enumerate(entries.items()):
                if index == 0:
                    Cancellation.objects.using(alias).filter(pk=action.pk).update(request_id=request_id)
                else:
                    copied = Cancellation.objects.using(alias).create(request_id=request_id, token=uuid4(), user_id=action.user_id, created_at=action.created_at)
                    Units.objects.using(alias).filter(pk__in=entry_ids).update(cancellation_id=copied.pk)
        for request_id, lines in parts:
            if not any(line.quantity > line.cancelled_quantity for line in lines):
                latest = Cancellation.objects.using(alias).filter(request_id=request_id).order_by('-created_at').first()
                Request.objects.using(alias).filter(pk=request_id).update(status='cancelled', cancelled_at=latest.created_at if latest else original.created_at)


class Migration(migrations.Migration):
    dependencies = [('requisitions', '0008_stockrequest_department_and_more')]
    operations = [migrations.RunPython(split_pending, migrations.RunPython.noop)]
