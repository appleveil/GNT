from django.db import migrations, models


def flag_existing_cashiers(apps, schema_editor):
    StaffUser = apps.get_model('accounts', 'StaffUser')
    StaffUser.objects.filter(role='CASHIER').update(must_set_pin=True)


class Migration(migrations.Migration):

    dependencies = [('accounts', '0011_unique_active_player_name')]

    operations = [
        migrations.AddField(model_name='staffuser', name='must_set_pin', field=models.BooleanField(default=False)),
        migrations.AddField(model_name='staffuser', name='failed_logins', field=models.PositiveSmallIntegerField(default=0)),
        migrations.AddField(model_name='staffuser', name='locked_until', field=models.DateTimeField(blank=True, null=True)),
        migrations.RunPython(flag_existing_cashiers, migrations.RunPython.noop),
    ]
