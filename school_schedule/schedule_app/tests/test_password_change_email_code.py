from unittest.mock import patch

from django.contrib.auth.hashers import check_password
from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from schedule_app.models import PasswordChangeCode


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class PasswordChangeEmailCodeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='password-change-user',
            email='registered@example.test',
            password='CurrentPass123!',
        )
        self.client.force_login(self.user)

    def request_code(self, **overrides):
        payload = {
            'current_password': 'CurrentPass123!',
            'new_password1': 'NewSecurePass456!',
            'new_password2': 'NewSecurePass456!',
        }
        payload.update(overrides)
        return self.client.post(
            reverse('schedule_app:request_password_change_code'),
            data=payload,
            content_type='application/json',
        )

    def test_request_sends_code_to_registered_email_and_stores_hashes(self):
        response = self.request_code()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'ok': True, 'email': self.user.email})
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        challenge = PasswordChangeCode.objects.get(user=self.user, is_used=False)
        self.assertNotIn(mail.outbox[0].body.split(': ')[1].split('.')[0], challenge.code_hash)
        self.assertTrue(check_password('NewSecurePass456!', challenge.new_password_hash))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('CurrentPass123!'))

    def test_request_requires_current_password_and_matching_new_password(self):
        bad_current = self.request_code(current_password='wrong')
        self.assertEqual(bad_current.status_code, 400)
        mismatch = self.request_code(new_password2='DifferentPass456!')
        self.assertEqual(mismatch.status_code, 400)
        self.assertEqual(PasswordChangeCode.objects.filter(user=self.user).count(), 0)
        self.assertEqual(mail.outbox, [])

    def test_wrong_code_does_not_change_password_and_correct_code_does(self):
        self.request_code()
        challenge = PasswordChangeCode.objects.get(user=self.user, is_used=False)
        sent_code = mail.outbox[-1].body.split(': ')[1].split('.')[0]

        wrong = self.client.post(
            reverse('schedule_app:confirm_password_change_code'),
            data={'code': '000000' if sent_code != '000000' else '000001'},
            content_type='application/json',
        )
        self.assertEqual(wrong.status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('CurrentPass123!'))
        challenge.refresh_from_db()
        self.assertEqual(challenge.attempts, 1)

        correct = self.client.post(
            reverse('schedule_app:confirm_password_change_code'),
            data={'code': sent_code},
            content_type='application/json',
        )
        self.assertEqual(correct.status_code, 200, correct.content.decode())
        self.user.refresh_from_db()
        challenge.refresh_from_db()
        self.assertTrue(self.user.check_password('NewSecurePass456!'))
        self.assertTrue(challenge.is_used)

    @patch('schedule_app.legacy_views.send_mail', side_effect=OSError('mail unavailable'))
    def test_mail_failure_invalidates_challenge_and_returns_error(self, send_mail):
        response = self.request_code()
        self.assertEqual(response.status_code, 503)
        self.assertFalse(PasswordChangeCode.objects.filter(user=self.user, is_used=False).exists())
