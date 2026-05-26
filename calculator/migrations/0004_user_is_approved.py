from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('calculator', '0003_paperrate_costsettings'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='is_approved',
            field=models.BooleanField(default=True),
        ),
    ]
