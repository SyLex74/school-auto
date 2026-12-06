from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from schedule_app.models import BotControl, MaxBotControl, MaxUser, TelegramBotControl


@override_settings(
    CRM_ENCRYPTION_KEY='MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=',
    CRM_LOOKUP_KEY='test-lookup-key-not-used-for-real-data',
    BOT_API_KEY='test-bot-api-key',
)
class BotControlIsolationTests(TestCase):
    def test_vk_and_telegram_switches_are_independent(self):
        BotControl.objects.create(enabled=False)
        TelegramBotControl.objects.create(enabled=True)
        with patch('schedule_app.legacy_views.BotControl.is_enabled', return_value=False):
            with patch('schedule_app.legacy_views.TelegramBotControl.is_enabled', return_value=True):
                vk_response = self.client.get(reverse('schedule_app:api_bot_status'), HTTP_X_API_KEY='test-bot-api-key')
                telegram_response = self.client.get(reverse('schedule_app:api_telegram_bot_status'), HTTP_X_API_KEY='test-bot-api-key')

        self.assertEqual(vk_response.json(), {'enabled': False})
        self.assertEqual(telegram_response.json(), {'enabled': True})

    def test_max_switch_is_independent_and_max_profile_is_separate(self):
        BotControl.objects.create(enabled=False)
        TelegramBotControl.objects.create(enabled=False)
        MaxBotControl.objects.create(enabled=True)
        with patch('schedule_app.legacy_views.BotControl.is_enabled', return_value=False):
            with patch('schedule_app.legacy_views.TelegramBotControl.is_enabled', return_value=False):
                with patch('schedule_app.legacy_views.MaxBotControl.is_enabled', return_value=True):
                    vk = self.client.get(reverse('schedule_app:api_bot_status'), HTTP_X_API_KEY='test-bot-api-key')
                    telegram = self.client.get(reverse('schedule_app:api_telegram_bot_status'), HTTP_X_API_KEY='test-bot-api-key')
                    max_status = self.client.get(reverse('schedule_app:api_max_bot_status'), HTTP_X_API_KEY='test-bot-api-key')
        self.assertEqual(vk.json(), {'enabled': False})
        self.assertEqual(telegram.json(), {'enabled': False})
        self.assertEqual(max_status.json(), {'enabled': True})

        response = self.client.put(
            reverse('schedule_app:api_max_user', args=[12345]),
            data='{"first_name":"MAX learner","class_name":"5А"}',
            content_type='application/json', HTTP_X_API_KEY='test-bot-api-key',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(MaxUser.objects.get(max_user_id=12345).first_name, 'MAX learner')

    def test_max_status_endpoint_requires_api_key(self):
        response = self.client.get(reverse('schedule_app:api_max_bot_status'))
        self.assertEqual(response.status_code, 401)
