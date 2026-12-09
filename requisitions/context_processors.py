def requester_cart(request):
    if not request.user.is_authenticated or request.user.is_staff or request.user.is_superuser:
        return {'requester_cart_count': 0}
    profile = getattr(request.user, 'requester_profile', None)
    if profile is None:
        return {'requester_cart_count': 0}
    from .models import CartLine
    from django.db.models import Sum
    return {'requester_cart_count': CartLine.objects.filter(cart__requester=profile).aggregate(n=Sum('quantity'))['n'] or 0}
