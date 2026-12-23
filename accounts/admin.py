from django.contrib import admin
from inventory.admin_mixins import ReadOnlyAdminMixin, SoftDeleteAdminMixin

from .models import (
    AcademicBranch,
    Course,
    RequesterProfile,
    Specialization,
    StaffAccountAction,
    StaffProfile,
)


@admin.register(StaffProfile)
class StaffProfileAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = (
        'full_name',
        'email',
        'department',
        'designation',
        'status',
        'has_reports_access',
        'is_deleted',
        'requested_at',
    )
    list_filter = ('status', 'is_deleted', 'department')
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
