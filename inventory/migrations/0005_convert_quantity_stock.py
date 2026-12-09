from collections import defaultdict
from uuid import uuid4
from django.db import migrations


def convert(apps, schema_editor):
    alias = schema_editor.connection.alias
    Component = apps.get_model('inventory', 'Component')
    ItemType = apps.get_model('inventory', 'ItemType')
    Item = apps.get_model('inventory', 'Item')
    Loan = apps.get_model('inventory', 'Loan')
    Borrowing = apps.get_model('inventory', 'Borrowing')
    Event = apps.get_model('inventory', 'Event')
    CartLine = apps.get_model('requisitions', 'CartLine')
    Cart = apps.get_model('requisitions', 'Cart')
    RequestLine = apps.get_model('requisitions', 'RequestLine')
    for component in Component.objects.using(alias).all().iterator():
        item_type, _ = ItemType.objects.using(alias).get_or_create(key=' '.join(component.name.split()).casefold(), defaults={'name': component.name})
        available, blocked = component.spare_pieces, 0
        location = 'Lab store'
        for item in Item.objects.using(alias).filter(component=component).iterator():
            if item.status in ['available', 'incomplete']:
                available += item.pieces
            elif item.status in ['damaged', 'maintenance']:
                blocked += item.pieces
            location = item.location or location
        Component.objects.using(alias).filter(pk=component.pk).update(item_type=item_type, available=available, blocked=blocked, location=location)
    borrowed = {}
    for loan in Loan.objects.using(alias).select_related('item').all().iterator():
        quantity = 5 if loan.item.kind == 'packet' else 1
        returned = (loan.received or 0) if loan.returned_at else 0
        missing = loan.missing if loan.returned_at else 0
        record = Borrowing.objects.using(alias).create(
            component_id=loan.item.component_id, student_roll=loan.student_roll, recipient_id=loan.recipient_id,
            quantity=quantity, returned=returned, missing=missing,
            issued_by_id=loan.issued_by_id, issued_at=loan.issued_at, due_date=loan.expected_return_date,
            closed_at=loan.returned_at, closed_by_id=loan.returned_by_id, remarks=loan.remarks,
            legacy_loan_id=loan.pk,
        )
        borrowed[loan.pk] = record.pk
        Event.objects.using(alias).filter(loan_id=loan.pk).update(borrowing_id=record.pk)
    groups = defaultdict(list)
    for line in CartLine.objects.using(alias).select_related('item').all().iterator():
        quantity = line.quantity * (5 if line.item.kind == 'packet' else 1)
        groups[(line.cart_id, line.item.component_id)].append((line.pk, quantity))
    for (cart_id, component_id), members in groups.items():
        first, _ = members[0]
        CartLine.objects.using(alias).filter(pk__in=[pk for pk, _ in members[1:]]).delete()
        CartLine.objects.using(alias).filter(pk=first).update(component_id=component_id, quantity=sum(qty for _, qty in members))
        Cart.objects.using(alias).filter(pk=cart_id).update(revision=uuid4())
    for line in RequestLine.objects.using(alias).select_related('item').all().iterator():
        RequestLine.objects.using(alias).filter(pk=line.pk).update(
            component_id=line.item.component_id,
            quantity=line.quantity * (5 if line.item.kind == 'packet' else 1),
            borrowing_id=borrowed.get(line.loan_id),
        )


class Migration(migrations.Migration):
    dependencies = [
        ('inventory', '0004_itemtype_component_available_component_blocked_and_more'),
        ('requisitions', '0004_cartline_component_requestline_borrowing_and_more'),
    ]
    # Irreversible: new quantity transactions cannot be reconstructed as packet/unit identities.
    operations = [migrations.RunPython(convert)]
