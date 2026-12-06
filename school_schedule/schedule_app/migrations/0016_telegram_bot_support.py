# The equivalent Telegram schema migration was already applied in this database.
# Keep this compatibility node empty so the un-applied branch can merge safely.
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('schedule_app', '0016_telegrambotcontrol_schedulechange_notified_telegram_and_more'),
    ]
    operations = []
