from django.db import migrations

REPORTS_GROUP_NAME = 'Reports/Analytics'


def create_reports_group(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Group.objects.get_or_create(name=REPORTS_GROUP_NAME)


def remove_reports_group(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0008_requesterprofile_contact_number_and_more'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.RunPython(create_reports_group, remove_reports_group),
    ]
