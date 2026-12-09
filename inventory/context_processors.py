"""Presentation labels only; permission checks remain in views and services."""
PAGE_TITLES = {
    'inventory': 'Inventory overview', 'staff_requests': 'Item requests',
    'issue': 'Issue items', 'return': 'Accept return',
    'repair': 'Release repaired stock',
    'history': 'Transaction history', 'catalog': 'Catalog & recipients',
    'catalog_add': 'Add catalog record', 'catalog_edit': 'Edit catalog record',
    'register_stock': 'Receive stock', 'detail': 'Item record', 'labels': 'Print labels',
    'superadmin': 'Administration', 'superadmin_department': 'Create department',
    'staff_assignment': 'Staff department', 'education_add': 'Academic options', 'education_edit': 'Academic options',
    'requester_stock': 'Available items', 'new_request': 'Custom request',
    'my_requests': 'My requests', 'view_cart': 'My cart',
}


def workspace_ui(request):
    user = request.user
    route = getattr(getattr(request, 'resolver_match', None), 'url_name', '')
    result = {'workspace_page_title': PAGE_TITLES.get(route, 'Lab workspace')}
    if not user.is_authenticated:
        return result
    name = user.get_full_name().strip() or user.username
    result['workspace_initials'] = ''.join(part[0] for part in name.split()[:2]).upper()
    if user.is_superuser:
        result.update(workspace_role='Superadmin', workspace_scope='All departments')
    elif user.is_staff:
        profile = getattr(user, 'staff_profile', None)
        result.update(workspace_role='Staff', workspace_scope=profile.department.code if profile else 'Department not assigned')
    else:
        profile = getattr(user, 'requester_profile', None)
        result.update(workspace_role='Requester', workspace_scope=profile.roll_number if profile else 'Lab workspace')
    return result
