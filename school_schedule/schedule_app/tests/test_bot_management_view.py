from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from schedule_app.models import BotControl, MaxBotControl, TelegramBotControl


class BotManagementPageTests(TestCase):
    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(reverse('schedule_app:bot_management'))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('schedule_app:auth'), response['Location'])

    def test_non_staff_user_is_forbidden(self):
        user = User.objects.create_user(username='ordinary-user', password='StrongPass123!')
        self.client.force_login(user)
        response = self.client.get(reverse('schedule_app:bot_management'))
        self.assertEqual(response.status_code, 403)

    def test_staff_can_view_and_toggle_all_bot_switches_independently(self):
        staff = User.objects.create_user(
            username='bot-admin', password='StrongPass123!', is_staff=True,
        )
        self.client.force_login(staff)
        page = self.client.get(reverse('schedule_app:bot_management'))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Управление ботами')
        self.assertContains(page, 'VK')
        self.assertContains(page, 'Telegram')
        self.assertContains(page, 'MAX')

        response = self.client.post(reverse('schedule_app:bot_management'), {
            'vk_enabled': 'off',
            'telegram_enabled': 'on',
            'max_enabled': 'off',
        })

        self.assertRedirects(response, reverse('schedule_app:bot_management'))
        self.assertFalse(BotControl.objects.get(pk=1).enabled)
        self.assertTrue(TelegramBotControl.objects.get(pk=1).enabled)
        self.assertFalse(MaxBotControl.objects.get(pk=1).enabled)

    def test_non_staff_cannot_post_switch_changes(self):
        user = User.objects.create_user(username='not-admin', password='StrongPass123!')
        self.client.force_login(user)
        response = self.client.post(reverse('schedule_app:bot_management'), {
            'vk_enabled': 'off', 'telegram_enabled': 'off', 'max_enabled': 'off',
        })
        self.assertEqual(response.status_code, 403)
        self.assertFalse(BotControl.objects.filter(pk=1, enabled=False).exists())


if __name__ == '__main__':
    import unittest
    unittest.main()
