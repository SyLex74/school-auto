"""Page and health-check views."""

from ..legacy_views import (
    auto_schedule_view,
    choice_view,
    custom_403,
    custom_404,
    custom_500,
    healthz,
    index,
    profile_edit_view,
    request_password_change_code,
    confirm_password_change_code,
    profile_view,
    bot_management_view,
    schedule_view,
    upload_schedule_view,
)

__all__ = [
    'auto_schedule_view', 'choice_view', 'custom_403', 'custom_404',
    'custom_500', 'healthz', 'index', 'profile_edit_view',
    'request_password_change_code', 'confirm_password_change_code', 'profile_view',
    'bot_management_view',

    'schedule_view', 'upload_schedule_view',
]
