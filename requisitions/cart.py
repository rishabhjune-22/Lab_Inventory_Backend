"""Persistent carts of item types and individual quantities; carts never reserve stock."""
from uuid import uuid4
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from inventory.models import Component, Operation
from .models import Cart, CartLine, StockRequest
from .services import create_request, requester_profile, validate_stock


def touch(cart):
    cart.revision = uuid4()
    cart.save(update_fields=['revision', 'updated_at'])


@transaction.atomic
def add_item(user, token, component_id, quantity):
    from inventory.validators import validate_positive_int
    validate_positive_int(quantity)
    profile = requester_profile(user)
    Operation.objects.create(token=token)
    component = get_object_or_404(Component, pk=component_id)
    cart, _ = Cart.objects.get_or_create(requester=profile)
    cart = Cart.objects.select_for_update().get(pk=cart.pk)
    line = cart.lines.filter(component=component).first()
    total = quantity + (line.quantity if line else 0)
    validate_stock(component, total)
    if not line and cart.lines.count() >= 100:
        raise ValidationError('Your cart can hold up to 100 department/item-type combinations.')
    if line:
        line.quantity = total
        line.save(update_fields=['quantity'])
    else:
        line = CartLine.objects.create(cart=cart, component=component, quantity=total)
    touch(cart)
    return line


@transaction.atomic
def update_item(user, token, line_id, quantity):
    profile = requester_profile(user)
    line = get_object_or_404(CartLine.objects.select_related('cart'), pk=line_id, cart__requester=profile)
    cart = Cart.objects.select_for_update().get(pk=line.cart_id)
    line = get_object_or_404(CartLine.objects.select_related('component'), pk=line_id, cart=cart)
    Operation.objects.create(token=token)
    validate_stock(line.component, quantity)
    line.quantity = quantity
    line.save(update_fields=['quantity'])
    touch(cart)
    return line


@transaction.atomic
def remove_item(user, token, line_id):
    profile = requester_profile(user)
    line = get_object_or_404(CartLine, pk=line_id, cart__requester=profile)
    cart = Cart.objects.select_for_update().get(pk=line.cart_id)
    Operation.objects.create(token=token)
    deleted, _ = cart.lines.filter(pk=line_id).delete()
    if not deleted:
        raise ValidationError('This item was already removed.')
    touch(cart)


@transaction.atomic
def checkout(user, revision, notes=''):
    profile = requester_profile(user)
    if StockRequest.objects.filter(requester=profile, token=revision).exists():
        raise ValidationError('This cart was already submitted. Check My requests.')
    cart = Cart.objects.select_for_update().filter(requester=profile).first()
    if cart is None or cart.revision != revision:
        raise ValidationError('Your cart has changed. Review the latest cart before submitting.')
    lines = list(cart.lines.values_list('component_id', 'quantity'))
    if not lines:
        raise ValidationError('Your cart is empty. Add an in-stock item first.')
    created = create_request(user, revision, lines, notes)
    cart.lines.all().delete()
    touch(cart)
    return created
