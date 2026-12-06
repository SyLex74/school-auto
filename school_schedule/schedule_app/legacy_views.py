# schedule_app/views.py
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.db import connection, transaction
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.contrib.sessions.models import Session
from django.contrib import messages
from django.core.mail import send_mail
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from django.contrib.auth.models import User
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.db import IntegrityError
from django.db.models import Q

import json
import logging
import secrets
import time
import hmac

from cities_light.models import Region, City
from .forms import (
    RegistrationForm, LoginForm, ProfileEditForm,
    CustomPasswordChangeForm, VerificationCodeForm,
    russian_name,
)
from .crm_forms import OrganizationApplicationForm
from .models import (
    Profile, School, SavedSchedule, EmailVerification, PasswordChangeCode, ScheduleChange, VkUser,
    OrganizationApplication, BotControl, TelegramBotControl, TelegramUser,
    MaxBotControl, MaxUser,
)

logger = logging.getLogger(__name__)


def healthz(request):
    """Lightweight readiness endpoint for Docker and reverse proxies."""
    try:
        connection.ensure_connection()
    except Exception:
        return JsonResponse({'status': 'unhealthy'}, status=503)
    return JsonResponse({'status': 'ok'})


# ==================== ХЕЛПЕРЫ УВЕДОМЛЕНИЙ ====================

def _log_schedule_change(user, day, change_type, class_name=''):
    """Создаёт ScheduleChange для школы пользователя.

    class_name — конкретный класс. Пусто — все классы школы.
    Дедупликация: одинаковые неотправленные записи за 5 минут не дублируются.
    """
    profile = getattr(user, 'profile', None)
    if not profile or not profile.school_id:
        return

    threshold = timezone.now() - timezone.timedelta(minutes=5)
    already = ScheduleChange.objects.filter(
        school=profile.school,
        class_name=class_name or '',
        day=day,
        change_type=change_type,
        notified=False,
        created_at__gte=threshold,
    ).exists()
    if already:
        return

    ScheduleChange.objects.create(
        school=profile.school,
        class_name=class_name or '',
        day=day,
        change_type=change_type,
    )


def _invalidate_school_cache(user):
    profile = getattr(user, 'profile', None)
    if profile and profile.school_id:
        cache.delete(f'schedule_school_{profile.school_id}')


def _diff_changed_classes(old_data, new_data):
    """Список классов, чьё расписание изменилось."""
    def index_by_class(data):
        result = {}
        for cls in (data or []):
            name = (cls.get('name') or '').strip().upper()
            if name:
                result[name] = cls.get('lessons') or []
        return result

    def norm(lessons):
        out = []
        for lesson in lessons:
            subj = (lesson.get('subject') or '').strip()
            if not subj or subj == '--|--':
                out.append(None)
                continue
            cabs = tuple(sorted(
                (c.get('classroom') or '').strip()
                for c in (lesson.get('classrooms') or [])
                if c.get('classroom')
            ))
            out.append((subj, cabs))
        return out

    old_map = index_by_class(old_data)
    new_map = index_by_class(new_data)

    changed = set()
    for name in set(old_map) | set(new_map):
        if norm(old_map.get(name, [])) != norm(new_map.get(name, [])):
            changed.add(name)

    return sorted(changed)


def _class_names_from_data(data):
    return [
        (cls.get('name') or '').strip().upper()
        for cls in (data or [])
        if (cls.get('name') or '').strip()
    ]


from .services.import_service import (
    day_from_filename,
    read_excel_rows,
    parse_schedule_rows,
)

from .services.schedule_service import (
    class_names_from_data,
    diff_changed_classes,
    invalidate_school_cache,
    log_schedule_change,
)


def _log_schedule_change(*args, **kwargs):
    return log_schedule_change(*args, **kwargs)


def _invalidate_school_cache(*args, **kwargs):
    return invalidate_school_cache(*args, **kwargs)


def _diff_changed_classes(*args, **kwargs):
    return diff_changed_classes(*args, **kwargs)


def _class_names_from_data(*args, **kwargs):
    return class_names_from_data(*args, **kwargs)


def _crm_membership(user):
    from .crm_access import get_membership
    return get_membership(user)


def _crm_school_queryset(user):
    from .crm_access import organization_schools
    membership = _crm_membership(user)
    if not membership:
        return None, School.objects.none()
    return membership, organization_schools(membership.organization)


def _log_crm_activity(user, kind, summary, school=None, revision=None):
    from .models import Activity
    membership = _crm_membership(user)
    if membership:
        Activity.objects.create(
            organization=membership.organization,
            actor=user,
            school=school,
            kind=kind,
            summary=summary,
            revision=revision,
        )


# ==================== ВАЛИДАЦИЯ ИМЕНИ ФАЙЛА ====================

def index(request):
    return render(request, 'index.html')


def choice_view(request):
    return render(request, 'choice.html')


def schedule_view(request):
    membership, schools = _crm_school_queryset(request.user) if request.user.is_authenticated else (None, School.objects.none())
    if membership:
        from .crm_access import require_permission
        require_permission(membership, 'manage_schedule')
        school_id = request.GET.get('school_id')
        if not school_id:
            if schools.count() == 1:
                school_id = str(schools.first().pk)
            else:
                return render(request, 'crm/schools.html', {
                    'organization': membership.organization,
                    'membership': membership,
                    'schools': schools,
                    'select_for_schedule': True,
                })
        school = get_object_or_404(schools, pk=school_id)
        return render(request, 'schedule.html', {
            'crm_org_mode': True,
            'crm_schools': schools,
            'selected_school': school,
        })
    return render(request, 'schedule.html')


def auto_schedule_view(request):
    membership, schools = _crm_school_queryset(request.user) if request.user.is_authenticated else (None, School.objects.none())
    if membership:
        from .crm_access import require_permission
        require_permission(membership, 'manage_schedule')
        school_id = request.GET.get('school_id')
        if not school_id:
            if schools.count() == 1:
                school_id = str(schools.first().pk)
            else:
                return render(request, 'crm/schools.html', {
                    'organization': membership.organization,
                    'membership': membership,
                    'schools': schools,
                    'select_for_schedule': True,
                })
        school = get_object_or_404(schools, pk=school_id)
        return render(request, 'auto_schedule.html', {
            'crm_org_mode': True,
            'crm_schools': schools,
            'selected_school': school,
        })
    return render(request, 'auto_schedule.html')


def upload_schedule_view(request):
    if request.user.is_authenticated:
        membership, schools = _crm_school_queryset(request.user)
        if membership:
            from .crm_access import require_permission
            require_permission(membership, 'manage_schedule')
            if not schools.exists():
                return render(request, 'upload_schedule.html', {
                    'crm_schools': schools,
                    'crm_org_mode': True,
                    'crm_error': 'К организации не привязана школа. Обратитесь к администратору.',
                }, status=403)
            return render(request, 'upload_schedule.html', {
                'crm_schools': schools,
                'crm_org_mode': True,
            })
    return render(request, 'upload_schedule.html')


# ==================== ЗАГРУЗКА EXCEL ====================

def process_upload(request):
    if request.method != 'POST' or not request.FILES.get('excel_file'):
        return JsonResponse({'error': 'Файл не передан'}, status=400)

    if not request.user.is_authenticated:
        return JsonResponse(
            {'error': 'Только авторизованные пользователи могут загружать расписания'},
            status=403,
        )

    membership, crm_schools = _crm_school_queryset(request.user)
    if membership:
        from .crm_access import require_permission
        require_permission(membership, 'manage_schedule')
        school_id = request.POST.get('school_id')
        school = get_object_or_404(crm_schools, pk=school_id) if school_id else None
        if school is None:
            return JsonResponse({'error': 'Выберите школу организации.'}, status=400)
        if not crm_schools.filter(pk=school.pk).exists():
            return JsonResponse({'error': 'Нет доступа к выбранной школе.'}, status=403)
    else:
        school = getattr(getattr(request.user, 'profile', None), 'school', None)

    uploaded_file = request.FILES['excel_file']

    # Проверка имени файла
    file_day = day_from_filename(uploaded_file.name)
    if not file_day:
        return JsonResponse({
            'error': 'Имя файла должно соответствовать дню недели: '
                     'понедельник, вторник, среда, четверг, пятница, суббота '
                     '(или на английском: monday, tuesday, wednesday, '
                     'thursday, friday, saturday). '
                     f'Получено: "{uploaded_file.name}".'
        }, status=400)

    # Чтение файла
    try:
        rows = read_excel_rows(uploaded_file)
    except ValueError as e:
        return JsonResponse({'error': str(e)}, status=400)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JsonResponse({'error': f'Не удалось прочитать файл: {e}'}, status=400)

    if len(rows) < 3:
        return JsonResponse({'error': 'Файл не содержит достаточно строк'}, status=400)

    # Парсинг
    try:
        parsed = parse_schedule_rows(rows)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JsonResponse({'error': f'Ошибка разбора расписания: {e}'}, status=500)

    if not parsed:
        return JsonResponse({
            'error': 'Не удалось найти расписание. Проверьте, что в файле есть '
                     'строка с классами и строки с уроками.'
        }, status=400)

    # Принудительно приводим день к file_day
    if len(parsed) == 1:
        only_key = next(iter(parsed))
        if only_key != file_day:
            parsed[file_day] = parsed.pop(only_key)
    elif len(parsed) > 1:
        merged = {}
        for day_key, schedule_data in parsed.items():
            for cls in schedule_data:
                name = cls['name']
                if name in merged:
                    if len(cls['lessons']) > len(merged[name]['lessons']):
                        merged[name] = cls
                else:
                    merged[name] = cls
        parsed = {file_day: list(merged.values())}

    # Сохранение
    all_changed_classes = set()
    days_updated = []
    summary = {}
    day_key = None

    for day_key, schedule_data in parsed.items():
        if not schedule_data:
            continue

        lookup = {'school': school, 'day': day_key} if membership else {'user': request.user, 'school': school, 'day': day_key}
        old = SavedSchedule.objects.filter(**lookup).order_by('-updated_at').first()
        old_data = old.schedule_data if old else None
        revision = (old.revision + 1) if old and school else 1

        SavedSchedule.objects.update_or_create(
            **lookup,
            defaults={'user': request.user, 'school': school, 'schedule_data': schedule_data, 'revision': revision},
        )

        if old_data:
            changed_classes = _diff_changed_classes(old_data, schedule_data)
        else:
            changed_classes = _class_names_from_data(schedule_data)

        all_changed_classes.update(changed_classes)
        days_updated.append(day_key)
        summary[day_key] = {
            'classes': [c['name'] for c in schedule_data],
            'changed': changed_classes,
        }

        if membership and school:
            for cn in changed_classes:
                ScheduleChange.objects.create(
                    school=school,
                    class_name=cn,
                    day=day_key,
                    change_type='created' if old_data is None else 'updated',
                )
        else:
            for cn in changed_classes:
                _log_schedule_change(
                    request.user, day_key,
                    'created' if old_data is None else 'updated',
                    class_name=cn,
                )

    _invalidate_school_cache(request.user)
    if membership and school:
        _log_crm_activity(request.user, 'schedule_uploaded', 'Загружено или обновлено расписание', school=school, revision=revision)

    return JsonResponse({
        'status': 'ok',
        'message': f'Расписание на {day_key} загружено',
        'days': days_updated,
        'changed_classes': sorted(all_changed_classes),
        'summary': summary,
    })


# ==================== АУТЕНТИФИКАЦИЯ ====================

def auth_view(request):
    if request.user.is_authenticated:
        return redirect('schedule_app:profile')

    login_form = LoginForm()
    organization_form = OrganizationApplicationForm()
    register_form = RegistrationForm()
    active_tab = 'login'
    registration_kind = 'organization'

    if request.method == 'POST':
        form_type = request.POST.get('form_type')
        if form_type in ('login', 'register'):
            active_tab = form_type
        if form_type == 'register':
            registration_kind = request.POST.get('registration_kind', 'organization')

        if form_type == 'login':
            form = LoginForm(request, data=request.POST)
            if form.is_valid():
                user = form.get_user()
                if hasattr(user, 'profile') and not user.profile.is_verified:
                    messages.error(request, 'Подтвердите email перед входом.')
                    return redirect('schedule_app:auth')
                login(request, user)
                messages.success(request, 'Добро пожаловать!')
                return redirect('schedule_app:profile')
            login_form = form

        elif form_type == 'register' and registration_kind == 'user':
            register_form = RegistrationForm(request.POST)
            if register_form.is_valid():
                registration_data = register_form.get_registration_data()
                verification_code = EmailVerification.generate_code()
                try:
                    send_verification_email(
                        registration_data['email'],
                        verification_code,
                        registration_data['full_name'],
                    )
                except (smtplib.SMTPException, OSError):
                    logger.exception('Registration verification email could not be sent')
                    messages.error(
                        request,
                        'Не удалось отправить письмо с кодом. Проверьте настройки почты или попробуйте позже.',
                    )
                else:
                    EmailVerification.objects.create(
                        email=registration_data['email'],
                        code=verification_code,
                        user_data=registration_data,
                    )
                    request.session['pending_verification_email'] = registration_data['email']
                    messages.success(request, 'Код подтверждения отправлен на почту.')
                    return redirect('schedule_app:verify_email')

        elif form_type == 'register' and registration_kind == 'organization':
            organization_form = OrganizationApplicationForm(request.POST)
            if organization_form.is_valid():
                application = organization_form.save(commit=False)
                application.password_hash = make_password(
                    organization_form.cleaned_data['password']
                )
                try:
                    with transaction.atomic():
                        application.save()
                except IntegrityError:
                    messages.error(request, 'Заявка с такими данными уже существует. Проверьте ИНН, почту и логин.')
                else:
                    messages.success(
                        request,
                        'Заявка организации отправлена на премодерацию. Войти можно будет после одобрения.',
                    )
                    return redirect('/auth/#register')
        else:
            messages.error(request, 'Неизвестный тип формы.')

    return render(request, 'auth.html', {
        'login_form': login_form,
        'organization_form': organization_form,
        'register_form': register_form,
        'registration_kind': registration_kind,
        'active_tab': active_tab,
    })


def send_verification_email(email, code, full_name):
    subject = 'Подтверждение регистрации - ШкольноеРасписание'
    html_message = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="UTF-8"></head>
    <body style="font-family: Arial, sans-serif; background: #f5f7fa; padding: 20px;">
        <div style="max-width: 500px; margin: 0 auto; background: #fff; border-radius: 16px; padding: 30px;">
            <h2 style="color: #0b3b5c; text-align: center;">ШкольноеРасписание</h2>
            <p>Здравствуйте, <strong>{full_name}</strong>!</p>
            <p>Для завершения регистрации введите код:</p>
            <div style="font-size: 36px; font-weight: bold; text-align: center; padding: 20px;
                        background: #f0f7ff; border-radius: 12px; letter-spacing: 5px; color: #0b3b5c;">
                {code}
            </div>
            <p>Код действителен в течение 10 минут.</p>
        </div>
    </body>
    </html>
    """
    plain_message = f'Здравствуйте, {full_name}!\n\nКод подтверждения: {code}\n\nКод действителен 10 минут.'

    send_mail(
        subject,
        plain_message,
        getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@school-schedule.ru'),
        [email],
        fail_silently=False,
        html_message=html_message,
    )


@transaction.atomic
def verify_email_view(request):
    email = request.session.get('pending_verification_email')

    if not email:
        messages.error(request, 'Сессия истекла. Зарегистрируйтесь заново.')
        return redirect('schedule_app:auth')

    try:
        verification = EmailVerification.objects.filter(
            email=email, is_used=False
        ).latest('created_at')
    except EmailVerification.DoesNotExist:
        messages.error(request, 'Код не найден. Зарегистрируйтесь заново.')
        return redirect('schedule_app:auth')

    timeout = getattr(settings, 'VERIFICATION_CODE_TIMEOUT', 600)
    if verification.is_expired(timeout):
        verification.delete()
        messages.error(request, 'Срок действия кода истёк. Зарегистрируйтесь заново.')
        return redirect('schedule_app:auth')

    if request.method == 'POST':
        form = VerificationCodeForm(request.POST)
        if form.is_valid() and form.cleaned_data['code'] == verification.code:
            user_data = verification.user_data

            user = User.objects.create_user(
                username=user_data['username'],
                email=user_data['email'],
                password=user_data['password'],
            )

            full_name = user_data['full_name']
            parts = full_name.split()
            if len(parts) >= 2:
                user.last_name = parts[0]
                user.first_name = parts[1]
            user.save()

            region = None
            city = None
            school = None

            if user_data.get('region_id'):
                try:
                    region = Region.objects.get(id=user_data['region_id'])
                except Region.DoesNotExist:
                    pass
            if user_data.get('city_id'):
                try:
                    city = City.objects.get(id=user_data['city_id'])
                except City.DoesNotExist:
                    pass
            if user_data.get('school_id'):
                try:
                    school = School.objects.get(id=user_data['school_id'])
                except School.DoesNotExist:
                    pass
            elif city and user_data.get('school_name'):
                school, _ = School.objects.get_or_create(
                    city=city,
                    name=user_data['school_name'].strip(),
                )

            if school and not school.has_main_teacher():
                school.main_teacher = user
                school.save()

            Profile.objects.create(
                user=user,
                full_name=full_name,
                region=region,
                city=city,
                school=school,
                position=user_data.get('position', ''),
                is_verified=True,
            )

            verification.is_used = True
            verification.save()
            del request.session['pending_verification_email']

            login(request, user)
            messages.success(request, 'Регистрация завершена! Добро пожаловать!')
            return redirect('schedule_app:profile')
        else:
            messages.error(request, 'Неверный код. Попробуйте снова.')
            form = VerificationCodeForm()
    else:
        form = VerificationCodeForm()

    expiration_time = verification.created_at + timezone.timedelta(seconds=timeout)
    expires_in = int((expiration_time - timezone.now()).total_seconds())

    return render(request, 'verify_email.html', {
        'form': form,
        'email': email,
        'expires_in': expires_in,
    })


def resend_verification_code(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Метод не разрешён'}, status=405)

    email = request.session.get('pending_verification_email')
    if not email:
        return JsonResponse({'error': 'Сессия истекла'}, status=400)

    try:
        old = EmailVerification.objects.filter(email=email).order_by('-created_at').first()
        user_data = old.user_data if old else {}
        full_name = user_data.get('full_name', 'Пользователь')

        EmailVerification.objects.filter(email=email, is_used=False).delete()

        new_code = EmailVerification.generate_code()
        EmailVerification.objects.create(email=email, code=new_code, user_data=user_data)

        send_verification_email(email, new_code, full_name)
        return JsonResponse({'status': 'ok', 'message': 'Новый код отправлен'})
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


def logout_view(request):
    logout(request)
    messages.info(request, 'Вы вышли из системы.')
    return redirect('schedule_app:index')


# ==================== ПРОФИЛЬ ====================

@login_required
def bot_management_view(request):
    if not request.user.is_staff:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied

    bot_controls = (
        ('vk', 'VK', BotControl),
        ('telegram', 'Telegram', TelegramBotControl),
        ('max', 'MAX', MaxBotControl),
    )
    if request.method == 'POST':
        for key, label, model in bot_controls:
            value = request.POST.get(f'{key}_enabled')
            if value not in ('on', 'off'):
                continue
            control, _ = model.objects.get_or_create(pk=1, defaults={'enabled': True})
            control.enabled = value == 'on'
            control.save(update_fields=['enabled', 'updated_at'])
        messages.success(request, '????????? ????? ?????????.')
        return redirect('schedule_app:bot_management')

    statuses = [
        {'key': key, 'label': label, 'enabled': model.is_enabled()}
        for key, label, model in bot_controls
    ]
    return render(request, 'bot_management.html', {'bot_statuses': statuses})


@login_required
def profile_view(request):
    membership = _crm_membership(request.user)
    if membership:
        schedules = SavedSchedule.objects.filter(
            school__organizations=membership.organization,
        ).select_related('school').order_by('day', 'school__name')
    else:
        schedules = SavedSchedule.objects.filter(user=request.user).select_related('school').order_by('day')

    can_delete_org_schedules = bool(
        membership and membership.role in ('owner', 'admin')
    )

    schedules_list = [{
        'id': s.id,
        'day': s.day,
        'day_display': s.get_day_display(),
        'schedule_data': s.schedule_data,
        'created_at': s.created_at.isoformat(),
        'updated_at': s.updated_at.isoformat(),
        'school_id': s.school_id,
        'school_name': s.school.name if s.school_id else '',
        'revision': s.revision,
    } for s in schedules]

    return render(request, 'profile.html', {
        'schedules': schedules,
        'schedules_json': json.dumps(schedules_list, ensure_ascii=False),
        'organization_schedule_view': bool(membership),
        'can_delete_org_schedules': can_delete_org_schedules,
    })


@login_required
def profile_edit_view(request):
    user = request.user
    profile, _ = Profile.objects.get_or_create(
        user=user,
        defaults={'full_name': f'{user.first_name} {user.last_name}'.strip() or user.username},
    )
    form = ProfileEditForm(request.POST or None, instance=user)
    if request.method == 'POST' and form.is_valid():
        region_id = request.POST.get('region')
        city_id = request.POST.get('city')
        school_id = request.POST.get('school')
        profile.region = Region.objects.filter(pk=region_id).first() if region_id else None
        profile.city = City.objects.filter(pk=city_id).first() if city_id else None
        profile.school = School.objects.filter(pk=school_id).first() if school_id else None
        profile.position = request.POST.get('position', '').strip()
        user = form.save()
        profile.full_name = f'{user.first_name} {user.last_name}'.strip()
        profile.save()
        messages.success(request, 'Профиль обновлён!')
        return redirect('schedule_app:profile')

    regions = [
        {'id': r.id, 'name': russian_name(r)}
        for r in Region.objects.filter(country__code2='RU').order_by('name')
    ]
    current_region, current_city, current_school = profile.region, profile.city, profile.school
    cities = [
        {'id': c.id, 'name': russian_name(c)}
        for c in City.objects.filter(region=current_region, country__code2='RU').order_by('name')
    ] if current_region else []
    schools = [
        {'id': school.id, 'name': school.name}
        for school in School.objects.filter(city=current_city).order_by('name')
    ] if current_city else []
    return render(request, 'profile_edit.html', {
        'form': form, 'regions': regions, 'cities': cities, 'schools': schools,
        'current_region': current_region, 'current_city': current_city,
        'current_school': current_school, 'password_change_email': user.email,
    })


@login_required
@require_http_methods(['POST'])
def request_password_change_code(request):
    data = _parse_json(request)
    if data is None:
        return JsonResponse({'ok': False, 'error': 'Некорректный запрос.'}, status=400)
    user = request.user
    password_form = CustomPasswordChangeForm(user=user, data={
        'old_password': data.get('current_password', ''),
        'new_password1': data.get('new_password1', ''),
        'new_password2': data.get('new_password2', ''),
    })
    if not password_form.is_valid():
        error = next(iter(password_form.errors.values()))[0]
        return JsonResponse({'ok': False, 'error': str(error)}, status=400)
    if not user.email:
        return JsonResponse({'ok': False, 'error': 'У аккаунта не указана электронная почта.'}, status=400)

    now = timezone.now()
    recent = PasswordChangeCode.objects.filter(user=user, created_at__gt=now - timezone.timedelta(seconds=60)).exists()
    if recent:
        return JsonResponse({'ok': False, 'error': 'Подожди\u0442е минуту перед новым запросом кода.'}, status=429)

    code = f'{secrets.randbelow(1_000_000):06d}'
    PasswordChangeCode.objects.filter(user=user, is_used=False).update(is_used=True)
    challenge = PasswordChangeCode.objects.create(
        user=user,
        code_hash=make_password(code),
        new_password_hash=make_password(password_form.cleaned_data['new_password1']),
    )
    try:
        send_mail(
            'Подтверждение смены пароля',
            f'Код подтверждения смены пароля: {code}. Код действует 10 минут.',
            getattr(settings, 'DEFAULT_FROM_EMAIL', None),
            [user.email], fail_silently=False,
        )
    except Exception:
        logger.exception('Password verification email could not be sent for user %s', user.pk)
        challenge.is_used = True
        challenge.save(update_fields=['is_used'])
        return JsonResponse({'ok': False, 'error': 'Не удалось отправить код. Попробуйте позже.'}, status=503)
    return JsonResponse({'ok': True, 'email': user.email})


@login_required
@require_http_methods(['POST'])
def confirm_password_change_code(request):
    data = _parse_json(request)
    code = str((data or {}).get('code', '')).strip()
    if not code.isdigit() or len(code) != 6:
        return JsonResponse({'ok': False, 'error': 'Введите шестизначный код из письма.'}, status=400)
    with transaction.atomic():
        challenge = (PasswordChangeCode.objects.select_for_update()
                     .filter(user=request.user, is_used=False).order_by('-created_at').first())
        if not challenge:
            return JsonResponse({'ok': False, 'error': 'Сначала запросите код подтверждения.'}, status=400)
        if challenge.is_expired(getattr(settings, 'VERIFICATION_CODE_TIMEOUT', 600)):
            challenge.is_used = True
            challenge.save(update_fields=['is_used'])
            return JsonResponse({'ok': False, 'error': 'Срок действия кода истёк. Запросите новый.'}, status=400)
        if challenge.attempts >= 5:
            challenge.is_used = True
            challenge.save(update_fields=['is_used'])
            return JsonResponse({'ok': False, 'error': 'Превышено число попыток. Запросите новый код.'}, status=429)
        if not check_password(code, challenge.code_hash):
            challenge.attempts += 1
            challenge.save(update_fields=['attempts'])
            return JsonResponse({'ok': False, 'error': 'Код неверный. Проверьте письмо и попробуйте ещё раз.'}, status=400)
        user = request.user
        user.password = challenge.new_password_hash
        user.save(update_fields=['password'])
        challenge.is_used = True
        challenge.save(update_fields=['is_used'])
        PasswordChangeCode.objects.filter(user=user, is_used=False).exclude(pk=challenge.pk).update(is_used=True)
    from django.contrib.auth import update_session_auth_hash
    update_session_auth_hash(request, user)
    return JsonResponse({'ok': True, 'message': 'Пароль успешно изменён.'})

@require_http_methods(['POST'])
def save_schedule(request):
    try:
        data = json.loads(request.body)
        day = data.get('day')
        schedule_data = data.get('schedule')

        if not day or schedule_data is None:
            return JsonResponse({'error': 'Не указан день или данные'}, status=400)

        if request.user.is_authenticated:
            membership, schools = _crm_school_queryset(request.user)
            if membership:
                from .crm_access import require_permission
                require_permission(membership, 'manage_schedule')
                school_id = data.get('school_id')
                if not school_id:
                    return JsonResponse({'error': 'school_id обязателен для расписания организации'}, status=400)
                school = schools.filter(pk=school_id).first()
                if school is None:
                    return JsonResponse({'error': 'Нет доступа к выбранной школе.'}, status=404)
                lookup = {'school': school, 'day': day}
            else:
                school = getattr(getattr(request.user, 'profile', None), 'school', None)
                lookup = {'user': request.user, 'school': school, 'day': day}

            old = SavedSchedule.objects.filter(**lookup).order_by('-updated_at').first()
            old_data = old.schedule_data if old else None
            revision = (old.revision + 1) if old and school else 1

            SavedSchedule.objects.update_or_create(
                **lookup,
                defaults={'user': request.user, 'school': school, 'schedule_data': schedule_data, 'revision': revision},
            )

            if old_data:
                changed_classes = _diff_changed_classes(old_data, schedule_data)
            else:
                changed_classes = _class_names_from_data(schedule_data)

            _invalidate_school_cache(request.user)

            if membership and school:
                for cn in changed_classes:
                    ScheduleChange.objects.create(
                        school=school,
                        class_name=cn,
                        day=day,
                        change_type='created' if old_data is None else 'updated',
                    )
                _log_crm_activity(request.user, 'schedule_updated', 'Изменено расписание', school=school, revision=revision)
            else:
                for cn in changed_classes:
                    _log_schedule_change(
                        request.user, day,
                        'created' if old_data is None else 'updated',
                        class_name=cn,
                    )

            return JsonResponse({'status': 'ok', 'changed_classes': changed_classes})
        else:
            if not request.session.session_key:
                request.session.create()
            session_obj = Session.objects.get(session_key=request.session.session_key)
            SavedSchedule.objects.update_or_create(
                session=session_obj, day=day,
                defaults={'schedule_data': schedule_data},
            )
            return JsonResponse({'status': 'ok', 'changed_classes': []})
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@require_http_methods(['GET'])
def load_schedule(request, day):
    if request.user.is_authenticated:
        membership, schools = _crm_school_queryset(request.user)
        if membership:
            from .crm_access import require_permission
            require_permission(membership, 'manage_schedule')
            school_id = request.GET.get('school_id')
            if not school_id:
                return JsonResponse({'error': 'school_id обязателен для расписания организации'}, status=400)
            school = schools.filter(pk=school_id).first()
            if school is None:
                return JsonResponse({'error': 'Нет доступа к выбранной школе.'}, status=404)
            saved = SavedSchedule.objects.filter(school=school, day=day).order_by('-updated_at').first()
            return JsonResponse({'schedule': saved.schedule_data if saved else None})
        try:
            saved = SavedSchedule.objects.get(user=request.user, day=day)
            return JsonResponse({'schedule': saved.schedule_data})
        except SavedSchedule.DoesNotExist:
            pass

    if request.session.session_key:
        try:
            session_obj = Session.objects.get(session_key=request.session.session_key)
            saved = SavedSchedule.objects.get(session=session_obj, day=day)
            return JsonResponse({'schedule': saved.schedule_data})
        except SavedSchedule.DoesNotExist:
            pass

    return JsonResponse({'schedule': None})


@login_required
@require_http_methods(['DELETE'])
def delete_schedule(request, schedule_id):
    try:
        membership, schools = _crm_school_queryset(request.user)
        if membership:
            from .crm_access import require_permission
            require_permission(membership, 'manage_schedule')
            schedule = get_object_or_404(SavedSchedule, id=schedule_id, school__in=schools)
        else:
            schedule = get_object_or_404(SavedSchedule, id=schedule_id, user=request.user)
        class_names = _class_names_from_data(schedule.schedule_data)

        _invalidate_school_cache(request.user)

        if membership and schedule.school_id:
            for cn in class_names:
                ScheduleChange.objects.create(
                    school=schedule.school,
                    class_name=cn,
                    day=schedule.day,
                    change_type='deleted',
                )
        else:
            for cn in class_names:
                _log_schedule_change(request.user, schedule.day, 'deleted', class_name=cn)

        school = schedule.school
        schedule.delete()
        if membership and school:
            _log_crm_activity(request.user, 'schedule_deleted', 'Удалено расписание', school=school)
        return JsonResponse({'status': 'ok'})
    except SavedSchedule.DoesNotExist:
        return JsonResponse({'error': 'Not found'}, status=404)


# ==================== API ГОРОДОВ И ШКОЛ (для сайта) ====================

def get_cities(request):
    region_id = request.GET.get('region_id')
    if region_id:
        cities = City.objects.filter(region_id=region_id, country__code2='RU').order_by('name')
        data = [{'id': c.id, 'name': russian_name(c)} for c in cities]
        return JsonResponse({'cities': data})
    return JsonResponse({'cities': []})


def get_schools(request):
    city_id = request.GET.get('city_id')
    membership, organization_school_qs = _crm_school_queryset(request.user) if request.user.is_authenticated else (None, School.objects.none())
    if membership:
        from .crm_access import require_permission
        require_permission(membership, 'manage_schedule')
        schools = organization_school_qs
        if city_id:
            schools = schools.filter(city_id=city_id)
        schools = schools.order_by('name')
    elif city_id:
        schools = School.objects.filter(city_id=city_id).order_by('name')
    else:
        schools = School.objects.none()
    data = [{
        'id': s.id,
        'name': s.name,
        'main_teacher': s.main_teacher_id is not None,
        'main_teacher_name': s.get_main_teacher_name() if s.has_main_teacher() else None,
    } for s in schools]
    return JsonResponse({'schools': data})


# ==================== СТРАНИЦЫ ОШИБОК ====================

def custom_404(request, exception):
    return render(request, '404.html', status=404)


def custom_500(request):
    return render(request, '500.html', status=500)


def custom_403(request, exception):
    return render(request, '403.html', status=403)


# ==================== API ДЛЯ VK-БОТА ====================


def _api_auth(request):
    key = request.headers.get('X-API-Key') or request.META.get('HTTP_X_API_KEY')
    return bool(key) and key == settings.BOT_API_KEY


def api_required(view):
    def wrapper(request, *args, **kwargs):
        if not _api_auth(request):
            return JsonResponse({'error': 'unauthorized'}, status=401)
        return view(request, *args, **kwargs)
    return wrapper


def _parse_json(request):
    try:
        return json.loads(request.body.decode('utf-8') or '{}')
    except (ValueError, UnicodeDecodeError):
        return None


def _api_matches(obj, query):
    q = (query or '').lower().strip()
    if not q:
        return False
    if q in (obj.name or '').lower():
        return True
    for alt in (getattr(obj, 'alternate_names', '') or '').split(','):
        if q in alt.strip().lower():
            return True
    return False




@csrf_exempt
@api_required
@require_http_methods(['GET'])
def api_bot_status(request):
    """Return the admin-controlled VK bot switch."""
    return JsonResponse({'enabled': BotControl.is_enabled()})



@csrf_exempt
@api_required
@require_http_methods(['GET'])
def api_regions(request):
    q = request.GET.get('q', '').strip()
    limit = int(request.GET.get('limit', '50'))
    items = []
    for r in (Region.objects
              .filter(country__code2='RU')
              .only('id', 'name', 'alternate_names')
              .order_by('name')):
        if _api_matches(r, q):
            items.append({'id': r.id, 'display_name': russian_name(r)})
            if len(items) >= limit:
                break
    return JsonResponse({'items': items})


@csrf_exempt
@api_required
@require_http_methods(['GET'])
def api_cities(request):
    region_id = request.GET.get('region_id')
    if not region_id:
        return JsonResponse({'error': 'region_id required'}, status=400)
    q = request.GET.get('q', '').strip()
    limit = int(request.GET.get('limit', '50'))
    items = []
    for c in (City.objects
              .filter(region_id=region_id, country__code2='RU')
              .only('id', 'name', 'alternate_names')
              .order_by('name')):
        if _api_matches(c, q):
            items.append({'id': c.id, 'display_name': russian_name(c)})
            if len(items) >= limit:
                break
    return JsonResponse({'items': items})


@csrf_exempt
@api_required
@require_http_methods(['GET'])
def api_schools(request):
    city_id = request.GET.get('city_id')
    if not city_id:
        return JsonResponse({'error': 'city_id required'}, status=400)
    q = request.GET.get('q', '').strip().lower()
    limit = int(request.GET.get('limit', '20'))
    items = []
    for s in School.objects.filter(city_id=city_id).only('id', 'name').order_by('name'):
        if q in (s.name or '').lower():
            items.append({'id': s.id, 'name': s.name})
            if len(items) >= limit:
                break
    return JsonResponse({'items': items})


# ---------- профиль VK-пользователя ----------

@csrf_exempt
@api_required
@require_http_methods(['GET'])
def api_telegram_bot_status(request):
    """Return the independent Telegram bot enable switch."""
    return JsonResponse({'enabled': TelegramBotControl.is_enabled()})


def _serialize_telegram_user(user):
    return {
        'telegram_id': user.telegram_id,
        'username': user.username,
        'first_name': user.first_name,
        'last_name': user.last_name,
        'region_id': user.region_id,
        'region_name': russian_name(user.region) if user.region else None,
        'city_id': user.city_id,
        'city_name': russian_name(user.city) if user.city else None,
        'school_id': user.school_id,
        'school_name': user.school.name if user.school else None,
        'class_name': user.class_name or '',
        'notifications_enabled': user.notifications_enabled,
        'show_bell_times': user.show_bell_times,
        'strike_past_lessons': user.strike_past_lessons,
        'is_complete': bool(user.region_id and user.city_id and user.school_id and user.class_name),
    }


@csrf_exempt
@api_required
@require_http_methods(['GET', 'PUT', 'DELETE'])
def api_telegram_user(request, telegram_id):
    if request.method == 'GET':
        user = (TelegramUser.objects.select_related('region', 'city', 'school')
                .filter(telegram_id=telegram_id).first())
        return JsonResponse({'exists': bool(user), 'profile': _serialize_telegram_user(user) if user else None})
    if request.method == 'DELETE':
        TelegramUser.objects.filter(telegram_id=telegram_id).delete()
        return JsonResponse({'ok': True})

    data = _parse_json(request)
    if data is None:
        return JsonResponse({'error': 'invalid json'}, status=400)
    user, _ = TelegramUser.objects.get_or_create(telegram_id=telegram_id)
    for field in ('username', 'first_name', 'last_name', 'class_name'):
        if field in data:
            setattr(user, field, str(data[field] or '').strip())
    for field in ('region_id', 'city_id', 'school_id'):
        if field in data:
            value = data[field]
            setattr(user, field, int(value) if value not in (None, '') else None)
    for field in ('notifications_enabled', 'show_bell_times', 'strike_past_lessons'):
        if field in data:
            setattr(user, field, bool(data[field]))
    user.save()
    user = TelegramUser.objects.select_related('region', 'city', 'school').get(pk=user.pk)
    return JsonResponse({'exists': True, 'profile': _serialize_telegram_user(user)})


@csrf_exempt
@api_required
@require_http_methods(['GET'])
def api_telegram_schedules_by_school(request):
    school_id = request.GET.get('school_id')
    if not school_id:
        return JsonResponse({'error': 'school_id required'}, status=400)
    schedules = (SavedSchedule.objects.filter(school_id=school_id)
                 | SavedSchedule.objects.filter(user__profile__school_id=school_id))
    schedules = schedules.only('id', 'day', 'schedule_data').distinct().order_by('day')
    return JsonResponse({'items': [
        {'id': row.pk, 'day': row.day, 'schedule_data': row.schedule_data}
        for row in schedules
    ]})


@csrf_exempt
@api_required
@require_http_methods(['GET'])
def api_telegram_pending_changes(request):
    changes = ScheduleChange.objects.filter(notified_telegram=False).select_related('school').order_by('created_at')
    return JsonResponse({'items': [{
        'id': change.pk,
        'school_id': change.school_id,
        'school_name': change.school.name,
        'day': change.day,
        'class_name': change.class_name or '',
    } for change in changes]})


@csrf_exempt
@api_required
@require_http_methods(['GET'])
def api_telegram_subscribers(request):
    school_id = request.GET.get('school_id')
    if not school_id:
        return JsonResponse({'error': 'school_id required'}, status=400)
    class_name = request.GET.get('class_name', '').strip()
    users = TelegramUser.objects.filter(school_id=school_id, notifications_enabled=True)
    if class_name:
        users = users.filter(class_name__iexact=class_name)
    return JsonResponse({'telegram_ids': list(users.values_list('telegram_id', flat=True))})


@csrf_exempt
@api_required
@require_http_methods(['POST'])
def api_telegram_mark_notified(request):
    data = _parse_json(request)
    if data is None or not isinstance(data.get('ids'), list):
        return JsonResponse({'error': 'ids (list) required'}, status=400)
    ids = data['ids']
    if ids:
        ScheduleChange.objects.filter(pk__in=ids).update(notified_telegram=True)
    return JsonResponse({'ok': True, 'updated': len(ids)})


@csrf_exempt
@api_required
@require_http_methods(['GET'])
def api_max_bot_status(request):
    return JsonResponse({'enabled': MaxBotControl.is_enabled()})


def _serialize_max_user(user):
    return {
        'max_user_id': user.max_user_id,
        'username': user.username,
        'first_name': user.first_name,
        'last_name': user.last_name,
        'region_id': user.region_id,
        'region_name': russian_name(user.region) if user.region else None,
        'city_id': user.city_id,
        'city_name': russian_name(user.city) if user.city else None,
        'school_id': user.school_id,
        'school_name': user.school.name if user.school else None,
        'class_name': user.class_name or '',
        'notifications_enabled': user.notifications_enabled,
        'show_bell_times': user.show_bell_times,
        'strike_past_lessons': user.strike_past_lessons,
        'is_complete': bool(user.region_id and user.city_id and user.school_id and user.class_name),
    }


@csrf_exempt
@api_required
@require_http_methods(['GET', 'PUT', 'DELETE'])
def api_max_user(request, max_user_id):
    if request.method == 'GET':
        user = MaxUser.objects.select_related('region', 'city', 'school').filter(max_user_id=max_user_id).first()
        return JsonResponse({'exists': bool(user), 'profile': _serialize_max_user(user) if user else None})
    if request.method == 'DELETE':
        MaxUser.objects.filter(max_user_id=max_user_id).delete()
        return JsonResponse({'ok': True})
    data = _parse_json(request)
    if data is None:
        return JsonResponse({'error': 'invalid json'}, status=400)
    user, _ = MaxUser.objects.get_or_create(max_user_id=max_user_id)
    for field in ('username', 'first_name', 'last_name', 'class_name'):
        if field in data:
            setattr(user, field, str(data[field] or '').strip())
    for field in ('region_id', 'city_id', 'school_id'):
        if field in data:
            value = data[field]
            setattr(user, field, int(value) if value not in (None, '') else None)
    for field in ('notifications_enabled', 'show_bell_times', 'strike_past_lessons'):
        if field in data:
            setattr(user, field, bool(data[field]))
    user.save()
    user = MaxUser.objects.select_related('region', 'city', 'school').get(pk=user.pk)
    return JsonResponse({'exists': True, 'profile': _serialize_max_user(user)})


@csrf_exempt
@api_required
@require_http_methods(['GET'])
def api_max_schedules_by_school(request):
    school_id = request.GET.get('school_id')
    if not school_id:
        return JsonResponse({'error': 'school_id required'}, status=400)
    qs = (SavedSchedule.objects.filter(school_id=school_id)
          | SavedSchedule.objects.filter(user__profile__school_id=school_id))
    return JsonResponse({'items': [
        {'id': row.pk, 'day': row.day, 'schedule_data': row.schedule_data}
        for row in qs.only('id', 'day', 'schedule_data').distinct().order_by('day')
    ]})


@csrf_exempt
@api_required
@require_http_methods(['GET'])
def api_max_pending_changes(request):
    changes = ScheduleChange.objects.filter(notified_max=False).select_related('school').order_by('created_at')
    return JsonResponse({'items': [{
        'id': row.pk, 'school_id': row.school_id, 'school_name': row.school.name,
        'day': row.day, 'class_name': row.class_name or '',
    } for row in changes]})


@csrf_exempt
@api_required
@require_http_methods(['GET'])
def api_max_subscribers(request):
    school_id = request.GET.get('school_id')
    if not school_id:
        return JsonResponse({'error': 'school_id required'}, status=400)
    qs = MaxUser.objects.filter(school_id=school_id, notifications_enabled=True)
    klass = request.GET.get('class_name', '').strip()
    if klass:
        qs = qs.filter(class_name__iexact=klass)
    return JsonResponse({'max_user_ids': list(qs.values_list('max_user_id', flat=True))})


@csrf_exempt
@api_required
@require_http_methods(['POST'])
def api_max_mark_notified(request):
    data = _parse_json(request)
    if data is None or not isinstance(data.get('ids'), list):
        return JsonResponse({'error': 'ids (list) required'}, status=400)
    ids = data['ids']
    if ids:
        ScheduleChange.objects.filter(pk__in=ids).update(notified_max=True)
    return JsonResponse({'ok': True, 'updated': len(ids)})


def _serialize_vk_user(u):
    return {
        'vk_id': u.vk_id,
        'region_id': u.region_id,
        'region_name': russian_name(u.region) if u.region else None,
        'city_id': u.city_id,
        'city_name': russian_name(u.city) if u.city else None,
        'school_id': u.school_id,
        'school_name': u.school.name if u.school else None,
        'class_name': u.class_name or '',
        'show_bell_times': u.show_bell_times,
        'strike_past_lessons': u.strike_past_lessons,
        'notifications_enabled': u.notifications_enabled,
        'is_complete': bool(
            u.region_id and u.city_id and u.school_id and u.class_name
        ),
    }


def _apply_vk_user_patch(u, data):
    if 'region_id' in data:
        u.region_id = data['region_id']
    if 'city_id' in data:
        u.city_id = data['city_id']
    if 'school_id' in data:
        u.school_id = data['school_id']
    if 'class_name' in data:
        u.class_name = data['class_name'] or ''
    if 'show_bell_times' in data:
        u.show_bell_times = bool(data['show_bell_times'])
    if 'strike_past_lessons' in data:
        u.strike_past_lessons = bool(data['strike_past_lessons'])
    if 'notifications_enabled' in data:
        u.notifications_enabled = bool(data['notifications_enabled'])


@csrf_exempt
@api_required
def api_vk_user_detail(request, vk_id):
    if request.method == 'GET':
        try:
            u = (VkUser.objects
                 .select_related('region', 'city', 'school')
                 .get(vk_id=vk_id))
        except VkUser.DoesNotExist:
            return JsonResponse({'exists': False})
        return JsonResponse({'exists': True, 'profile': _serialize_vk_user(u)})

    if request.method == 'PUT':
        data = _parse_json(request)
        if data is None:
            return JsonResponse({'error': 'invalid json'}, status=400)
        u, _ = VkUser.objects.get_or_create(vk_id=vk_id)
        _apply_vk_user_patch(u, data)
        u.save()
        u = (VkUser.objects
             .select_related('region', 'city', 'school')
             .get(pk=u.pk))
        return JsonResponse({'exists': True, 'profile': _serialize_vk_user(u)})

    if request.method == 'DELETE':
        VkUser.objects.filter(vk_id=vk_id).delete()
        return JsonResponse({'ok': True})

    return JsonResponse({'error': 'method not allowed'}, status=405)


# ---------- расписания ----------

@csrf_exempt
@api_required
@require_http_methods(['GET'])
def api_schedules_by_school(request):
    school_id = request.GET.get('school_id')
    if not school_id:
        return JsonResponse({'error': 'school_id required'}, status=400)
    schedule_query = SavedSchedule.objects.filter(
        Q(school_id=school_id) | Q(user__profile__school_id=school_id)
    ).distinct().only('id', 'day', 'schedule_data')
    return JsonResponse({'items': [
        {'id': item.id, 'day': item.day, 'schedule_data': item.schedule_data}
        for item in schedule_query
    ]})


# ---------- уведомления ----------

@csrf_exempt
@api_required
@require_http_methods(['GET'])
def api_pending_changes(request):
    qs = (ScheduleChange.objects
          .filter(notified=False)
          .select_related('school')
          .order_by('created_at'))
    return JsonResponse({'items': [{
        'id': c.id,
        'school_id': c.school_id,
        'school_name': c.school.name if c.school else None,
        'day': c.day,
        'class_name': c.class_name or '',
    } for c in qs]})


@csrf_exempt
@api_required
@require_http_methods(['GET'])
def api_subscribers(request):
    school_id = request.GET.get('school_id')
    if not school_id:
        return JsonResponse({'error': 'school_id required'}, status=400)
    class_name = request.GET.get('class_name', '').strip()
    qs = (VkUser.objects
          .filter(school_id=school_id, notifications_enabled=True)
          .exclude(class_name=''))
    if class_name:
        qs = qs.filter(class_name__iexact=class_name)
    return JsonResponse({'vk_ids': list(qs.values_list('vk_id', flat=True))})


@csrf_exempt
@api_required
@require_http_methods(['POST'])
def api_mark_notified(request):
    data = _parse_json(request)
    if data is None or not isinstance(data.get('ids'), list):
        return JsonResponse({'error': 'ids (list) required'}, status=400)
    ids = data['ids']
    if ids:
        ScheduleChange.objects.filter(id__in=ids).update(notified=True)
    return JsonResponse({'ok': True, 'updated': len(ids)})
