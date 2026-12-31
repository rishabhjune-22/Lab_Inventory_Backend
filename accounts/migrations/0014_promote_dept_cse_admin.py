from django.db import migrations


def promote_dept_cse(apps, schema_editor):
    StaffProfile = apps.get_model('accounts', 'StaffProfile')
    StaffProfile.objects.filter(
        email__iexact='dept_cse@iitbhilai.ac.in',
        status='approved',
        is_deleted=False,
    ).update(is_department_admin=True)


def reverse_promote(apps, schema_editor):
    StaffProfile = apps.get_model('accounts', 'StaffProfile')
    StaffProfile.objects.filter(email__iexact='dept_cse@iitbhilai.ac.in').update(is_department_admin=False)


class Migration(migrations.Migration):
    dependencies = [('accounts', '0013_staffprofile_is_department_admin')]
    operations = [migrations.RunPython(promote_dept_cse, reverse_promote)]
