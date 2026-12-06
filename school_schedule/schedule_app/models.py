"""Модели приложения: школы, профили, расписания, справочники."""

import random
import string
from datetime import timedelta

from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.db import models
from django.db.models.signals import pre_save
from django.dispatch import receiver
from django.utils import timezone

from .crypto_fields import EncryptedCharField, EncryptedTextField, lookup_digest


# ─────────────────────────────────────────────────────────────
# Общие константы
# ─────────────────────────────────────────────────────────────

DAY_CHOICES = [
    ('monday', 'Понедельник'),
    ('tuesday', 'Вторник'),
    ('wednesday', 'Среда'),
    ('thursday', 'Четверг'),
    ('friday', 'Пятница'),
    ('saturday', 'Суббота'),
]

EMAIL_CODE_TTL_SECONDS = 600  # 10 минут


# ─────────────────────────────────────────────────────────────
# Школы и профили
# ─────────────────────────────────────────────────────────────

class School(models.Model):
    """Учебное заведение с привязкой к городу и главному учителю."""

    name = models.CharField(max_length=200, verbose_name='Название школы')
    city = models.ForeignKey(
        'cities_light.City',
        on_delete=models.CASCADE,
        related_name='schools',
        verbose_name='Город',
    )
    address = models.CharField(max_length=255, blank=True, verbose_name='Адрес')
    phone = models.CharField(max_length=20, blank=True, verbose_name='Телефон')
    main_teacher = models.OneToOneField(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='main_teacher_school',
        verbose_name='Главный учитель',
    )

    class Meta:
        verbose_name = 'Школа'
        verbose_name_plural = 'Школы'
        ordering = ['name']

    def __str__(self):
        return f'{self.name} ({self.city.name})'

    @property
    def is_main_teacher_assigned(self) -> bool:
        """Назначен ли главный учитель."""
        return self.main_teacher_id is not None

    def has_main_teacher(self) -> bool:
        """Совместимый проверочный метод для форм и API."""
        return self.main_teacher_id is not None

    def get_main_teacher_name(self) -> str:
        """Человекочитаемое имя главного учителя или строка-заглушка."""
        if not self.main_teacher:
            return 'Не назначен'

        profile = getattr(self.main_teacher, 'profile', None)
        if profile and profile.full_name:
            return profile.full_name

        return self.main_teacher.username


class PasswordChangeCode(models.Model):
    """One-time email verification challenge for password changes."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='password_change_codes')
    code_hash = models.CharField(max_length=128)
    new_password_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    is_used = models.BooleanField(default=False)

    class Meta:
        ordering = ('-created_at',)
        verbose_name = 'Код смены пароля'
        verbose_name_plural = 'Коды смены пароля'

    def is_expired(self, timeout_seconds=600):
        return timezone.now() > self.created_at + timedelta(seconds=timeout_seconds)


class Profile(models.Model):
    """Расширение стандартной модели User."""

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='profile',
        verbose_name='Пользователь',
    )
    full_name = models.CharField(
        max_length=150,
        verbose_name='ФИО',
        help_text='Полное имя пользователя',
    )
    is_verified = models.BooleanField(
        default=False,
        verbose_name='Email подтверждён',
    )

    region = models.ForeignKey(
        'cities_light.Region',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name='Регион',
    )
    city = models.ForeignKey(
        'cities_light.City',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name='Город',
    )
    school = models.ForeignKey(
        School,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='teachers',
        verbose_name='Школа',
    )
    position = models.CharField(
        max_length=100,
        blank=True,
        verbose_name='Должность',
    )
    registration_date = models.DateTimeField(
        auto_now_add=True,
        verbose_name='Дата регистрации',
    )

    class Meta:
        verbose_name = 'Профиль'
        verbose_name_plural = 'Профили'

    def __str__(self):
        return self.full_name or self.user.username

    def is_main_teacher(self) -> bool:
        """Является ли пользователь главным учителем своей школы."""
        return bool(self.school and self.school.main_teacher_id == self.user_id)


# ─────────────────────────────────────────────────────────────
# Подтверждение email
# ─────────────────────────────────────────────────────────────

class EmailVerification(models.Model):
    """Одноразовый код подтверждения email при регистрации."""

    email = models.EmailField(verbose_name='Email')
    code = models.CharField(max_length=6, verbose_name='Код подтверждения')
    user_data = models.JSONField(default=dict, verbose_name='Данные пользователя')
    created_at = models.DateTimeField(auto_now_add=True)
    is_used = models.BooleanField(default=False, verbose_name='Использован')

    class Meta:
        verbose_name = 'Подтверждение email'
        verbose_name_plural = 'Подтверждения email'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.email} — {self.code}'

    @staticmethod
    def generate_code() -> str:
        """Шестизначный цифровой код."""
        return ''.join(random.choices(string.digits, k=6))

    def is_expired(self, timeout_seconds: int = EMAIL_CODE_TTL_SECONDS) -> bool:
        """Истёк ли срок действия кода."""
        return timezone.now() > self.created_at + timedelta(seconds=timeout_seconds)


# ─────────────────────────────────────────────────────────────
# Заявки организаций на регистрацию с премодерацией
# ─────────────────────────────────────────────────────────────

class Organization(models.Model):
    name = EncryptedCharField(max_length=2048, verbose_name='Название организации')
    tax_id = EncryptedCharField(max_length=2048, blank=True, null=True, verbose_name='ИНН')
    tax_id_lookup = models.CharField(max_length=64, blank=True, db_index=True, editable=False)
    email_lookup = models.CharField(max_length=64, blank=True, db_index=True, editable=False)
    contact_name = EncryptedCharField(max_length=2048, verbose_name='Контактное лицо')
    email = EncryptedCharField(max_length=2048, verbose_name='Рабочая почта')
    phone = EncryptedCharField(max_length=2048, blank=True, verbose_name='Телефон')
    owner = models.OneToOneField(
        User, on_delete=models.PROTECT, related_name='owned_organization',
        verbose_name='Владелец аккаунта',
    )
    schools = models.ManyToManyField(
        'School', blank=True, related_name='organizations',
        verbose_name='Школы организации',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Организация'
        verbose_name_plural = 'Организации'
        ordering = ('name',)

    def save(self, *args, **kwargs):
        self.tax_id_lookup = lookup_digest(self.tax_id or '')
        self.email_lookup = lookup_digest(self.email or '')
        if not self.pk:
            self.full_clean(exclude=('tax_id_lookup', 'email_lookup'))
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class OrganizationMember(models.Model):
    ROLE_OWNER = 'owner'
    ROLE_ADMIN = 'admin'
    ROLE_MANAGER = 'manager'
    ROLE_CHOICES = [
        (ROLE_OWNER, 'Владелец'),
        (ROLE_ADMIN, 'Администратор'),
        (ROLE_MANAGER, 'Менеджер'),
    ]
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='members')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='organization_memberships')
    role = models.CharField(max_length=16, choices=ROLE_CHOICES, default=ROLE_MANAGER)
    is_active = models.BooleanField(default=True)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Сотрудник организации'
        verbose_name_plural = 'Сотрудники организации'
        constraints = [models.UniqueConstraint(fields=('organization', 'user'), name='uniq_org_member')]

    def __str__(self):
        return f'{self.user} — {self.organization} ({self.get_role_display()})'


class Contact(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='contacts')
    name = EncryptedCharField(max_length=2048, verbose_name='Имя контакта')
    company = EncryptedCharField(max_length=2048, blank=True, verbose_name='Компания')
    email = EncryptedCharField(max_length=2048, blank=True, verbose_name='Email')
    email_lookup = models.CharField(max_length=64, blank=True, db_index=True, editable=False)
    phone = EncryptedCharField(max_length=2048, blank=True, verbose_name='Телефон')
    position = EncryptedCharField(max_length=2048, blank=True, verbose_name='Должность')
    notes = EncryptedTextField(blank=True, verbose_name='Заметки')
    owner = models.ForeignKey(User, on_delete=models.PROTECT, related_name='crm_contacts')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-updated_at',)
        indexes = [models.Index(fields=('organization', 'updated_at'), name='contact_org_updated_idx')]

    def save(self, *args, **kwargs):
        self.email_lookup = lookup_digest(self.email or '')
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Task(models.Model):
    STATUS_OPEN = 'open'
    STATUS_DONE = 'done'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (STATUS_OPEN, 'Открыта'),
        (STATUS_DONE, 'Выполнена'),
        (STATUS_CANCELLED, 'Отменена'),
    ]
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='tasks')
    title = EncryptedCharField(max_length=2048)
    description = EncryptedTextField(blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_OPEN)
    assigned_to = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='assigned_crm_tasks')
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='created_crm_tasks')
    school = models.ForeignKey('School', null=True, blank=True, on_delete=models.SET_NULL, related_name='crm_tasks')
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ('status', 'due_at', '-created_at')

    def __str__(self):
        return self.title


class Activity(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='activities')
    actor = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name='crm_activities')
    revision = models.PositiveIntegerField(null=True, blank=True, verbose_name='Версия расписания')
    contact = models.ForeignKey(Contact, null=True, blank=True, on_delete=models.SET_NULL, related_name='activities')
    school = models.ForeignKey('School', null=True, blank=True, on_delete=models.SET_NULL, related_name='crm_activities')
    kind = models.CharField(max_length=32)
    summary = EncryptedCharField(max_length=2048)
    details = EncryptedTextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at',)


class OrganizationApplication(models.Model):
    STATUS_PENDING = 'pending'
    STATUS_APPROVED = 'approved'
    STATUS_REJECTED = 'rejected'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'На проверке'),
        (STATUS_APPROVED, 'Одобрена'),
        (STATUS_REJECTED, 'Отклонена'),
    ]

    organization_name = EncryptedCharField(max_length=2048, verbose_name='Организация')
    tax_id = EncryptedCharField(max_length=2048, blank=True, null=True, verbose_name='ИНН')
    tax_id_lookup = models.CharField(max_length=64, blank=True, db_index=True, editable=False)
    email_lookup = models.CharField(max_length=64, blank=True, db_index=True, editable=False)
    contact_name = EncryptedCharField(max_length=2048, verbose_name='Представитель')
    email = EncryptedCharField(max_length=2048, verbose_name='Рабочая почта')
    phone = EncryptedCharField(max_length=2048, blank=True, verbose_name='Телефон')
    username = models.CharField(max_length=150, verbose_name='Логин владельца')
    password_hash = EncryptedCharField(max_length=1024, verbose_name='Хэш пароля')
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING)
    moderation_note = models.TextField(blank=True, verbose_name='Комментарий модератора')
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='reviewed_organization_applications',
    )
    created_user = models.OneToOneField(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='organization_application',
    )
    organization = models.OneToOneField(
        Organization, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='registration_application',
    )

    class Meta:
        verbose_name = 'Заявка организации'
        verbose_name_plural = 'Заявки организаций'
        ordering = ('status', '-submitted_at')

    def save(self, *args, **kwargs):
        self.tax_id_lookup = lookup_digest(self.tax_id or '')
        self.email_lookup = lookup_digest(self.email or '')
        if not self.pk:
            self.full_clean(exclude=('tax_id_lookup', 'email_lookup'))
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.organization_name} — {self.get_status_display()}'


# ─────────────────────────────────────────────────────────────
# Сохранённые расписания
# ─────────────────────────────────────────────────────────────

class SavedSchedule(models.Model):
    """Сохранённое расписание на день для пользователя или анонимной сессии."""

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name='Пользователь',
    )
    school = models.ForeignKey(
        School, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='saved_schedules', verbose_name='Школа',
    )
    session = models.ForeignKey(
        Session,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name='Сессия',
    )
    day = models.CharField(max_length=20, choices=DAY_CHOICES, verbose_name='День недели')
    schedule_data = models.JSONField(verbose_name='Данные расписания')
    revision = models.PositiveIntegerField(default=1, verbose_name='Версия')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Сохранённое расписание'
        verbose_name_plural = 'Сохранённые расписания'
        ordering = ['-updated_at']

    def __str__(self):
        owner = self.user or 'Аноним'
        return f'{self.get_day_display()} — {owner}'


# ─────────────────────────────────────────────────────────────
# Сигналы
# ─────────────────────────────────────────────────────────────

@receiver(pre_save, sender=User)
def sync_profile_full_name(sender, instance: User, **kwargs) -> None:
    """Синхронизирует Profile.full_name при изменении имени/фамилии User."""
    if not instance.pk:
        return

    try:
        old = User.objects.get(pk=instance.pk)
    except User.DoesNotExist:
        return

    name_changed = (
        old.first_name != instance.first_name
        or old.last_name != instance.last_name
    )
    if not name_changed:
        return

    full_name = f'{instance.first_name} {instance.last_name}'.strip()
    profile = getattr(instance, 'profile', None)
    if profile:
        profile.full_name = full_name
        profile.save(update_fields=['full_name'])


# ─────────────────────────────────────────────────────────────
# VK-ученики
# ─────────────────────────────────────────────────────────────

class BotControl(models.Model):
    """Singleton configuration controlling whether the VK bot handles work."""

    enabled = models.BooleanField(
        default=True,
        verbose_name='VK-бот включён',
        help_text='Если выключить, работающий контейнер перестанет обрабатывать сообщения и рассылать уведомления.',
    )
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Обновлено')

    class Meta:
        verbose_name = 'Управление VK-ботом'
        verbose_name_plural = 'Управление VK-ботом'

    def __str__(self):
        return 'VK-бот включён' if self.enabled else 'VK-бот выключен'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Настройку VK-бота нельзя удалить; используйте переключатель.')

    @classmethod
    def is_enabled(cls):
        control = cls.objects.filter(pk=1).only('enabled').first()
        return control.enabled if control else True


class TelegramBotControl(models.Model):
    """Independent singleton switch for the Telegram bot process."""

    enabled = models.BooleanField(
        default=True,
        verbose_name='Telegram-бот включён',
        help_text='Управляет только Telegram-ботом; состояние VK-бота не меняется.',
    )
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Обновлено')

    class Meta:
        verbose_name = 'Управление Telegram-ботом'
        verbose_name_plural = 'Управление Telegram-ботом'

    def __str__(self):
        return 'Telegram-бот включён' if self.enabled else 'Telegram-бот выключен'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Настройку Telegram-бота нельзя удалить; используйте переключатель.')

    @classmethod
    def is_enabled(cls):
        control = cls.objects.filter(pk=1).only('enabled').first()
        return control.enabled if control else True


class TelegramUser(models.Model):
    """Student profile for Telegram; deliberately separate from VkUser."""

    telegram_id = models.BigIntegerField(unique=True, verbose_name='Telegram ID')
    username = models.CharField(max_length=150, blank=True, verbose_name='Telegram username')
    first_name = models.CharField(max_length=150, blank=True, verbose_name='Имя')
    last_name = models.CharField(max_length=150, blank=True, verbose_name='Фамилия')
    region = models.ForeignKey(
        'cities_light.Region', on_delete=models.SET_NULL, null=True, blank=True,
        verbose_name='Регион',
    )
    city = models.ForeignKey(
        'cities_light.City', on_delete=models.SET_NULL, null=True, blank=True,
        verbose_name='Город',
    )
    school = models.ForeignKey(
        School, on_delete=models.SET_NULL, null=True, blank=True,
        verbose_name='Школа',
    )
    class_name = models.CharField(max_length=10, blank=True, verbose_name='Класс')
    notifications_enabled = models.BooleanField(default=True, verbose_name='Уведомления включены')
    show_bell_times = models.BooleanField(default=True, verbose_name='Показывать время уроков')
    strike_past_lessons = models.BooleanField(default=True, verbose_name='Зачёркивать прошедшие уроки')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Ученик (Telegram)'
        verbose_name_plural = 'Ученики (Telegram)'

    def __str__(self):
        return f'Telegram {self.telegram_id}: {self.school or "—"} {self.class_name}'.strip()


class MaxBotControl(models.Model):
    """Independent singleton switch for the MAX bot."""

    enabled = models.BooleanField(default=True, verbose_name='MAX-бот включён')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Обновлено')

    class Meta:
        verbose_name = 'Управление MAX-ботом'
        verbose_name_plural = 'Управление MAX-ботом'

    def __str__(self):
        return 'MAX-бот включён' if self.enabled else 'MAX-бот выключен'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Настройку MAX-бота нельзя удалить; используйте переключатель.')

    @classmethod
    def is_enabled(cls):
        control = cls.objects.filter(pk=1).only('enabled').first()
        return control.enabled if control else True


class MaxUser(models.Model):
    """Student profile for MAX, kept separate from VK and Telegram."""

    max_user_id = models.BigIntegerField(unique=True, verbose_name='MAX user ID')
    username = models.CharField(max_length=150, blank=True, verbose_name='MAX username')
    first_name = models.CharField(max_length=150, blank=True, verbose_name='Имя')
    last_name = models.CharField(max_length=150, blank=True, verbose_name='Фамилия')
    region = models.ForeignKey('cities_light.Region', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Регион')
    city = models.ForeignKey('cities_light.City', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Город')
    school = models.ForeignKey(School, on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Школа')
    class_name = models.CharField(max_length=10, blank=True, verbose_name='Класс')
    notifications_enabled = models.BooleanField(default=True, verbose_name='Уведомления включены')
    show_bell_times = models.BooleanField(default=True, verbose_name='Показывать время уроков')
    strike_past_lessons = models.BooleanField(default=True, verbose_name='Зачёркивать прошедшие уроки')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Ученик (MAX)'
        verbose_name_plural = 'Ученики (MAX)'

    def __str__(self):
        return f'MAX {self.max_user_id}: {self.school or "—"} {self.class_name}'.strip()


class VkUser(models.Model):
    """Профиль ученика в VK-боте."""


    vk_id = models.BigIntegerField(unique=True, verbose_name='VK ID')
    region = models.ForeignKey(
        'cities_light.Region',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name='Регион',
    )
    city = models.ForeignKey(
        'cities_light.City',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name='Город',
    )
    school = models.ForeignKey(
        School,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name='Школа',
    )
    class_name = models.CharField(max_length=10, blank=True, verbose_name='Класс')

    notifications_enabled = models.BooleanField(
        default=True,
        verbose_name='Уведомления включены',
    )
    show_bell_times = models.BooleanField(
        default=True,
        verbose_name='Показывать расписание звонков',
    )
    strike_past_lessons = models.BooleanField(
        default=True,
        verbose_name='Зачёркивать прошедшие уроки',
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Ученик (VK)'
        verbose_name_plural = 'Ученики (VK)'

    def __str__(self):
        school_name = self.school.name if self.school else '—'
        return f'VK {self.vk_id}: {school_name} {self.class_name}'.strip()


# ─────────────────────────────────────────────────────────────
# Изменения расписания (для рассылки)
# ─────────────────────────────────────────────────────────────

class ScheduleChange(models.Model):
    """Запись об изменении расписания для последующей рассылки уведомлений.

    Если `class_name` пуст — изменение касается всех классов школы;
    иначе — только учеников указанного класса.
    """

    CHANGE_CREATED = 'created'
    CHANGE_UPDATED = 'updated'
    CHANGE_DELETED = 'deleted'
    CHANGE_TYPES = [
        (CHANGE_CREATED, 'Добавлено'),
        (CHANGE_UPDATED, 'Изменено'),
        (CHANGE_DELETED, 'Удалено'),
    ]

    school = models.ForeignKey(
        School,
        on_delete=models.CASCADE,
        related_name='changes',
        verbose_name='Школа',
    )
    class_name = models.CharField(
        max_length=10,
        blank=True,
        default='',
        verbose_name='Класс',
        help_text='Пусто — все классы школы',
    )
    day = models.CharField(max_length=20, choices=DAY_CHOICES, verbose_name='День недели')
    change_type = models.CharField(
        max_length=20,
        choices=CHANGE_TYPES,
        default=CHANGE_UPDATED,
        verbose_name='Тип изменения',
    )
    notified = models.BooleanField(default=False, verbose_name='Уведомление VK отправлено')
    notified_telegram = models.BooleanField(default=False, verbose_name='Уведомление Telegram отправлено')
    notified_max = models.BooleanField(default=False, verbose_name='Уведомление MAX отправлено')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Изменение расписания'
        verbose_name_plural = 'Изменения расписания'
        ordering = ['-created_at']

    def __str__(self):
        klass = f' [{self.class_name}]' if self.class_name else ''
        return f'{self.school.name}{klass} — {self.get_day_display()} ({self.get_change_type_display()})'


# ─────────────────────────────────────────────────────────────
# Справочники
# ─────────────────────────────────────────────────────────────

class Subject(models.Model):
    """Справочник учебных предметов."""

    name = models.CharField(
        max_length=100,
        unique=True,
        verbose_name='Название предмета',
    )
    short_name = models.CharField(
        max_length=50,
        blank=True,
        verbose_name='Сокращение',
        help_text='Например: МАТЕМ, РУСС ЯЗ, ФИЗ-РА',
    )
    is_active = models.BooleanField(default=True, verbose_name='Активен')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Предмет'
        verbose_name_plural = 'Предметы'
        ordering = ['name']

    def __str__(self):
        return self.short_name or self.name


class Classroom(models.Model):
    """Справочник кабинетов."""

    ROOM_REGULAR = ''
    ROOM_PRACTICE = 'п'
    ROOM_EXAM = 'э'
    ROOM_BASIC = 'б'
    ROOM_GYM = 'спорт'
    ROOM_POOL = 'бассейн'
    ROOM_TYPES = [
        (ROOM_REGULAR, 'Обычный'),
        (ROOM_PRACTICE, 'Практика'),
        (ROOM_EXAM, 'Экзамен'),
        (ROOM_BASIC, 'Базовый'),
        (ROOM_GYM, 'Спортзал'),
        (ROOM_POOL, 'Бассейн'),
    ]

    number = models.CharField(
        max_length=50,
        unique=True,
        verbose_name='Номер/название кабинета',
        help_text='Например: 12, 24, Спортзал, Бассейн',
    )
    room_type = models.CharField(
        max_length=20,
        choices=ROOM_TYPES,
        blank=True,
        default=ROOM_REGULAR,
        verbose_name='Тип кабинета',
    )
    building = models.CharField(max_length=100, blank=True, verbose_name='Корпус/здание')
    is_active = models.BooleanField(default=True, verbose_name='Активен')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Кабинет'
        verbose_name_plural = 'Кабинеты'
        ordering = ['number']

    def __str__(self):
        if self.room_type:
            return f'{self.number} ({self.get_room_type_display()})'
        return self.number