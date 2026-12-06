# Merge the already-applied Telegram schema branch and the additive continuation.
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('schedule_app', '0016_telegrambotcontrol_schedulechange_notified_telegram_and_more'),
        ('schedule_app', '0016_telegram_bot_support'),
    ]

    operations = []
