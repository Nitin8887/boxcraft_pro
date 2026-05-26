from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('calculator', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='quotation',
            name='quantity',
            field=models.IntegerField(default=1),
        ),
    ]
