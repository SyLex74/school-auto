"""Standalone MAX timetable bot using the official MAX Bot API."""

import html
import logging
import os
import re
import time
from datetime import datetime
from urllib.parse import quote

from dotenv import load_dotenv

from max_api_client import MaxApiError, MaxBotApi, MaxSiteApi

load_dotenv()
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
log = logging.getLogger('max-timetable-bot')
TOKEN = os.environ.get('MAX_BOT_TOKEN', '').strip()
SITE_URL = os.environ.get('SITE_URL', 'http://web:8000')
SITE_API_KEY = os.environ.get('BOT_API_KEY', '')
MAX_API = MaxBotApi(TOKEN) if TOKEN else None
SITE_API = MaxSiteApi(SITE_URL, SITE_API_KEY) if SITE_API_KEY else None
DAYS = {
    'monday': 'Понедельник', 'tuesday': 'Вторник', 'wednesday': 'Среда',
    'thursday': 'Четверг', 'friday': 'Пятница', 'saturday': 'Суббота',
}
LESSON_TIMES = (
    ('08:00', '08:45'), ('08:55', '09:40'), ('09:50', '10:35'),
    ('10:45', '11:30'), ('11:50', '12:35'), ('12:45', '13:30'),
    ('13:40', '14:25'), ('14:35', '15:20'),
)


def esc(value):
    return html.escape(str(value or ''), quote=False)


def keyboard(rows):
    return [[{'type': 'callback', 'text': label, 'payload': payload} for label, payload in row] for row in rows]


def main_buttons():
    return keyboard([
        [('📅 Расписание', 'menu:schedule')],
        [('👤 Профиль', 'menu:profile'), ('⚙️ Настройки', 'menu:settings')],
    ])


def back_buttons():
    return keyboard([[('🏠 Главное меню', 'menu:main')]])


def profile_text(profile):
    return (
        '<b>👤 Профиль</b>\n'
        f'Регион: {esc(profile.get("region_name") or "не выбран")}\n'
        f'Город: {esc(profile.get("city_name") or "не выбран")}\n'
        f'Школа: {esc(profile.get("school_name") or "не выбрана")}\n'
        f'Класс: {esc(profile.get("class_name") or "не указан")}'
    )


def schedule_text(profile, schedules, day):
    matches = []
    for item in schedules:
        if item.get('day') != day:
            continue
        for group in item.get('schedule_data') or []:
            if (group.get('name') or '').strip().casefold() == (profile.get('class_name') or '').strip().casefold():
                matches.append(group.get('lessons') or [])
    lessons = max(matches, key=len, default=[])
    title = f'<b>📚 {esc(DAYS.get(day, day))}</b>\n🏫 {esc(profile.get("school_name"))} · 🎓 {esc(profile.get("class_name"))}\n'
    if not lessons:
        return title + '\nРасписание пока не добавлено.'
    today = datetime.now().strftime('%A').lower()
    rendered = []
    for index, lesson in enumerate(lessons, 1):
        subject = (lesson.get('subject') or '').strip()
        if not subject or subject == '--|--':
            continue
        rooms = []
        for room in lesson.get('classrooms') or []:
            label = room.get('classroom') if isinstance(room, dict) else room
            if label:
                rooms.append(str(label).strip())
        period = f' <i>{LESSON_TIMES[index - 1][0]}–{LESSON_TIMES[index - 1][1]}</i>' if index <= len(LESSON_TIMES) and profile.get('show_bell_times', True) else ''
        room_text = f' · каб. {esc(", ".join(rooms))}' if rooms else ''
        line = f'<b>{index:02}</b> {esc(subject)}{period}{room_text}'
        if day == today and profile.get('strike_past_lessons', True) and index <= len(LESSON_TIMES) and datetime.now().strftime('%H:%M') > LESSON_TIMES[index - 1][1]:
            line = f'<s>{line}</s>'
        rendered.append(line)
    return title + '\n' + ('\n'.join(rendered) if rendered else 'На этот день уроков нет.')


def reply(user_id, text, buttons=None):
    return MAX_API.send_message(user_id, text, buttons)


def user_identity(user):
    return {
        'username': user.get('username') or '',
        'first_name': user.get('first_name') or '',
        'last_name': user.get('last_name') or '',
    }


def setup_prompt(user_id, user, step):
    profile = SITE_API.user(user_id) or {}
    identity = user_identity(user)
    if step == 'region':
        reply(user_id, 'Введите регион, например: Челябинская область.\nДля отмены отправьте «отмена».')
        return
    if step == 'city':
        reply(user_id, 'Введите город в выбранном регионе.')
        return
    if step == 'school':
        reply(user_id, 'Введите номер или название школы.')
        return
    if step == 'class':
        reply(user_id, 'Введите класс, например 5А.')
        return
    reply(user_id, 'Не удалось определить шаг настройки. Отправьте «профиль» для повторной настройки.', back_buttons())


def options_buttons(kind, items, page=0, query=''):
    page_size = 7
    pages = max(1, (len(items) + page_size - 1) // page_size)
    page = max(0, min(page, pages - 1))
    rows = []
    for item in items[page * page_size:(page + 1) * page_size]:
        title = item.get('display_name', item.get('name', '—'))
        rows.append([(str(title)[:48], f'pick:{kind}:{item["id"]}')])
    nav = []
    if page:
        nav.append(('⬅️', f'page:{kind}:{page-1}:{quote(query, safe="")}'))
    if page + 1 < pages:
        nav.append(('➡️', f'page:{kind}:{page+1}:{quote(query, safe="")}'))
    if nav:
        rows.append(nav)
    rows.append([('✖️ Отмена', 'setup:cancel')])
    return keyboard(rows)


def begin_profile(user_id, user):
    profile = SITE_API.user(user_id)
    identity = user_identity(user)
    if profile is None:
        profile = SITE_API.upsert_user(user_id, {**identity, 'region_id': None, 'city_id': None, 'school_id': None, 'class_name': ''})
    elif any(profile.get(key, '') != value for key, value in identity.items()):
        profile = SITE_API.upsert_user(user_id, identity)
    if profile.get('is_complete'):
        reply(user_id, f'<b>С возвращением, {esc(user.get("first_name"))}!</b>\n{esc(profile.get("school_name"))} · {esc(profile.get("class_name"))}', main_buttons())
    else:
        reply(user_id, '<b>Настроим профиль за четыре шага: регион → город → школа → класс.</b>')
        setup_prompt(user_id, user, 'region')


def start_setup_for_edit(user_id):
    profile = SITE_API.user(user_id) or {}
    if profile.get('region_id'):
        if profile.get('city_id'):
            if profile.get('school_id'):
                return 'class'
            return 'school'
        return 'city'
    return 'region'


def handle_text(update):
    message = update.get('message') or {}
    sender = message.get('sender') or {}
    user_id = sender.get('user_id')
    text = ((message.get('body') or {}).get('text') or '').strip()
    if not user_id or not text:
        return
    lowered = text.casefold()
    if lowered in {'/start', 'start', 'начать', 'начало'}:
        begin_profile(user_id, sender)
        return
    if lowered in {'/help', 'help', 'помощь'}:
        reply(user_id, '<b>Команды</b>\n/start — открыть меню\nрасписание — выбрать день\nпрофиль — посмотреть или настроить профиль\nнастройки — параметры и уведомления', main_buttons())
        return
    if lowered in {'меню', 'главное меню'}:
        reply(user_id, '<b>Школьное расписание</b>\nВыберите действие:', main_buttons())
        return
    if lowered in {'профиль', 'profile'}:
        profile = SITE_API.user(user_id)
        if profile and profile.get('is_complete'):
            buttons = keyboard([[('✏️ Изменить', 'profile:edit')], [('🏠 Меню', 'menu:main')]])
            reply(user_id, profile_text(profile), buttons)
        else:
            setup_prompt(user_id, sender, start_setup_for_edit(user_id))
        return
    if lowered in {'расписание', 'schedule'}:
        show_schedule_days(user_id)
        return
    if lowered in {'настройки', 'settings'}:
        show_settings(user_id)
        return
    if lowered in {'отмена', 'cancel'}:
        reply(user_id, 'Настройка отменена.', main_buttons())
        return

    profile = SITE_API.user(user_id) or {}
    if not profile.get('region_id'):
        items = SITE_API.regions(text)
        kind = 'region'
    elif not profile.get('city_id'):
        items = SITE_API.cities(profile['region_id'], text)
        kind = 'city'
    elif not profile.get('school_id'):
        items = SITE_API.schools(profile['city_id'], text)
        kind = 'school'
    else:
        class_name = re.sub(r'[\s-]+', '', text.upper())
        if not re.fullmatch(r'[0-9]{1,2}[А-ЯЁ]', class_name):
            reply(user_id, 'Введите класс в формате 5А или 11Б.')
            return
        SITE_API.upsert_user(user_id, {**user_identity(sender), 'class_name': class_name})
        reply(user_id, f'<b>Профиль настроен.</b>\n{esc(profile.get("school_name"))} · {esc(class_name)}', main_buttons())
        return
    if not items:
        reply(user_id, 'Совпадений не найдено. Уточните название и отправьте снова.')
        return
    reply(user_id, 'Выберите вариант:', options_buttons(kind, items, query=text))


def show_schedule_days(user_id):
    profile = SITE_API.user(user_id) or {}
    if not profile.get('is_complete'):
        reply(user_id, 'Сначала настройте профиль командой /start.', main_buttons())
        return
    rows = [[(DAYS[day], f'day:{day}')] for day in DAYS]
    rows.append([('🏠 Главное меню', 'menu:main')])
    reply(user_id, f'<b>Расписание</b>\n{esc(profile.get("school_name"))} · {esc(profile.get("class_name"))}\nВыберите день:', keyboard(rows))


def show_settings(user_id):
    profile = SITE_API.user(user_id) or {}
    buttons = keyboard([
        [(f'{"🔔" if profile.get("show_bell_times", True) else "🔕"} Время уроков', 'toggle:bell')],
        [(f'{"✅" if profile.get("strike_past_lessons", True) else "⬜"} Прошедшие уроки', 'toggle:strike')],
        [(f'{"📣" if profile.get("notifications_enabled", True) else "🔕"} Уведомления', 'toggle:notify')],
        [('🏠 Главное меню', 'menu:main')],
    ])
    reply(user_id, '<b>Настройки</b>\nНажмите, чтобы переключить параметр.', buttons)


def handle_callback(update):
    callback = update.get('callback') or {}
    message = update.get('message') or {}
    sender = callback.get('user') or message.get('sender') or {}
    user_id = sender.get('user_id')
    callback_id = callback.get('callback_id')
    action = str(callback.get('payload') or '')
    if not user_id:
        return
    try:
        if action == 'menu:main':
            MAX_API.answer_callback(callback_id, text='<b>Школьное расписание</b>\nВыберите действие:', buttons=main_buttons())
        elif action == 'menu:schedule':
            profile = SITE_API.user(user_id) or {}
            if not profile.get('is_complete'):
                MAX_API.answer_callback(callback_id, text='Сначала настройте профиль командой /start.', buttons=main_buttons())
            else:
                rows = [[(name, f'day:{day}')] for day, name in DAYS.items()]
                MAX_API.answer_callback(callback_id, text='<b>Выберите день:</b>', buttons=keyboard(rows))
        elif action.startswith('day:'):
            day = action.split(':', 1)[1]
            profile = SITE_API.user(user_id) or {}
            text = schedule_text(profile, SITE_API.schedules(profile['school_id']), day)
            buttons = keyboard([[('↔️ Другой день', 'menu:schedule')], [('🏠 Меню', 'menu:main')]])
            MAX_API.answer_callback(callback_id, text=text, buttons=buttons)
        elif action == 'menu:profile':
            profile = SITE_API.user(user_id) or {}
            MAX_API.answer_callback(callback_id, text=profile_text(profile), buttons=keyboard([[('✏️ Изменить', 'profile:edit')], [('🏠 Меню', 'menu:main')]]))
        elif action == 'menu:settings':
            show_settings(user_id)
            MAX_API.answer_callback(callback_id, text='Настройки отправлены сообщением.')
        elif action == 'profile:edit':
            SITE_API.upsert_user(user_id, {
                'region_id': None, 'city_id': None, 'school_id': None, 'class_name': '',
            })
            MAX_API.answer_callback(callback_id, text='Начнём настройку профиля заново. Введите регион.')
        elif action == 'setup:cancel':
            MAX_API.answer_callback(callback_id, text='Настройка отменена.', buttons=main_buttons())
        elif action.startswith('page:'):
            _, kind, page_value, query = action.split(':', 3)
            profile = SITE_API.user(user_id) or {}
            if kind == 'region':
                items = SITE_API.regions(query)
            elif kind == 'city':
                items = SITE_API.cities(profile['region_id'], query)
            else:
                items = SITE_API.schools(profile['city_id'], query)
            MAX_API.answer_callback(callback_id, text='Выберите вариант:', buttons=options_buttons(kind, items, int(page_value), query))
        elif action.startswith('pick:'):
            _, kind, raw_id = action.split(':', 2)
            identifier = int(raw_id)
            profile = SITE_API.user(user_id) or {}
            if kind == 'region':
                patch = {'region_id': identifier, 'city_id': None, 'school_id': None, 'class_name': ''}
                prompt = 'Введите город в выбранном регионе.'
            elif kind == 'city':
                patch = {'city_id': identifier, 'school_id': None, 'class_name': ''}
                prompt = 'Введите номер или название школы.'
            else:
                patch = {'school_id': identifier, 'class_name': ''}
                prompt = 'Введите класс, например 5А.'
            SITE_API.upsert_user(user_id, patch)
            MAX_API.answer_callback(callback_id, text=prompt)
        elif action.startswith('toggle:'):
            field = {'toggle:bell': 'show_bell_times', 'toggle:strike': 'strike_past_lessons', 'toggle:notify': 'notifications_enabled'}.get(action)
            profile = SITE_API.user(user_id) or {}
            if field:
                profile = SITE_API.upsert_user(user_id, {field: not bool(profile.get(field, True))})
            rows = [[(f'{"🔔" if profile.get("show_bell_times", True) else "🔕"} Время уроков', 'toggle:bell')],
                    [(f'{"✅" if profile.get("strike_past_lessons", True) else "⬜"} Прошедшие уроки', 'toggle:strike')],
                    [(f'{"📣" if profile.get("notifications_enabled", True) else "🔕"} Уведомления', 'toggle:notify')],
                    [('🏠 Меню', 'menu:main')]]
            MAX_API.answer_callback(callback_id, text='Настройка обновлена.', buttons=keyboard(rows))
        else:
            MAX_API.answer_callback(callback_id, text='Команда не распознана. Отправьте /start.')
    except (MaxApiError, KeyError, ValueError) as exc:
        log.exception('MAX callback failed: %s', exc)
        if callback_id:
            MAX_API.answer_callback(callback_id, text='Не удалось выполнить запрос. Попробуйте позже.')


def process_update(update):
    if not SITE_API.enabled():
        return
    kind = update.get('update_type')
    if kind == 'bot_started':
        user = update.get('user') or {}
        if user.get('user_id') is not None:
            begin_profile(user['user_id'], user)
    elif kind == 'message_created':
        handle_text(update)
    elif kind == 'message_callback':
        handle_callback(update)


def notification_tick():
    if not SITE_API.enabled():
        return
    for change in SITE_API.pending_changes():
        user_ids = SITE_API.subscribers(change['school_id'], change.get('class_name', ''))
        if not user_ids:
            continue
        text = (
            '<b>📣 Изменение расписания</b>\n'
            f'🏫 {esc(change.get("school_name"))}\n'
            f'📅 {esc(DAYS.get(change.get("day"), change.get("day", "")))}\n'
            f'🎓 {esc(change.get("class_name") or "все классы")}'
        )
        delivered = True
        for user_id in user_ids:
            try:
                reply(user_id, text, keyboard([[('📅 Расписание', 'menu:schedule')]]))
            except MaxApiError as exc:
                delivered = False
                log.warning('MAX notification delivery failed for user: %s', exc)
                time.sleep(0.6)
        if delivered:
            SITE_API.mark_notified([change['id']])


def main():
    if not TOKEN:
        raise RuntimeError('Set MAX_BOT_TOKEN in .env after creating and moderating a MAX bot.')
    if not SITE_API_KEY:
        raise RuntimeError('Set BOT_API_KEY in .env for the private site API.')
    marker = None
    last_notification_check = 0.0
    log.info('MAX timetable bot starting; site=%s', SITE_URL)
    while True:
        try:
            updates = MAX_API.get_updates(marker)
            marker = updates.get('marker', marker)
            for update in updates.get('updates') or []:
                try:
                    process_update(update)
                except MaxApiError as exc:
                    log.exception('MAX update processing failed: %s', exc)
            if time.monotonic() - last_notification_check >= 60:
                notification_tick()
                last_notification_check = time.monotonic()
        except MaxApiError as exc:
            log.warning('MAX polling/API error: %s', exc)
            time.sleep(5)


if __name__ == '__main__':
    main()
