from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from schedule_app.models import PasswordChangeCode


class ProfileEditMissingProfileTests(TestCase):
    def test_edit_page_creates_profile_for_legacy_user(self):
        user = User.objects.create_user(
            username='legacy-no-profile',
            first_name='Ivan',
            last_name='Ivanov',
            password='StrongPass123!',
        )
        self.client.force_login(user)

        response = self.client.get(reverse('schedule_app:profile_edit'))

        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.profile.full_name, 'Ivan Ivanov')
        self.assertEqual(user.profile.user_id, user.pk)


class PasswordChangeEmailCodeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='password-code-test', email='registered@example.test',
            password='CurrentPass123!',
        )
        self.client.force_login(self.user)

    def test_request_and_confirmation_require_and_use_mailed_code(self):
        with self.settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'):
            from django.core import mail
            response = self.client.post(
                reverse('schedule_app:request_password_change_code'),
                data={
                    'current_password': 'CurrentPass123!',
                    'new_password1': 'NewSecurePass456!',
                    'new_password2': 'NewSecurePass456!',
                }, content_type='application/json',
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(mail.outbox[-1].to, ['registered@example.test'])
            challenge = PasswordChangeCode.objects.get(user=self.user, is_used=False)
            code = mail.outbox[-1].body.split(': ')[1].split('.')[0]
            self.assertEqual(challenge.code_hash.startswith('pbkdf2_'), True)

            invalid = self.client.post(
                reverse('schedule_app:confirm_password_change_code'),
                data={'code': '000000' if code != '000000' else '000001'},
                content_type='application/json',
            )
            self.assertEqual(invalid.status_code, 400)
            self.user.refresh_from_db()
            self.assertTrue(self.user.check_password('CurrentPass123!'))

            confirmed = self.client.post(
                reverse('schedule_app:confirm_password_change_code'),
                data={'code': code}, content_type='application/json',
            )
            self.assertEqual(confirmed.status_code, 200)
            self.user.refresh_from_db()
            self.assertTrue(self.user.check_password('NewSecurePass456!'))
