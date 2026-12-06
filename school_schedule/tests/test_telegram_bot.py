"""Unit tests for the Telegram bot's user-facing helpers and callbacks."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import telegram_bot as bot


class ScheduleTextTests(unittest.TestCase):
    def test_schedule_text_formats_lessons_rooms_and_bell_times(self):
        profile = {
            'school_name': 'Саткинская школа',
            'class_name': '5А',
            'show_bell_times': True,
            'strike_past_lessons': False,
        }
        data = [{
            'day': 'monday',
            'schedule_data': [{
                'name': '5А',
                'lessons': [
                    {'subject': 'Математика', 'classrooms': [{'classroom': '101'}]},
                    {'subject': '--|--', 'classrooms': []},
                    {'subject': 'Русский язык', 'classrooms': []},
                ],
            }],
        }]

        rendered = bot.schedule_text(profile, data, 'monday')

        self.assertIn('Саткинская школа', rendered)
        self.assertIn('5А', rendered)
        self.assertIn('Математика', rendered)
        self.assertIn('08:00–08:45', rendered)
        self.assertIn('каб. 101', rendered)
        self.assertIn('Русский язык', rendered)
        self.assertNotIn('--|--', rendered)


class TelegramCallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_menu_callback_edits_existing_message(self):
        query = SimpleNamespace(data='menu:main', answer=AsyncMock(), edit_message_text=AsyncMock())
        update = SimpleNamespace(callback_query=query, effective_user=SimpleNamespace(id=10), effective_message=None)
        context = SimpleNamespace(user_data={})

        with patch.object(bot, '_enabled_or_message', AsyncMock(return_value=True)):
            await bot.on_callback(update, context)

        query.answer.assert_awaited_once()
        query.edit_message_text.assert_awaited_once()
        self.assertIn('Школьное расписание', query.edit_message_text.await_args.args[0])
        self.assertIsNotNone(query.edit_message_text.await_args.kwargs['reply_markup'])

    async def test_setup_cancel_clears_temporary_conversation_state(self):
        query = SimpleNamespace(data='setup:cancel', answer=AsyncMock(), edit_message_text=AsyncMock())
        update = SimpleNamespace(callback_query=query, effective_user=SimpleNamespace(id=10), effective_message=None)
        context = SimpleNamespace(user_data={'setup_step': 'choose_school', 'options': [{'id': 1}]})

        with patch.object(bot, '_enabled_or_message', AsyncMock(return_value=True)):
            await bot.on_callback(update, context)

        self.assertEqual(context.user_data, {})
        query.edit_message_text.assert_awaited_once()

    async def test_admin_disabled_bot_does_not_process_callback(self):
        query = SimpleNamespace(data='menu:main', answer=AsyncMock(), edit_message_text=AsyncMock())
        message = SimpleNamespace(reply_text=AsyncMock())
        update = SimpleNamespace(callback_query=query, effective_user=SimpleNamespace(id=10), effective_message=message)
        context = SimpleNamespace(user_data={})

        with patch.object(bot, '_enabled_or_message', AsyncMock(return_value=False)):
            await bot.on_callback(update, context)

        query.edit_message_text.assert_not_awaited()


if __name__ == '__main__':
    unittest.main()
