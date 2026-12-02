# Школьное расписание и CRM

## О проекте

«Школьное расписание» — веб-приложение на Django для загрузки, хранения и просмотра школьного расписания. Пользователь может работать через браузер, а VK-бот предоставляет ученикам доступ к расписанию и уведомлениям. В проект также входит CRM-модуль для организаций: контакты, сделки, задачи и журнал активности.

Проект умеет:

- регистрировать пользователей и подтверждать электронную почту;
- сохранять профиль пользователя с регионом, городом и школой;
- импортировать расписание из Excel и показывать его по дням;
- сравнивать изменения расписаний и формировать уведомления;
- обслуживать приватный API для VK-бота;
- вести CRM-данные организации;
- шифровать чувствительные поля CRM с помощью Fernet и хранить HMAC-дайджесты для поиска;
- запускать Django, PostgreSQL, Nginx и VK-бота в Docker Compose.

## Архитектура

```text
Браузер ──> Nginx :80/:8080 ──> Django + Gunicorn :8000 ──> PostgreSQL
                                     ▲
                                     │ HTTP API
                                  VK-бот
```

Основные компоненты:

- `school_schedule/` — настройки Django, корневые URL и WSGI-entrypoint.
- `schedule_app/` — модели, формы, веб-страницы, CRM, API и импорт расписания.
- `schedule_app/services/import_service.py` — чтение и разбор Excel.
- `schedule_app/services/schedule_service.py` — сравнение расписаний, cache и уведомления.
- `bot.py`, `api_client.py` — VK-бот и HTTP-клиент к API сайта.
- `templates/`, `static/` — HTML-шаблоны, CSS и JavaScript.
- `docker-compose.yml` — сервисы `db`, `web`, `nginx` и опциональный `bot`.

## Требования

Для запуска контейнеров необходимы:

- Docker Desktop с Docker Compose;
- PowerShell на Windows или терминал на Linux/macOS;
- свободные порты `80`, `8000` и `8080`.

Для разработки без контейнеров также потребуются Python 3.11 и PostgreSQL, но рекомендуемый запуск проекта описан ниже через Compose.

## Первый запуск на Windows

Все команды выполняйте из каталога проекта:

```powershell
cd C:\Users\<ваше-имя>\Desktop\school-auto\school_schedule
```

### 1. Проверьте и настройте `.env`

Compose и Django читают настройки и секреты из `.env`. Этот файл не следует добавлять в Git или в Docker-образ.

Не коммитьте реальные значения `SECRET_KEY`, `CRM_ENCRYPTION_KEY`, `CRM_LOOKUP_KEY`, `VK_TOKEN`, `BOT_API_KEY`, `EMAIL_HOST_PASSWORD` и `POSTGRES_PASSWORD`. Если секрет уже публиковался, замените его и согласованно обновите все использующие его сервисы.

Обязательные параметры для базы и CRM:

```dotenv
SECRET_KEY=<случайный-секрет-django>
DEBUG=True

POSTGRES_DB=school_schedule
POSTGRES_USER=school_user
POSTGRES_PASSWORD=<уникальный-пароль-базы>
POSTGRES_HOST=db
POSTGRES_PORT=5432

CRM_ENCRYPTION_KEY=<fernet-ключ>
CRM_LOOKUP_KEY=<длинный-случайный-ключ-для-hmac>
```

Для CRM encryption key используйте ключ Fernet, например, сгенерированный локально:

```powershell
docker compose run --rm --no-deps web python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Сгенерируйте и сохраните `CRM_ENCRYPTION_KEY` до первого сохранения CRM-данных. Не меняйте его после шифрования без процедуры ротации: старые значения перестанут расшифровываться. Аналогично, смена `CRM_LOOKUP_KEY` влияет на поиск зашифрованных полей.

Для VK-функций установите корректные `VK_TOKEN`, `VK_GROUP_ID`, `BOT_API_KEY`, `SITE_URL` и `COMMUNITY_LINK`. Если запускать только сайт, профиль бота включать не нужно. Для регистрации по электронной почте задайте `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_SSL` или `EMAIL_USE_TLS`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` и `DEFAULT_FROM_EMAIL`.

### 2. Проверьте Docker Compose

```powershell
docker compose config --quiet
```

Если команда завершается без ошибки, синтаксис Compose корректен. Не публикуйте полный вывод `docker compose config`: он может содержать значения переменных окружения.

### 3. Запустите сайт

```powershell
docker compose up --pull always -d
```

При первом запуске Compose загрузит базовые образы, соберёт `web` и применит Django-миграции. Сервис `web` при старте выполняет последовательно:

1. `python manage.py migrate --noinput`;
2. `python manage.py collectstatic --noinput`;
3. запускает Gunicorn.

Проверьте состояние:

```powershell
docker compose ps
```

Откройте сайт:

- через Nginx: `http://localhost` или `http://localhost:8080`;
- напрямую через Django/Gunicorn: `http://localhost:8000`.

Проверка готовности Django:

```powershell
Invoke-WebRequest -UseBasicParsing http://localhost/healthz/
```

Health endpoint проверяет доступность приложения и соединение с PostgreSQL.

### 4. Запустите VK-бота при необходимости

В Compose бот находится в профиле `vk`, поэтому обычный запуск сайта его не включает. Запускайте отдельно:

```powershell
docker compose --profile vk up --pull always -d bot
```

Перед запуском проверьте, что в `.env` настроены токен сообщества, идентификатор группы и `BOT_API_KEY`. В `SITE_URL` для обращения из контейнера используйте внутреннее имя сервиса, например `http://web:8000`, а не `localhost`.

## Ежедневная работа

### Запустить или обновить сервисы

```powershell
docker compose up --pull always -d
```

С VK-ботом:

```powershell
docker compose --profile vk up --pull always -d
```

### Остановить сервисы

```powershell
docker compose down
```

Остановка не удаляет именованные volumes, поэтому данные PostgreSQL сохраняются.

### Посмотреть состояние и логи

```powershell
docker compose ps
docker compose logs --tail=100 web
docker compose logs --tail=100 db
docker compose logs --tail=100 nginx
```

Для бота:

```powershell
docker compose --profile vk logs --tail=100 bot
```

### Пересобрать приложение после изменения зависимостей

```powershell
docker compose build --no-cache web bot
docker compose up --pull always -d
```

Не запускайте `docker compose down -v`, если не собираетесь удалить данные PostgreSQL, статику, media и данные `cities_light`.

## Импорт расписания

Загрузка расписания доступна через страницу загрузки после авторизации. Импортёр расположен в `schedule_app/services/import_service.py` и поддерживает Excel-форматы `.xlsx`, `.xlsm`, `.xltx`, `.xltm`; для старого `.xls` может потребоваться пакет `xlrd`.

Имя загружаемого файла должно содержать день недели, например `понедельник.xlsx` или `tuesday.xls`. Разбор учитывает строки с классами, номера уроков, предметы, кабинеты, групповые уроки и пропуски.

## Проверки проекта

```powershell
docker compose run --rm --no-deps web python manage.py check
docker compose run --rm --no-deps web python manage.py test
docker compose config --quiet
```

Тесты импортёра находятся в `schedule_app/tests.py`. Добавляйте тесты для новых функций перед выпуском изменений. Перед продакшеном также выполните `python manage.py makemigrations --check` и разберите предупреждения о моделях, для которых отсутствуют миграции.

## Данные и резервное копирование

PostgreSQL хранится в именованном volume `postgres_data`. Чтобы создать SQL-дамп из PowerShell:

```powershell
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > backup.sql
```

Храните резервные копии отдельно от Docker volume и периодически проверяйте восстановление. Никогда не публикуйте дамп: в базе могут быть персональные и зашифрованные данные.









## Что можно улучшить

### Архитектура и поддерживаемость

- Полностью убрать `legacy_views.py`, распределив обработчики по `views/pages.py`, `views/auth.py`, `views/schedule.py`, `views/bot_api.py` и CRM-модулям.
- Перенести остаток логики загрузки и сохранения расписаний в сервисный слой.
- Разделить конфигурацию Django для development и production.
- Вынести секреты из `.env` в Docker secrets или менеджер секретов при развёртывании.

### Надёжность

- Добавить полноценные тесты API бота, регистрации, CRM, шифрования, авторизации и импорта ошибок/краевых случаев.
- Добавить CI: Django checks, тесты, проверка Compose и сборка образа на каждый pull request.
- Настроить ротацию логов, резервные копии PostgreSQL и план восстановления.
- Добавить ограничение повторных запросов и защиту от перебора кодов подтверждения.

### Производительность и эксплуатация

- Проверить индексы PostgreSQL и запросы, особенно для поиска регионов, городов, школ и расписаний.
- Не использовать SQLite для production-функций; текущая Compose-конфигурация рассчитана на PostgreSQL.
- Уточнить политику публикации портов: обычно снаружи оставляют Nginx, а порт `8000` закрывают от внешнего доступа.
- Настроить HTTPS, корректные `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `DEBUG=False` и защитные заголовки для production.
- По мере роста вынести периодическую рассылку VK-уведомлений в очередь задач, например Celery с Redis.

### Безопасность CRM

- Зафиксировать процедуры хранения, резервирования и ротации `CRM_ENCRYPTION_KEY` и `CRM_LOOKUP_KEY`.
- Ограничить доступ к CRM по ролям и регулярно проверять изоляцию данных организаций.
- Не возвращать пользователям подробные внутренние ошибки с персональными данными.





## Полезные команды

```powershell
# Стек сайта
docker compose up --pull always -d

# Сайт вместе с VK-ботом
docker compose --profile vk up --pull always -d

# Состояние контейнеров
docker compose ps

# Логи Django
docker compose logs -f web

# Проверка конфигурации Django
docker compose exec web python manage.py check

# Тесты
docker compose exec web python manage.py test

# Остановка без удаления данных
docker compose down
```
