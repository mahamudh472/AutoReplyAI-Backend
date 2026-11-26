from django.db import migrations


def increase_starter_team_seats(apps, schema_editor):
    OrganizationSubscription = apps.get_model("organizations", "OrganizationSubscription")
    OrganizationSubscription.objects.filter(
        plan_name="Starter Plan",
        max_team_members=1,
    ).update(max_team_members=5)


class Migration(migrations.Migration):
    dependencies = [
        ("organizations", "0004_alter_organizationmember_role_and_more"),
    ]

    operations = [
        migrations.RunPython(increase_starter_team_seats, migrations.RunPython.noop),
    ]
