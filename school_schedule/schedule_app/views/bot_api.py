"""Private HTTP API consumed by the VK and Telegram timetable bots."""

from ..legacy_views import (
    api_bot_status,
    api_cities,
    api_mark_notified,
    api_pending_changes,
    api_regions,
    api_schools,
    api_schedules_by_school,
    api_subscribers,
    api_telegram_bot_status,
    api_telegram_mark_notified,
    api_telegram_pending_changes,
    api_telegram_subscribers,
    api_telegram_schedules_by_school,
    api_telegram_user,
    api_max_bot_status,
    api_max_mark_notified,
    api_max_pending_changes,
    api_max_subscribers,
    api_max_schedules_by_school,
    api_max_user,
    api_vk_user_detail,
)

__all__ = [
    'api_bot_status', 'api_cities', 'api_mark_notified', 'api_pending_changes',
    'api_regions', 'api_schools', 'api_schedules_by_school', 'api_subscribers',
    'api_telegram_bot_status', 'api_telegram_mark_notified',
    'api_telegram_pending_changes', 'api_telegram_subscribers',
    'api_telegram_schedules_by_school',
    'api_telegram_user', 'api_max_bot_status', 'api_max_mark_notified',
    'api_max_pending_changes', 'api_max_subscribers', 'api_max_schedules_by_school',
    'api_max_user', 'api_vk_user_detail',
]
