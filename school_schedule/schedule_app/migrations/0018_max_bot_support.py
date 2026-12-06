# Add independent MAX profiles, bot switch, and notification delivery state.
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('schedule_app', '0017_merge_bot_control_branches'),
    ]

    operations = [
        migrations.CreateModel(
            name='MaxBotControl',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('enabled', models.BooleanField(default=True, verbose_name='MAX-бот включён')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='Обновлено')),
            ],
            options={
                'verbose_name': 'Управление MAX-ботом',
                'verbose_name_plural': 'Управление MAX-ботом',
            },
        ),
        migrations.CreateModel(
            name='MaxUser',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('max_user_id', models.BigIntegerField(unique=True, verbose_name='MAX user ID')),
                ('username', models.CharField(blank=True, max_length=150, verbose_name='MAX username')),
                ('first_name', models.CharField(blank=True, max_length=150, verbose_name='Имя')),
                ('last_name', models.CharField(blank=True, max_length=150, verbose_name='Фамилия')),
                ('class_name', models.CharField(blank=True, max_length=10, verbose_name='Класс')),
                ('notifications_enabled', models.BooleanField(default=True, verbose_name='Уведомления включены')),
                ('show_bell_times', models.BooleanField(default=True, verbose_name='Показывать время уроков')),
                ('strike_past_lessons', models.BooleanField(default=True, verbose_name='Зачёркивать прошедшие уроки')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('city', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='cities_light.city', verbose_name='Город')),
                ('region', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='cities_light.region', verbose_name='Регион')),
                ('school', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='schedule_app.school', verbose_name='Школа')),
            ],
            options={
                'verbose_name': 'Ученик (MAX)',
                'verbose_name_plural': 'Ученики (MAX)',
            },
        ),
        migrations.AddField(
            model_name='schedulechange',
            name='notified_max',
            field=models.BooleanField(default=False, verbose_name='Уведомление MAX отправлено'),
        ),
    ]
