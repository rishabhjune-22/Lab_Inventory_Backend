from django.contrib import admin
from inventory.admin_mixins import ReadOnlyAdminMixin, SoftDeleteAdminMixin

from .models import (
    AcademicBranch,
    Course,
    RequesterProfile,
    Specialization,
    StaffAccountAction,
    StaffProfile,
    PasswordSecurity,
    UserSession,
)


@admin.register(StaffProfile)
class StaffProfileAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = (
        'full_name',
        'email',
        'department',
        'designation',
        'status',
        'is_department_admin',
        'has_reports_access',
        'is_deleted',
        'requested_at',
    )
    list_filter = ('status', 'is_department_admin', 'is_deleted', 'department')
    search_fields = ('full_name', 'email', 'designation', 'user__username')
    list_select_related = ('user', 'department', 'reviewed_by', 'deleted_by')
    readonly_fields = ('requested_at', 'reviewed_at', 'deleted_at', 'deleted_by')
    autocomplete_fields = ('user', 'department', 'reviewed_by')
    actions = ('grant_reports_access', 'revoke_reports_access')

    @admin.display(boolean=True, description='Reports/Analytics')
    def has_reports_access(self, obj):
        return obj.user.is_superuser or obj.user.groups.filter(name='Reports/Analytics').exists()

    @admin.action(description='Grant Reports/Analytics group access')
    def grant_reports_access(self, request, queryset):
        from .services import ensure_reports_group
        group = ensure_reports_group()
        count = 0
        for profile in queryset.select_related('user'):
            profile.user.groups.add(group)
            count += 1
        self.message_user(request, f'Granted Reports/Analytics access to {count} staff account(s).')

    @admin.action(description='Revoke Reports/Analytics group access')
    def revoke_reports_access(self, request, queryset):
        from .services import ensure_reports_group
        group = ensure_reports_group()
        count = 0
        for profile in queryset.select_related('user'):
            profile.user.groups.remove(group)
            count += 1
        self.message_user(request, f'Revoked Reports/Analytics access from {count} staff account(s).')


@admin.register(StaffAccountAction)
class StaffAccountActionAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ('created_at', 'profile', 'action', 'actor', 'token')
    list_filter = ('action', 'created_at')
    search_fields = ('profile__full_name', 'profile__email', 'actor__username', 'notes')
    list_select_related = ('profile', 'actor')
    readonly_fields = ('profile', 'actor', 'action', 'token', 'notes', 'created_at')


@admin.register(RequesterProfile)
class RequesterProfileAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = (
        'full_name',
        'roll_number',
        'contact_number',
        'email',
        'course_option',
        'branch_option',
        'specialization',
        'is_deleted',
        'created_at',
    )
    list_filter = ('is_deleted', 'course_option', 'branch_option', 'specialization')
    search_fields = ('full_name', 'roll_number', 'contact_number', 'email', 'branch', 'course', 'user__username')
    list_select_related = (
        'user',
        'recipient',
        'course_option',
        'branch_option',
        'specialization',
        'deleted_by',
    )
    readonly_fields = ('created_at', 'deleted_at', 'deleted_by')
    autocomplete_fields = ('user', 'recipient', 'course_option', 'branch_option', 'specialization')


@admin.register(AcademicBranch)
class AcademicBranchAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('name', 'department', 'active', 'is_deleted', 'deleted_at')
    list_filter = ('active', 'is_deleted', 'department')
    search_fields = ('name', 'department__name', 'department__code')
    list_select_related = ('department', 'deleted_by')
    readonly_fields = ('deleted_at', 'deleted_by')
    autocomplete_fields = ('department',)


@admin.register(Course)
class CourseAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('name', 'active', 'is_deleted', 'deleted_at')
    list_filter = ('active', 'is_deleted')
    search_fields = ('name', 'branches__name')
    filter_horizontal = ('branches',)
    list_select_related = ('deleted_by',)
    readonly_fields = ('deleted_at', 'deleted_by')


@admin.register(Specialization)
class SpecializationAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('name', 'course', 'academic_branch', 'active', 'is_deleted', 'deleted_at')
    list_filter = ('active', 'is_deleted', 'course', 'academic_branch')
    search_fields = ('name', 'course__name', 'academic_branch__name')
    list_select_related = ('course', 'academic_branch', 'deleted_by')
    readonly_fields = ('deleted_at', 'deleted_by')
    autocomplete_fields = ('course', 'academic_branch')


@admin.register(UserSession)
class UserSessionAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('user', 'active_role', 'ip_address', 'device_label', 'logged_in_at', 'last_seen_at', 'ended_at', 'ended_reason', 'is_deleted')
    list_filter = ('active_role', 'ended_reason', 'is_deleted')
    search_fields = ('user__username', 'user__email', 'user__first_name', 'ip_address', 'device_label')
    list_select_related = ('user', 'deleted_by')
    readonly_fields = ('user', 'session_key', 'active_role', 'ip_address', 'user_agent', 'device_label', 'logged_in_at', 'last_seen_at', 'ended_at', 'ended_reason', 'deleted_at', 'deleted_by')
    actions = ['force_logout_selected']

    @admin.action(description='Force logout selected active sessions')
    def force_logout_selected(self, request, queryset):
        from django.contrib.sessions.models import Session
        from .services import force_logout_session
        import uuid
        count = 0
        current_key = request.session.session_key or ''
        for us in queryset.filter(ended_at__isnull=True, is_deleted=False):
            if us.session_key == current_key:
                continue
            try:
                force_logout_session(request.user, uuid.uuid4(), us.pk, current_session_key=current_key)
                count += 1
            except Exception:
                Session.objects.filter(session_key=us.session_key).delete()
        self.message_user(request, f'Force-logged out {count} active session(s).')


@admin.register(PasswordSecurity)
class PasswordSecurityAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('user', 'must_change_password', 'temp_password_set_at', 'temp_password_set_by', 'password_changed_at', 'is_deleted')
    list_filter = ('must_change_password', 'is_deleted')
    search_fields = ('user__username', 'user__email', 'user__first_name')
    list_select_related = ('user', 'temp_password_set_by', 'deleted_by')
    readonly_fields = ('temp_password_set_at', 'temp_password_set_by', 'password_changed_at', 'deleted_at', 'deleted_by')
