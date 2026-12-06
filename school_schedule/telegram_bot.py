"""Separate Telegram timetable bot; VK bot remains in bot.py."""

import asyncio
import html
import logging
import os
import re
from datetime import datetime

from dotenv import load_dotenv
from telegram import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonCommands,
    Update,
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from telegram_api_client import TelegramApiError, TelegramSiteApi

load_dotenv()
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
log = logging.getLogger('telegram-timetable-bot')

TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN', '')
SITE_URL = os.environ.get('SITE_URL', 'http://web:8000')
BOT_API_KEY = os.environ['BOT_API_KEY']
COMMUNITY_URL = os.environ.get('TELEGRAM_COMMUNITY_URL', '')
API = TelegramSiteApi(SITE_URL, BOT_API_KEY)
PAGE_SIZE = 8
STATUS_POLL_SECONDS = 5
NOTIFY_POLL_SECONDS = 90
DAYS = {
    'monday': 'Понедельник',
    'tuesday': 'Вторник',
    'wednesday': 'Среда',
    'thursday': 'Четверг',
    'friday': 'Пятница',
    'saturday': 'Суббота',
}
DAY_ORDER = tuple(DAYS)
LESSON_TIMES = (
    ('08:00', '08:45'), ('08:55', '09:40'), ('09:50', '10:35'),
    ('10:45', '11:30'), ('11:50', '12:35'), ('12:45', '13:30'),
    ('13:40', '14:25'), ('14:35', '15:20'),
)


def escape(value):
    return html.escape(str(value or ''), quote=False)


def main_keyboard():
    rows = [
        [InlineKeyboardButton('📅 Расписание', callback_data='menu:schedule')],
        [InlineKeyboardButton('👤 Профиль', callback_data='menu:profile'),
         InlineKeyboardButton('⚙️ Настройки', callback_data='menu:settings')],
    ]
    if COMMUNITY_URL:
        rows.append([InlineKeyboardButton('➕ Пригласить друга', url=COMMUNITY_URL)])
    return InlineKeyboardMarkup(rows)


def back_keyboard(target='menu:main', label='🏠 Главное меню'):
    return InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data=target)]])


def cancel_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton('✖️ Отменить настройку', callback_data='setup:cancel')]])


def day_keyboard():
    rows, row = [], []
    for day in DAY_ORDER:
        row.append(InlineKeyboardButton(DAYS[day], callback_data=f'day:{day}'))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton('🏠 Главное меню', callback_data='menu:main')])
    return InlineKeyboardMarkup(rows)


def profile_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton('✏️ Изменить профиль', callback_data='profile:edit')],
        [InlineKeyboardButton('🗑 Очистить профиль', callback_data='profile:reset:ask')],
        [InlineKeyboardButton('🏠 Главное меню', callback_data='menu:main')],
    ])


def settings_keyboard(profile):
    bell = bool(profile.get('show_bell_times', True))
    strike = bool(profile.get('strike_past_lessons', True))
    notify = bool(profile.get('notifications_enabled', True))
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f'{"🔔" if bell else "🔕"} Время уроков: {"вкл" if bell else "выкл"}', callback_data='toggle:bell')],
        [InlineKeyboardButton(f'{"✅" if strike else "⬜"} Прошедшие уроки: {"зачёркивать" if strike else "не отмечать"}', callback_data='toggle:strike')],
        [InlineKeyboardButton(f'{"📣" if notify else "🔕"} Уведомления: {"вкл" if notify else "выкл"}', callback_data='toggle:notify')],
        [InlineKeyboardButton('🏠 Главное меню', callback_data='menu:main')],
    ])


def profile_text(profile):
    return (
        '<b>👤 Ваш профиль</b>\n'
        '━━━━━━━━━━━━━━━━━━\n'
        f'<b>Регион:</b> {escape(profile.get("region_name") or "не выбран")}\n'
        f'<b>Город:</b> {escape(profile.get("city_name") or "не выбран")}\n'
        f'<b>Школа:</b> {escape(profile.get("school_name") or "не выбрана")}\n'
        f'<b>Класс:</b> {escape(profile.get("class_name") or "не указан")}'
    )


def schedule_text(profile, schedules, day):
    day_name = DAYS.get(day, day)
    matches = []
    for record in schedules:
        if record.get('day') != day:
            continue
        for class_data in record.get('schedule_data') or []:
            if (class_data.get('name') or '').strip().casefold() == (profile.get('class_name') or '').strip().casefold():
                matches.append(class_data.get('lessons') or [])
    lessons = max(matches, key=len, default=[])
    header = (
        f'<b>📚 Расписание · {escape(day_name)}</b>\n'
        '━━━━━━━━━━━━━━━━━━\n'
        f'🏫 {escape(profile.get("school_name"))} · 🎓 {escape(profile.get("class_name"))}\n\n'
    )
    if not lessons:
        return header + 'На этот день расписание пока не добавлено.'

    today = datetime.now().strftime('%A').lower()
    lines = []
    for number, lesson in enumerate(lessons, start=1):
        subject = (lesson.get('subject') or '').strip()
        if not subject or subject == '--|--':
            continue
        time_label = ''
        if profile.get('show_bell_times', True) and number <= len(LESSON_TIMES):
            start, end = LESSON_TIMES[number - 1]
            time_label = f' <i>{start}–{end}</i>'
        rooms = []
        for room in lesson.get('classrooms') or []:
            room_name = room.get('classroom') if isinstance(room, dict) else room
            if room_name and str(room_name).strip():
                rooms.append(str(room_name).strip())
        room_label = f' · каб. {escape(", ".join(rooms))}' if rooms else ''
        line = f'<b>{number:02}</b>  {escape(subject)}{time_label}{room_label}'
        if profile.get('strike_past_lessons', True) and day == today and number <= len(LESSON_TIMES):
            if datetime.now().strftime('%H:%M') > LESSON_TIMES[number - 1][1]:
                line = f'<s>{line}</s>'
        lines.append(line)
    return header + ('\n'.join(lines) if lines else 'На этот день уроков нет.')


async def ensure_bot_enabled(update):
    try:
        if API.bot_enabled():
            return True
    except TelegramApiError as exc:
        log.warning('Telegram bot state check failed; pausing handlers: %s', exc)
    if update.effective_message:
        await update.effective_message.reply_text('🛠 Бот временно приостановлен. Попробуйте позже.')
    return False


async def _enabled_or_message(update):
    return await ensure_bot_enabled(update)


async def _edit_or_reply(update, text, keyboard=None, parse_mode=ParseMode.HTML, edit=True):
    query = update.callback_query
    if query and edit:
        await query.edit_message_text(text, parse_mode=parse_mode, reply_markup=keyboard)
    else:
        await update.effective_message.reply_text(text, parse_mode=parse_mode, reply_markup=keyboard)


async def send_options(target, context, title, items, kind, page=0, edit=False):
    pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, pages - 1))
    context.user_data['options'] = items
    context.user_data['options_kind'] = kind
    context.user_data['options_page'] = page

    subset = items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    rows = [[InlineKeyboardButton(
        f'{index}. {item.get("display_name", item.get("name", "—"))[:48]}',
        callback_data=f'pick:{kind}:{item["id"]}',
    )] for index, item in enumerate(subset, start=page * PAGE_SIZE + 1)]
    navigation = []
    if page:
        navigation.append(InlineKeyboardButton('⬅️ Назад', callback_data=f'page:{kind}:{page - 1}'))
    if pages > 1:
        navigation.append(InlineKeyboardButton(f'{page + 1}/{pages}', callback_data='noop'))
    if page + 1 < pages:
        navigation.append(InlineKeyboardButton('Далее ➡️', callback_data=f'page:{kind}:{page + 1}'))
    if navigation:
        rows.append(navigation)
    rows.append([InlineKeyboardButton('✖️ Отмена', callback_data='setup:cancel')])
    options_text = f'<b>{escape(title)}</b>\nНайдено вариантов: <b>{len(items)}</b>'
    options_markup = InlineKeyboardMarkup(rows)
    if edit and getattr(target, 'callback_query', None):
        await target.callback_query.edit_message_text(options_text, parse_mode=ParseMode.HTML, reply_markup=options_markup)
    else:
        await target.effective_message.reply_text(options_text, parse_mode=ParseMode.HTML, reply_markup=options_markup)



async def begin_setup(update, context, editing=False):
    context.user_data.clear()
    context.user_data['setup_step'] = 'region'
    context.user_data['editing'] = editing
    await _edit_or_reply(
        update,
        '<b>Настройка профиля · шаг 1 из 4</b>\n\nВведите регион, например <i>Челябинская область</i>.',
        cancel_keyboard(),
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _enabled_or_message(update):
        return
    user = update.effective_user
    try:
        profile = API.get_user(user.id)
        identity = {'username': user.username or '', 'first_name': user.first_name or '', 'last_name': user.last_name or ''}
        if profile is None:
            profile = API.upsert_user(user.id, {**identity, 'region_id': None, 'city_id': None, 'school_id': None, 'class_name': ''})
        elif any(profile.get(field, '') != value for field, value in identity.items()):
            profile = API.upsert_user(user.id, identity)
        if profile.get('is_complete'):
            text = (f'<b>\u0421 \u0432\u043e\u0437\u0432\u0440\u0430\u0449\u0435\u043d\u0438\u0435\u043c, {escape(user.first_name)}! \U0001f44b</b>\n\n'
                    f'\U0001f3eb {escape(profile.get("school_name"))} \u00b7 \U0001f393 {escape(profile.get("class_name"))}\n'
                    '\u0412\u0430\u0448\u0435 \u0440\u0430\u0441\u043f\u0438\u0441\u0430\u043d\u0438\u0435 \u0433\u043e\u0442\u043e\u0432\u043e \u043a \u043f\u0440\u043e\u0441\u043c\u043e\u0442\u0440\u0443.')
            await _edit_or_reply(update, text, main_keyboard(), edit=False)
        else:
            context.user_data.clear()
            context.user_data.update(setup_step='region', editing=False)
            await _edit_or_reply(update, '<b>\u0414\u043e\u0431\u0440\u043e \u043f\u043e\u0436\u0430\u043b\u043e\u0432\u0430\u0442\u044c \u0432 \u00ab\u0428\u043a\u043e\u043b\u044c\u043d\u043e\u0435 \u0440\u0430\u0441\u043f\u0438\u0441\u0430\u043d\u0438\u0435\u00bb! \U0001f44b</b>\n\n'
                                   '\u041d\u0430\u0441\u0442\u0440\u043e\u0438\u043c \u043f\u0440\u043e\u0444\u0438\u043b\u044c \u0437\u0430 4 \u043a\u043e\u0440\u043e\u0442\u043a\u0438\u0445 \u0448\u0430\u0433\u0430: \u0440\u0435\u0433\u0438\u043e\u043d \u2192 \u0433\u043e\u0440\u043e\u0434 \u2192 \u0448\u043a\u043e\u043b\u0430 \u2192 \u043a\u043b\u0430\u0441\u0441.\n'
                                   '\u0412\u0432\u0435\u0434\u0438\u0442\u0435 \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u0435 \u0440\u0435\u0433\u0438\u043e\u043d\u0430.', cancel_keyboard(), edit=False)
    except TelegramApiError as exc:
        log.warning('Telegram /start API request failed: %s', exc)
        await update.effective_message.reply_text('\u0421\u0435\u0440\u0432\u0438\u0441 \u0432\u0440\u0435\u043c\u0435\u043d\u043d\u043e \u043d\u0435\u0434\u043e\u0441\u0442\u0443\u043f\u0435\u043d. \u041f\u043e\u043f\u0440\u043e\u0431\u0443\u0439\u0442\u0435 \u0435\u0449\u0451 \u0440\u0430\u0437.')

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _enabled_or_message(update):
        return
    text = (
        '<b>Помощь</b>\n'
        '/start — главное меню или настройка профиля\n'
        '/schedule — выбрать день и открыть расписание\n'
        '/profile — показать профиль\n'
        '/settings — параметры расписания и уведомлений\n'
        '/help — эта справка'
    )
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=main_keyboard())


async def _show_options_for_text(update, context, kind, query):
    user_id = update.effective_user.id
    profile = API.get_user(user_id) or {}
    if kind == 'region':
        items = API.search_regions(query, limit=100)
        title = '\u0412\u044b\u0431\u0435\u0440\u0438\u0442\u0435 \u0440\u0435\u0433\u0438\u043e\u043d'
    elif kind == 'city':
        if not profile.get('region_id'):
            await begin_setup(update, context, editing=True)
            return
        items = API.search_cities(profile['region_id'], query, limit=100)
        title = '\u0412\u044b\u0431\u0435\u0440\u0438\u0442\u0435 \u0433\u043e\u0440\u043e\u0434'
    else:
        if not profile.get('city_id'):
            await begin_setup(update, context, editing=True)
            return
        items = API.search_schools(profile['city_id'], query, limit=100)
        title = '\u0412\u044b\u0431\u0435\u0440\u0438\u0442\u0435 \u0448\u043a\u043e\u043b\u0443'
    if not items:
        message = {'region': '\u0420\u0435\u0433\u0438\u043e\u043d \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d. \u041f\u043e\u043f\u0440\u043e\u0431\u0443\u0439\u0442\u0435 \u0434\u0440\u0443\u0433\u043e\u0435 \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u0435.',
                   'city': '\u0413\u043e\u0440\u043e\u0434 \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d \u0432 \u0432\u044b\u0431\u0440\u0430\u043d\u043d\u043e\u043c \u0440\u0435\u0433\u0438\u043e\u043d\u0435.',
                   'school': '\u0428\u043a\u043e\u043b\u0430 \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d\u0430. \u041f\u043e\u043f\u0440\u043e\u0431\u0443\u0439\u0442\u0435 \u043d\u043e\u043c\u0435\u0440 \u0438\u043b\u0438 \u0447\u0430\u0441\u0442\u044c \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u044f.'}[kind]
        await update.effective_message.reply_text(message, reply_markup=cancel_keyboard())
        return
    await send_options(update, context, title, items, kind)


async def schedule_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await _enabled_or_message(update):
        await _schedule_view(update, edit=False)


async def profile_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await _enabled_or_message(update):
        await _profile_view(update, edit=False)


async def settings_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await _enabled_or_message(update):
        await _settings_view(update, edit=False)


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _enabled_or_message(update):
        return
    step = context.user_data.get('setup_step')
    if not step:
        await update.effective_message.reply_text('Откройте меню командой /start.', reply_markup=main_keyboard())
        return
    text = (update.effective_message.text or '').strip()
    user = update.effective_user
    try:
        if step in ('region', 'edit_region'):
            await _show_options_for_text(update, context, 'region', text)
        elif step in ('city', 'edit_city'):
            await _show_options_for_text(update, context, 'city', text)
        elif step in ('school', 'edit_school'):
            await _show_options_for_text(update, context, 'school', text)
        elif step in ('class', 'edit_class'):
            class_name = re.sub(r'[\s-]+', '', text.upper())
            if not re.fullmatch(r'[0-9]{1,2}[А-ЯЁ]', class_name):
                await update.effective_message.reply_text(
                    'Введите класс в формате <b>5А</b> или <b>11Б</b>.',
                    parse_mode=ParseMode.HTML,
                    reply_markup=cancel_keyboard(),
                )
                return
            profile = API.upsert_user(
                user.id,
                {
                    'username': user.username or '',
                    'first_name': user.first_name or '',
                    'last_name': user.last_name or '',
                    'class_name': class_name,
                },
            )
            context.user_data.clear()
            await update.effective_message.reply_text(
                f'<b>Профиль настроен 🎉</b>\n🏫 {escape(profile.get("school_name"))} · 🎓 {escape(class_name)}',
                parse_mode=ParseMode.HTML,
                reply_markup=main_keyboard(),
            )
    except (TelegramApiError, KeyError, ValueError) as exc:
        log.warning('Telegram text interaction failed: %s', exc)
        await update.effective_message.reply_text('Не удалось выполнить запрос. Попробуйте ещё раз позже.')


async def _schedule_view(update, day=None, edit=True):
    profile = API.get_user(update.effective_user.id) or {}
    if not profile.get('is_complete'):
        await _edit_or_reply(update, 'Сначала настройте профиль командой /start.', back_keyboard(), edit=edit)
        return
    if day is None:
        await _edit_or_reply(
            update,
            f'<b>📅 Расписание</b>\n🏫 {escape(profile.get("school_name"))} · 🎓 {escape(profile.get("class_name"))}\n\nВыберите день:',
            day_keyboard(), edit=edit,
        )
        return
    if day not in DAYS:
        await _edit_or_reply(update, 'День не распознан. Выберите его из списка.', day_keyboard())
        return
    records = API.schedules_by_school(profile['school_id'])
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton('↔️ Другой день', callback_data='menu:schedule')],
        [InlineKeyboardButton('🏠 Главное меню', callback_data='menu:main')],
    ])
    await _edit_or_reply(update, schedule_text(profile, records, day), keyboard, edit=edit)


async def _profile_view(update, edit=True):
    profile = API.get_user(update.effective_user.id)
    if not profile:
        await _edit_or_reply(update, 'Профиль ещё не создан. Нажмите /start.', main_keyboard(), edit=edit)
        return
    await _edit_or_reply(update, profile_text(profile), profile_keyboard(), edit=edit)


async def _settings_view(update, edit=True):
    profile = API.get_user(update.effective_user.id) or {}
    await _edit_or_reply(
        update,
        '<b>⚙️ Настройки</b>\nВыберите параметры показа расписания и уведомлений.',
        settings_keyboard(profile), edit=edit,
    )


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await _enabled_or_message(update):
        return
    data = query.data or ''
    telegram_id = update.effective_user.id
    try:
        if data == 'noop':
            return
        if data == 'setup:cancel':
            context.user_data.clear()
            await query.edit_message_text('\u041d\u0430\u0441\u0442\u0440\u043e\u0439\u043a\u0430 \u043e\u0442\u043c\u0435\u043d\u0435\u043d\u0430. \u041d\u0430\u0447\u043d\u0438\u0442\u0435 \u0441\u043d\u043e\u0432\u0430 \u043a\u043e\u043c\u0430\u043d\u0434\u043e\u0439 /start.')
            return
        if data.startswith('page:'):
            _, kind, raw_page = data.split(':', 2)
            title = {'region': '\u0412\u044b\u0431\u0435\u0440\u0438\u0442\u0435 \u0440\u0435\u0433\u0438\u043e\u043d', 'city': '\u0412\u044b\u0431\u0435\u0440\u0438\u0442\u0435 \u0433\u043e\u0440\u043e\u0434', 'school': '\u0412\u044b\u0431\u0435\u0440\u0438\u0442\u0435 \u0448\u043a\u043e\u043b\u0443'}.get(kind, '\u0412\u044b\u0431\u043e\u0440')
            await send_options(update, context, title, context.user_data.get('options', []), kind, int(raw_page), edit=True)
            return
        if data.startswith('pick:'):
            _, kind, raw_id = data.split(':', 2)
            item_id = int(raw_id)
            item = next((entry for entry in context.user_data.get('options', []) if int(entry['id']) == item_id), None)
            if item is None:
                context.user_data.clear()
                await query.edit_message_text('\u0421\u043f\u0438\u0441\u043e\u043a \u0443\u0441\u0442\u0430\u0440\u0435\u043b. \u0417\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u0435 /start \u0438 \u043f\u043e\u0432\u0442\u043e\u0440\u0438\u0442\u0435 \u0432\u044b\u0431\u043e\u0440.')
                return
            user = update.effective_user
            patch = {'username': user.username or '', 'first_name': user.first_name or '', 'last_name': user.last_name or ''}
            if kind == 'region':
                patch.update(region_id=item_id, city_id=None, school_id=None, class_name='')
                next_step, prompt = 'city', '<b>\u0428\u0430\u0433 2 \u0438\u0437 4 \u00b7 \u0413\u043e\u0440\u043e\u0434</b>\n\u0412\u0432\u0435\u0434\u0438\u0442\u0435 \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u0435 \u0433\u043e\u0440\u043e\u0434\u0430.'
            elif kind == 'city':
                patch.update(city_id=item_id, school_id=None, class_name='')
                next_step, prompt = 'school', '<b>\u0428\u0430\u0433 3 \u0438\u0437 4 \u00b7 \u0428\u043a\u043e\u043b\u0430</b>\n\u0412\u0432\u0435\u0434\u0438\u0442\u0435 \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u0435 \u0438\u043b\u0438 \u043d\u043e\u043c\u0435\u0440 \u0448\u043a\u043e\u043b\u044b.'
            elif kind == 'school':
                patch.update(school_id=item_id, class_name='')
                next_step, prompt = 'class', '<b>\u0428\u0430\u0433 4 \u0438\u0437 4 \u00b7 \u041a\u043b\u0430\u0441\u0441</b>\n\u041d\u0430\u043f\u0440\u0438\u043c\u0435\u0440, <b>5\u0410</b>.'
            else:
                context.user_data.clear()
                await query.edit_message_text('\u041d\u0435\u0432\u0435\u0440\u043d\u044b\u0439 \u0432\u044b\u0431\u043e\u0440. \u041d\u0430\u0447\u043d\u0438\u0442\u0435 \u0441\u043d\u043e\u0432\u0430: /start')
                return
            await API.upsert_user(telegram_id, patch)
            context.user_data['setup_step'] = next_step
            for key in ('options', 'options_kind', 'options_page'):
                context.user_data.pop(key, None)
            await query.edit_message_text(prompt, parse_mode=ParseMode.HTML, reply_markup=cancel_keyboard())
            return
        if data == 'menu:schedule':
            await _schedule_view(update, edit=True)
        elif data.startswith('day:'):
            day = data.split(':', 1)[1]
            if day not in DAYS:
                await query.edit_message_text('\u0414\u0435\u043d\u044c \u043d\u0435 \u0440\u0430\u0441\u043f\u043e\u0437\u043d\u0430\u043d.', reply_markup=day_keyboard())
                return
            profile = API.get_user(telegram_id) or {}
            if not profile.get('is_complete'):
                await query.edit_message_text('\u0421\u043d\u0430\u0447\u0430\u043b\u0430 \u043d\u0430\u0441\u0442\u0440\u043e\u0439\u0442\u0435 \u043f\u0440\u043e\u0444\u0438\u043b\u044c \u043a\u043e\u043c\u0430\u043d\u0434\u043e\0439 /start.', reply_markup=main_keyboard())
                return
            keyboard = InlineKeyboardMarkup([[InlineKeyboardButton('\u2194\ufe0f \u0414\u0440\u0443\u0433\u043e\u0439 \u0434\u0435\u043d\u044c', callback_data='menu:schedule')], [InlineKeyboardButton('\U0001f3e0 \u0413\u043b\u0430\u0432\u043d\u043e\u0435 \u043c\u0435\u043d\u044e', callback_data='menu:main')]])
            await query.edit_message_text(schedule_text(profile, API.schedules_by_school(profile['school_id']), day), parse_mode=ParseMode.HTML, reply_markup=keyboard)
        elif data == 'menu:main':
            await query.edit_message_text('<b>\U0001f3eb \u0428\u043a\u043e\u043b\u044c\u043d\u043e\u0435 \u0440\u0430\u0441\u043f\u0438\u0441\u0430\u043d\u0438\u0435</b>\n\u0412\u044b\u0431\u0435\u0440\u0438\u0442\u0435 \u0440\u0430\u0437\u0434\u0435\u043b.', parse_mode=ParseMode.HTML, reply_markup=main_keyboard())
        elif data == 'menu:profile':
            await _profile_view(update, edit=True)
        elif data == 'menu:settings':
            await _settings_view(update, edit=True)
        elif data == 'profile:edit':
            await begin_setup(update, context, editing=True)
        elif data == 'profile:reset:ask':
            keyboard = InlineKeyboardMarkup([[InlineKeyboardButton('\U0001f5d1 \u0414\u0430, \u043e\u0447\u0438\u0441\u0442\u0438\u0442\u044c', callback_data='profile:reset:confirm')], [InlineKeyboardButton('\u21a9\ufe0f \u041e\u0442\u043c\u0435\u043d\u0430', callback_data='menu:profile')]])
            await query.edit_message_text('<b>\u041e\u0447\u0438\u0441\u0442\u0438\u0442\u044c \u043f\u0440\u043e\u0444\u0438\u043b\u044c?</b>\n\u0420\u0435\u0433\u0438\u043e\u043d, \u0433\u043e\u0440\u043e\u0434, \u0448\u043a\u043e\u043b\u0443 \u0438 \u043a\u043b\u0430\u0441\u0441 \u043c\u043e\u0436\u043d\u043e \u0431\u0443\u0434\u0435\u0442 \u0432\u044b\u0431\u0440\u0430\u0442\u044c \u0437\u0430\u043d\u043e\u0432\u043e.', parse_mode=ParseMode.HTML, reply_markup=keyboard)
        elif data == 'profile:reset:confirm':
            user = update.effective_user
            API.delete_user(telegram_id)
            API.upsert_user(telegram_id, {'username': user.username or '', 'first_name': user.first_name or '', 'last_name': user.last_name or '', 'region_id': None, 'city_id': None, 'school_id': None, 'class_name': ''})
            context.user_data.clear()
            await query.edit_message_text('\u041f\u0440\u043e\u0444\u0438\u043b\u044c \u043e\u0447\u0438\u0449\u0435\u043d. \u041d\u0430\u0441\u0442\u0440\u043e\u0439\u0442\u0435 \u0435\u0433\u043e \u0437\u0430\u043d\u043e\u0432\u043e \u043a\u043e\u043c\u0430\u043d\u0434\u043e\u0439 /start.')
        elif data in {'toggle:bell', 'toggle:strike', 'toggle:notify'}:
            field = {'toggle:bell': 'show_bell_times', 'toggle:strike': 'strike_past_lessons', 'toggle:notify': 'notifications_enabled'}[data]
            profile = API.get_user(telegram_id) or {}
            profile = API.upsert_user(telegram_id, {field: not bool(profile.get(field, True))})
            await query.edit_message_text('<b>\u041d\u0430\u0441\u0442\u0440\u043e\u0439\u043a\u0430 \u0441\u043e\u0445\u0440\u0430\u043d\u0435\u043d\u0430 \u2705</b>', parse_mode=ParseMode.HTML, reply_markup=settings_keyboard(profile))
        else:
            await query.edit_message_text('\u0414\u0435\u0439\u0441\u0442\u0432\u0438\u0435 \u0443\u0441\u0442\u0430\u0440\u0435\u043b\u043e. \u041e\u0442\u043a\u0440\u043e\u0439\u0442\u0435 /start.', reply_markup=main_keyboard())
    except (TelegramApiError, ValueError, KeyError) as exc:
        log.warning('Telegram callback failed: %s', exc)
        await query.edit_message_text('\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u0432\u044b\u043f\u043e\u043b\u043d\u0438\u0442\u044c \u0437\u0430\u043f\u0440\u043e\u0441. \u041f\u043e\u043f\u0440\u043e\u0431\u0443\u0439\u0442\u0435 \u043f\u043e\u0437\u0436\u0435.', reply_markup=back_keyboard())

async def notification_loop(application: Application):
    while True:
        try:
            if API.bot_enabled():
                for change in API.pending_changes():
                    telegram_ids = API.subscribers(change['school_id'], change.get('class_name', ''))
                    if not telegram_ids:
                        continue
                    class_label = escape(change.get('class_name') or '\u0432\u0441\u0435 \u043a\u043b\u0430\u0441\u0441\u044b')
                    text = ('<b>\U0001f4e2 \u0418\u0437\u043c\u0435\u043d\u0435\u043d\u0438\u0435 \u0440\u0430\u0441\u043f\u0438\u0441\u0430\u043d\u0438\u044f</b>\n'
                            f'\U0001f3eb {escape(change.get("school_name"))}\n'
                            f'\U0001f4c5 {escape(DAYS.get(change.get("day"), change.get("day", "")))}\n'
                            f'\U0001f393 {class_label}')
                    all_delivered = True
                    for telegram_id in telegram_ids:
                        try:
                            await application.bot.send_message(chat_id=telegram_id, text=text, parse_mode=ParseMode.HTML,
                                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('\U0001f4c5 \u0420\u0430\u0441\u043f\u0438\u0441\u0430\u043d\u0438\u0435', callback_data='menu:schedule')]]))
                        except Exception as exc:
                            all_delivered = False
                            log.warning('Telegram delivery failed for chat %s: %s', telegram_id, exc)
                    if all_delivered:
                        API.mark_notified([change['id']])
        except TelegramApiError as exc:
            log.warning('Telegram notification poll failed: %s', exc)
        await asyncio.sleep(NOTIFY_POLL_SECONDS)


async def _post_init(application: Application):
    await application.bot.set_my_commands([
        BotCommand('start', '\u041e\u0442\u043a\u0440\u044b\u0442\u044c \u043c\u0435\u043d\u044e \u0438\u043b\u0438 \u043d\u0430\u0441\u0442\u0440\u043e\u0438\u0442\u044c \u043f\u0440\u043e\u0444\u0438\u043b\u044c'),
        BotCommand('schedule', '\u041f\u043e\u0441\u043c\u043e\u0442\u0440\u0435\u0442\u044c \u0440\u0430\u0441\u043f\u0438\u0441\u0430\u043d\u0438\u0435'),
        BotCommand('profile', '\u041f\u043e\u0441\u043c\u043e\u0442\u0440\u0435\u0442\u044c \u043f\u0440\u043e\u0444\u0438\u043b\u044c'),
        BotCommand('settings', '\u041d\u0430\u0441\u0442\u0440\u043e\u0439\u043a\u0438 \u0440\u0430\u0441\u043f\u0438\u0441\u0430\u043d\u0438\u044f'),
        BotCommand('help', '\u041f\u043e\u043c\u043e\u0449\u044c'),
    ])
    await application.bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    application.create_task(notification_loop(application))

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    log.error('Unhandled Telegram update error: %s', context.error, exc_info=context.error)


def main():
    if not TOKEN:
        raise RuntimeError('Set TELEGRAM_BOT_TOKEN in .env before starting the Telegram bot.')
    from telegram.request import HTTPXRequest

    request = HTTPXRequest(connect_timeout=20, read_timeout=30, write_timeout=30, pool_timeout=10)
    updates_request = HTTPXRequest(connect_timeout=20, read_timeout=45, write_timeout=30, pool_timeout=10)
    app = (
        Application.builder()
        .token(TOKEN)
        .request(request)
        .get_updates_request(updates_request)
        .post_init(_post_init)
        .build()
    )
    app.add_handler(CommandHandler('start', start))
    app.add_handler(CommandHandler('help', help_command))
    app.add_handler(CommandHandler('schedule', schedule_command))
    app.add_handler(CommandHandler('profile', profile_command))
    app.add_handler(CommandHandler('settings', settings_command))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(error_handler)
    log.info('Telegram timetable bot starting; site=%s', SITE_URL)
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=False, bootstrap_retries=-1)


if __name__ == '__main__':
    main()
