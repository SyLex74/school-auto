"""Unit tests for the MAX bot protocol and timetable presentation."""

import unittest
from unittest.mock import Mock, patch

from max_api_client import MaxApiError, MaxBotApi, MaxSiteApi
import max_bot


class MaxApiClientTests(unittest.TestCase):
    @patch('max_api_client.requests.Session.request')
    def test_poll_uses_current_max_api_host_and_authorization_header(self, request):
        request.return_value.status_code = 200
        request.return_value.content = b'{"updates": [], "marker": 8}'
        request.return_value.json.return_value = {'updates': [], 'marker': 8}
        api = MaxBotApi('test-token')

        result = api.get_updates(marker=7)

        self.assertEqual(result['marker'], 8)
        call = request.call_args
        self.assertEqual(call.args[:2], ('GET', 'https://platform-api2.max.ru/updates'))
        self.assertEqual(call.kwargs['params']['marker'], 7)
        self.assertEqual(api.session.headers['Authorization'], 'test-token')

    @patch('max_api_client.requests.Session.request')
    def test_request_detects_api_errors_even_on_200(self, request):
        request.return_value.status_code = 200
        request.return_value.content = b'{"success": false, "code": "chat.denied"}'
        request.return_value.json.return_value = {'success': False, 'code': 'chat.denied'}
        api = MaxBotApi('test-token')

        with self.assertRaises(MaxApiError):
            api.send_message(15, 'Hello')


class MaxBotTests(unittest.TestCase):
    def test_schedule_message_formats_class_lessons(self):
        text = max_bot.schedule_text(
            {'school_name': 'Школа №1', 'class_name': '5А'},
            [{'day': 'monday', 'schedule_data': [{'name': '5А', 'lessons': [
                {'subject': 'Математика', 'classrooms': [{'classroom': '101'}]},
            ]}]}],
            'monday',
        )
        self.assertIn('Математика', text)
        self.assertIn('101', text)
        self.assertIn('5А', text)

    @patch.object(max_bot, 'SITE_API')
    @patch.object(max_bot, 'MAX_API')
    def test_callback_uses_answer_endpoint(self, max_api, site_api):
        site_api.enabled.return_value = True
        site_api.user.return_value = {'is_complete': False}
        update = {
            'callback': {'callback_id': 'cb-1', 'payload': 'menu:schedule', 'user': {'user_id': 10}},
            'message': {'sender': {'user_id': 10}},
        }

        max_bot.handle_callback(update)

        max_api.answer_callback.assert_called_once()
        self.assertEqual(max_api.answer_callback.call_args.args[0], 'cb-1')


if __name__ == '__main__':
    unittest.main()
