from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('calculator', '0002_quotation_quantity'),
    ]

    operations = [
        migrations.CreateModel(
            name='PaperRate',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('bf', models.FloatField(help_text='Burst Factor value')),
                ('gsm', models.FloatField(help_text='GSM value')),
                ('rate_per_kg', models.FloatField(help_text='Rate per kg in ₹')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'ordering': ['bf', 'gsm'],
                'unique_together': {('bf', 'gsm')},
            },
        ),
        migrations.CreateModel(
            name='CostSettings',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('waste_percent', models.FloatField(default=3.0)),
                ('conversion_cost_per_kg', models.FloatField(default=9.0)),
                ('overhead_charges', models.FloatField(default=0.0)),
                ('profit_percent', models.FloatField(default=15.0)),
                ('tax_percent', models.FloatField(default=12.0)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'verbose_name': 'Cost Settings',
                'verbose_name_plural': 'Cost Settings',
            },
        ),
    ]
