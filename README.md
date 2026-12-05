# Сервис составления школьного расписания и чат-бот ВКонтакте

Программный комплекс для автоматизации составления, редактирования и оперативного распространения школьного расписания. Разработан командой «Неандертальцы» (ЦЦОД «IT-куб» г. Сатка) для конкурса «ИКаР-КОД» (сезон 2026–2027).

**Актуальная версия:** `v2.4.3`  
**Площадки внедрения:** МАОУ «СОШ № 5», МАОУ «СОШ № 40» (г. Сатка)

## Архитектура и стек
* **Backend:** Python 3.12, Django 5.0+, PostgreSQL (`psycopg` 3.2)
* **Импорт таблиц:** `openpyxl` (`.xlsx`), `xlrd` (`.xls`)
* **Справочники и безопасность:** `django-cities-light`, `django-simple-captcha`, `cryptography`
* **Чат-бот:** `vk-api` (VK Bot Long Poll), задел под `python-telegram-bot`
* **Продакшн-сервер:** `gunicorn`, `whitenoise`

## Быстрый запуск (локальная развёртка)

### 1. Клонирование и установка зависимостей
```bash
git clone <ссылка_на_ваш_репозиторий>
cd <папка_проекта>
python -m venv venv
source venv/bin/activate  # для Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Настройка переменных окружения
Создайте файл `.env` в корне проекта (по образцу `.env.example`). **Реальные токены и пароли в репозиторий не загружаются.**

Пример содержимого `.env`:
```env
DEBUG=True
SECRET_KEY=your_django_secret_key_here
ALLOWED_HOSTS=127.0.0.1,localhost

# База данных PostgreSQL
DB_NAME=school_schedule
DB_USER=postgres
DB_PASSWORD=your_db_password
DB_HOST=127.0.0.1
DB_PORT=5432

# Интеграция с ботом ВК и внутренним API
VK_GROUP_TOKEN=your_vk_community_token_here
SITE_API_URL=http://127.0.0.1:8000
SITE_API_TOKEN=your_internal_api_token_here
```

### 3. Инициализация базы данных и справочников
```bash
python manage.py migrate
python manage.py cities_light  # загрузка базы регионов и городов (опционально)
python manage.py createsuperuser
```

### 4. Запуск сайта и бота
В первом терминале запустите веб-приложение (для разработки или через `gunicorn` для сервера):
```bash
python manage.py runserver
```

Во втором терминале запустите модуль бота ВКонтакте:
```bash
python bot.py  # укажите актуальное имя главного файла бота
```

## Тестирование и документация
* Сценарии приёмочных испытаний и замеры производительности описаны в файле `TESTING_LOG.md` (Приложение 8 паспорта проекта).
* Для демонстрации без доступа к сети Интернет используется локальный веб-интерфейс редактора (работа бота ВК требует подключения к серверам VK API).
