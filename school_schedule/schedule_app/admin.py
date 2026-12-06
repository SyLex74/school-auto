# schedule_app/admin.py
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User
from django.conf import settings

from .models import (
    Profile, SavedSchedule, EmailVerification,
    School, VkUser, ScheduleChange,
    Subject, Classroom, Organization, OrganizationApplication,
    OrganizationMember, Contact, Task, Activity, BotControl, TelegramBotControl,
    TelegramUser, MaxBotControl, MaxUser,
)


# ==================== INLINE ПРОФИЛЯ В USER ====================

class ProfileInline(admin.StackedInline):
    """Профиль пользователя в админке (встроенный в User)"""
    model = Profile
    can_delete = False
    verbose_name_plural = 'Профиль'
    fields = ('full_name', 'is_verified')
    readonly_fields = ('full_name',)


class CustomUserAdmin(UserAdmin):
    """Расширенная админка для пользователя с профилем"""
    inlines = [ProfileInline]
    list_display = (
        'username', 'email', 'first_name', 'last_name',
        'is_staff', 'is_active', 'get_full_name', 'is_verified',
    )
    list_filter = ('is_staff', 'is_active', 'profile__is_verified')
    search_fields = (
        'username', 'email', 'first_name', 'last_name', 'profile__full_name',
    )

    def get_full_name(self, obj):
        return obj.profile.full_name if hasattr(obj, 'profile') else ''
    get_full_name.short_description = 'ФИО'
    get_full_name.admin_order_field = 'profile__full_name'

    def is_verified(self, obj):
        return obj.profile.is_verified if hasattr(obj, 'profile') else False
    is_verified.boolean = True
    is_verified.short_description = 'Email подтверждён'
    is_verified.admin_order_field = 'profile__is_verified'

    fieldsets = UserAdmin.fieldsets + (
        ('Дополнительная информация', {'fields': ()}),
    )


# ==================== ШКОЛЫ ====================

@admin.register(School)
class SchoolAdmin(admin.ModelAdmin):
    """Админка для школ."""
    list_display = (
        'id', 'name', 'city', 'address', 'phone',
        'main_teacher', 'get_main_teacher_name',
    )
    list_filter = ('city__region', 'city')
    search_fields = ('name', 'address', 'city__name')
    raw_id_fields = ('city',)
    autocomplete_fields = ()

    fieldsets = (
        ('Основное', {
            'fields': ('name', 'city', 'address', 'phone'),
        }),
        ('Управление', {
            'fields': ('main_teacher',),
            'description': 'Главный учитель — тот, кто может загружать расписание для этой школы.',
        }),
    )

    def get_main_teacher_name(self, obj):
        return obj.get_main_teacher_name() if obj.has_main_teacher() else '—'
    get_main_teacher_name.short_description = 'Главный учитель (ФИО)'


# ==================== ПРОФИЛЬ ====================

@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    """Отдельная админка для профилей"""
    list_display = (
        'user', 'full_name', 'school', 'position',
        'is_verified', 'get_email',
    )
    list_filter = ('is_verified', 'school__city__region', 'school')
    search_fields = ('user__username', 'user__email', 'full_name')
    list_editable = ('is_verified',)
    raw_id_fields = ('user', 'region', 'city', 'school')

    def get_email(self, obj):
        return obj.user.email
    get_email.short_description = 'Email'
    get_email.admin_order_field = 'user__email'


# ==================== СОХРАНЁННЫЕ РАСПИСАНИЯ ====================

@admin.register(SavedSchedule)
class SavedScheduleAdmin(admin.ModelAdmin):
    """Админка для сохранённых расписаний"""
    list_display = ('id', 'user', 'session', 'day', 'created_at', 'updated_at')
    list_filter = ('day', 'created_at')
    search_fields = ('user__username', 'session__session_key')
    readonly_fields = ('schedule_data',)
    raw_id_fields = ('user', 'session')
    date_hierarchy = 'created_at'


# ==================== ПОДТВЕРЖДЕНИЕ EMAIL ====================

@admin.register(EmailVerification)
class EmailVerificationAdmin(admin.ModelAdmin):
    """Админка для кодов подтверждения email"""
    list_display = (
        'email', 'code', 'created_at', 'is_used', 'is_expired_display',
    )
    list_filter = ('is_used', 'created_at')
    search_fields = ('email', 'code')
    readonly_fields = ('email', 'code', 'user_data', 'created_at')

    def is_expired_display(self, obj):
        return obj.is_expired(settings.VERIFICATION_CODE_TIMEOUT)
    is_expired_display.boolean = True
    is_expired_display.short_description = 'Истёк'


# ==================== УЧЕНИКИ (VK) ====================

@admin.register(VkUser)
class VkUserAdmin(admin.ModelAdmin):
    """Админка для учеников VK-бота."""
    list_display = (
        'vk_id', 'school', 'class_name',
        'notifications_enabled', 'created_at',
    )
    list_filter = ('notifications_enabled', 'school')
    search_fields = ('vk_id', 'class_name', 'school__name')
    raw_id_fields = ('region', 'city', 'school')
    readonly_fields = ('created_at', 'updated_at')


# ==================== ИЗМЕНЕНИЯ РАСПИСАНИЯ ====================

@admin.register(ScheduleChange)
class ScheduleChangeAdmin(admin.ModelAdmin):
    """Админка для изменений расписания (для уведомлений)."""
    list_display = (
        'id', 'school', 'class_name', 'day',
        'change_type', 'notified', 'notified_telegram', 'notified_max', 'created_at',
    )
    list_filter = ('notified', 'notified_telegram', 'notified_max', 'change_type', 'day', 'school')
    search_fields = ('school__name', 'class_name')
    raw_id_fields = ('school',)
    readonly_fields = ('created_at',)

    actions = ['mark_as_notified', 'mark_as_unnotified']

    @admin.action(description='Отметить как отправленные')
    def mark_as_notified(self, request, queryset):
        updated = queryset.update(notified=True)
        self.message_user(request, f'Отмечено: {updated}')

    @admin.action(description='Отметить как неотправленные')
    def mark_as_unnotified(self, request, queryset):
        updated = queryset.update(notified=False)
        self.message_user(request, f'Отмечено: {updated}')

# ==================== ПРЕДМЕТЫ ====================

@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ('name', 'short_name', 'is_active', 'created_at')
    list_filter = ('is_active',)
    search_fields = ('name', 'short_name')
    list_editable = ('short_name', 'is_active')
    ordering = ('name',)
    


# ==================== КАБИНЕТЫ ====================

@admin.register(Classroom)
class ClassroomAdmin(admin.ModelAdmin):
    list_display = ('number', 'room_type', 'building', 'is_active', 'created_at')
    list_filter = ('is_active', 'room_type', 'building')
    search_fields = ('number', 'building')
    list_editable = ('room_type', 'building', 'is_active')
    ordering = ('number',)
    
# ==================== CRM ====================

@admin.register(OrganizationMember)
class OrganizationMemberAdmin(admin.ModelAdmin):
    list_display = ('organization', 'user', 'role', 'is_active', 'joined_at')
    list_filter = ('role', 'is_active', 'organization')
    search_fields = ('organization__name', 'user__username')


@admin.register(Contact)
class ContactAdmin(admin.ModelAdmin):
    list_display = ('name', 'company', 'organization', 'owner', 'updated_at')
    list_filter = ('organization',)
    search_fields = ('owner__username',)
    readonly_fields = ('email_lookup', 'created_at', 'updated_at')


@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = ('title', 'organization', 'status', 'assigned_to', 'due_at')
    list_filter = ('organization', 'status')
    search_fields = ('created_by__username', 'assigned_to__username')


@admin.register(Activity)
class ActivityAdmin(admin.ModelAdmin):
    list_display = ('organization', 'kind', 'summary', 'actor', 'created_at')
    list_filter = ('organization', 'kind')
    search_fields = ('actor__username',)
    readonly_fields = ('organization', 'actor', 'kind', 'summary', 'details', 'school', 'revision', 'created_at')


# ==================== ЗАЯВКИ ОРГАНИЗАЦИЙ ====================

@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ('name', 'tax_id', 'contact_name', 'email', 'phone', 'owner', 'created_at')
    search_fields = ('owner__username',)
    filter_horizontal = ('schools',)
    readonly_fields = ('tax_id_lookup', 'email_lookup', 'created_at')
    fieldsets = (
        ('Организация', {'fields': ('name', 'tax_id', 'contact_name', 'email', 'phone', 'owner', 'schools')}),
        ('Поисковые дайджесты', {'fields': ('tax_id_lookup', 'email_lookup')}),
    )


@admin.register(OrganizationApplication)
class OrganizationApplicationAdmin(admin.ModelAdmin):
    list_display = ('organization_name', 'tax_id', 'contact_name', 'email', 'username', 'status', 'submitted_at')
    list_filter = ('status', 'submitted_at')
    search_fields = ('username',)
    readonly_fields = ('password_hash', 'tax_id_lookup', 'email_lookup', 'submitted_at', 'reviewed_at', 'reviewed_by', 'created_user')
    actions = ('approve_applications', 'reject_applications')

    @admin.action(description='Одобрить выбранные заявки и создать аккаунты')
    def approve_applications(self, request, queryset):
        from django.contrib import messages
        from django.db import transaction
        from django.utils import timezone

        approved = 0
        for application in queryset.filter(status=OrganizationApplication.STATUS_PENDING):
            try:
                with transaction.atomic():
                    user = User.objects.create_user(
                        username=application.username,
                        email=application.email,
                        password=None,
                        first_name=application.contact_name[:150],
                    )
                    from django.contrib.auth.hashers import identify_hasher
                    from django.contrib.auth.password_validation import validate_password

                    try:
                        identify_hasher(application.password_hash)
                        user.password = application.password_hash
                    except ValueError:
                        validate_password(application.password_hash, user=user)
                        user.set_password(application.password_hash)
                    user.save(update_fields=['password'])
                    Profile.objects.create(
                        user=user,
                        full_name=application.contact_name,
                        is_verified=True,
                    )
                    organization = Organization.objects.create(
                        name=application.organization_name,
                        tax_id=application.tax_id,
                        contact_name=application.contact_name,
                        email=application.email,
                        phone=application.phone,
                        owner=user,
                    )
                    OrganizationMember.objects.create(
                        organization=organization,
                        user=user,
                        role=OrganizationMember.ROLE_OWNER,
                    )
                    application.status = OrganizationApplication.STATUS_APPROVED
                    application.organization = organization
                    application.created_user = user
                    application.reviewed_by = request.user
                    application.reviewed_at = timezone.now()
                    application.moderation_note = ''
                    application.save(update_fields=(
                        'status', 'organization', 'created_user', 'reviewed_by',
                        'reviewed_at', 'moderation_note',
                    ))
                    approved += 1
            except Exception as exc:
                self.message_user(
                    request,
                    f'Не удалось одобрить «{application.organization_name}»: {exc}',
                    level=messages.ERROR,
                )
        if approved:
            self.message_user(request, f'Одобрено заявок: {approved}', level=messages.SUCCESS)

    @admin.action(description='Отклонить выбранные заявки')
    def reject_applications(self, request, queryset):
        from django.utils import timezone
        updated = queryset.filter(status=OrganizationApplication.STATUS_PENDING).update(
            status=OrganizationApplication.STATUS_REJECTED,
            reviewed_by=request.user,
            reviewed_at=timezone.now(),
        )
        self.message_user(request, f'Отклонено заявок: {updated}')


@admin.register(BotControl)
class BotControlAdmin(admin.ModelAdmin):
    """Persistent on/off switch for the running VK bot process."""
    list_display = ('__str__', 'enabled', 'updated_at')
    list_editable = ('enabled',)
    readonly_fields = ('updated_at',)
    fields = ('enabled', 'updated_at')

    def has_add_permission(self, request):
        return not BotControl.objects.filter(pk=1).exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        obj.pk = 1
        super().save_model(request, obj, form, change)


@admin.register(TelegramBotControl)
class TelegramBotControlAdmin(admin.ModelAdmin):
    """Independent on/off switch for the Telegram bot."""
    list_display = ('__str__', 'enabled', 'updated_at')
    list_editable = ('enabled',)
    readonly_fields = ('updated_at',)
    fields = ('enabled', 'updated_at')

    def has_add_permission(self, request):
        return not TelegramBotControl.objects.filter(pk=1).exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        obj.pk = 1
        super().save_model(request, obj, form, change)


@admin.register(MaxBotControl)
class MaxBotControlAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'enabled', 'updated_at')
    list_editable = ('enabled',)
    readonly_fields = ('updated_at',)
    fields = ('enabled', 'updated_at')

    def has_add_permission(self, request):
        return not MaxBotControl.objects.filter(pk=1).exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        obj.pk = 1
        super().save_model(request, obj, form, change)


@admin.register(MaxUser)
class MaxUserAdmin(admin.ModelAdmin):
    list_display = ('max_user_id', 'username', 'school', 'class_name', 'notifications_enabled', 'updated_at')
    list_filter = ('notifications_enabled', 'school')
    search_fields = ('max_user_id', 'username', 'first_name', 'last_name', 'school__name', 'class_name')
    raw_id_fields = ('region', 'city', 'school')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(TelegramUser)
class TelegramUserAdmin(admin.ModelAdmin):
    list_display = ('telegram_id', 'username', 'school', 'class_name', 'notifications_enabled', 'updated_at')
    list_filter = ('notifications_enabled', 'school')
    search_fields = ('telegram_id', 'username', 'first_name', 'last_name', 'school__name', 'class_name')
    raw_id_fields = ('region', 'city', 'school')
    readonly_fields = ('created_at', 'updated_at')


# ==================== USER С ПРОФИЛЕМ ====================

admin.site.unregister(User)
admin.site.register(User, CustomUserAdmin)