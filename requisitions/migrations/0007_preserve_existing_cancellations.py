from uuid import uuid4
from django.db import migrations


def preserve(apps, schema_editor):
    alias = schema_editor.connection.alias
    Request = apps.get_model('requisitions', 'StockRequest')
    Cancellation = apps.get_model('requisitions', 'RequestCancellation')
    Units = apps.get_model('requisitions', 'CancelledUnits')
    for request in Request.objects.using(alias).filter(status='cancelled').select_related('requester').iterator():
        cancellation = Cancellation.objects.using(alias).create(request_id=request.pk, user_id=request.requester.user_id, token=uuid4(), created_at=request.cancelled_at or request.created_at)
        for line in request.lines.using(alias).all():
            line.cancelled_quantity = line.quantity
            line.save(using=alias, update_fields=['cancelled_quantity'])
            Units.objects.using(alias).create(cancellation_id=cancellation.pk, line_id=line.pk, quantity=line.quantity)


class Migration(migrations.Migration):
    dependencies = [('requisitions', '0006_cancelledunits_requestcancellation_and_more')]
    operations = [migrations.RunPython(preserve, migrations.RunPython.noop)]
