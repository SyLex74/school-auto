"""Organization-scoped operational CRM views."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .crm_access import (
    can_delete_contact, can_delete_task, can_manage_members,
    get_membership, require_permission,
)
from .crm_forms import ContactForm, TaskForm
from .models import Activity, Contact, OrganizationApplication, OrganizationMember, School, Task


def _membership_or_pending(request):
    membership = get_membership(request.user)
    if membership:
        return membership
    application = OrganizationApplication.objects.filter(
        created_user=request.user, status=OrganizationApplication.STATUS_PENDING
    ).first()
    return render(request, 'crm/pending.html', {'application': application}, status=403)


def _activity(org, actor, kind, summary, *, contact=None, school=None):
    # Never store PII, passwords, keys, or submitted payloads in activity metadata.
    return Activity.objects.create(
        organization=org, actor=actor, kind=kind, summary=summary,
        contact=contact, school=school,
    )


@login_required
def crm_home(request):
    membership = _membership_or_pending(request)
    if not isinstance(membership, OrganizationMember):
        return membership
    require_permission(membership, 'view_crm')
    org = membership.organization
    return render(request, 'crm/dashboard.html', {
        'organization': org,
        'membership': membership,
        'contact_count': Contact.objects.filter(organization=org).count(),
        'open_tasks': Task.objects.filter(organization=org, status=Task.STATUS_OPEN).count(),
        'schools': org.schools.all(),
        'recent_activity': Activity.objects.filter(organization=org).select_related('actor', 'school')[:12],
    })


@login_required
def contact_list(request):
    membership = _membership_or_pending(request)
    if not isinstance(membership, OrganizationMember):
        return membership
    require_permission(membership, 'view_crm')
    return render(request, 'crm/contact_list.html', {
        'organization': membership.organization,
        'membership': membership,
        'contacts': Contact.objects.filter(organization=membership.organization).order_by('-updated_at'),
    })


@login_required
@require_http_methods(['GET', 'POST'])
def contact_edit(request, contact_id=None):
    membership = _membership_or_pending(request)
    if not isinstance(membership, OrganizationMember):
        return membership
    require_permission(membership, 'manage_contacts')
    org = membership.organization
    instance = get_object_or_404(Contact, pk=contact_id, organization=org) if contact_id else None
    form = ContactForm(request.POST or None, instance=instance, organization=org)
    if request.method == 'POST' and form.is_valid():
        contact = form.save(owner=request.user)
        _activity(org, request.user, 'contact_updated' if instance else 'contact_created', 'Карточка контакта изменена' if instance else 'Создана карточка контакта', contact=contact)
        messages.success(request, 'Контакт сохранён.')
        return redirect('schedule_app:crm_contacts')
    return render(request, 'crm/entity_form.html', {'form': form, 'title': 'Изменить контакт' if instance else 'Новый контакт', 'organization': org})


@login_required
@require_http_methods(['POST'])
def contact_delete(request, contact_id):
    membership = _membership_or_pending(request)
    if not isinstance(membership, OrganizationMember):
        return membership
    contact = get_object_or_404(Contact, pk=contact_id, organization=membership.organization)
    if not can_delete_contact(membership, contact.owner_id):
        raise Http404
    _activity(membership.organization, request.user, 'contact_deleted', 'Удалена карточка контакта')
    contact.delete()
    messages.success(request, 'Контакт удалён.')
    return redirect('schedule_app:crm_contacts')


@login_required
def task_list(request):
    membership = _membership_or_pending(request)
    if not isinstance(membership, OrganizationMember):
        return membership
    require_permission(membership, 'view_crm')
    org = membership.organization
    tasks = Task.objects.filter(organization=org).select_related('assigned_to', 'created_by', 'school')
    status = request.GET.get('status', '')
    assignee = request.GET.get('assignee', '')
    due = request.GET.get('due', '')
    sort = request.GET.get('sort', 'due')
    if status in dict(Task.STATUS_CHOICES):
        tasks = tasks.filter(status=status)
    member_ids = OrganizationMember.objects.filter(organization=org, is_active=True).values_list('user_id', flat=True)
    if assignee == 'me':
        tasks = tasks.filter(assigned_to=request.user)
    elif assignee.isdigit() and int(assignee) in member_ids:
        tasks = tasks.filter(assigned_to_id=int(assignee))
    if due == 'overdue':
        tasks = tasks.filter(status=Task.STATUS_OPEN, due_at__lt=timezone.now())
    elif due == 'upcoming':
        tasks = tasks.filter(status=Task.STATUS_OPEN, due_at__gte=timezone.now())
    ordering = {
        'due': ('due_at', '-created_at'), '-due': ('-due_at', '-created_at'),
        'status': ('status', 'due_at'), 'assignee': ('assigned_to__username', 'due_at'),
    }.get(sort, ('due_at', '-created_at'))
    return render(request, 'crm/task_list.html', {
        'organization': org,
        'membership': membership,
        'tasks': tasks.order_by(*ordering),
        'members': OrganizationMember.objects.filter(organization=org, is_active=True).select_related('user'),
        'status_choices': Task.STATUS_CHOICES,
        'selected_status': status, 'selected_assignee': assignee,
        'selected_due': due, 'selected_sort': sort,
    })


@login_required
@require_http_methods(['GET', 'POST'])
def task_edit(request, task_id=None):
    membership = _membership_or_pending(request)
    if not isinstance(membership, OrganizationMember):
        return membership
    require_permission(membership, 'manage_tasks')
    org = membership.organization
    instance = get_object_or_404(Task, pk=task_id, organization=org) if task_id else None
    if instance and not can_manage_members(membership) and instance.created_by_id != request.user.id:
        raise Http404
    form = TaskForm(request.POST or None, instance=instance, organization=org)
    if request.method == 'POST' and form.is_valid():
        assigned = form.cleaned_data.get('assigned_to')
        school = form.cleaned_data.get('school')
        if assigned and not OrganizationMember.objects.filter(organization=org, user=assigned, is_active=True).exists():
            form.add_error('assigned_to', 'Исполнитель должен быть активным участником организации.')
        elif school and not org.schools.filter(pk=school.pk).exists():
            form.add_error('school', 'Школа не принадлежит организации.')
        else:
            task = form.save(actor=request.user)
            _activity(org, request.user, 'task_updated' if instance else 'task_created', 'Обновлена задача' if instance else 'Создана задача', school=task.school)
            messages.success(request, 'Задача сохранена.')
            return redirect('schedule_app:crm_tasks')
    return render(request, 'crm/entity_form.html', {'form': form, 'title': 'Изменить задачу' if instance else 'Новая задача', 'organization': org})


@login_required
@require_http_methods(['POST'])
def task_toggle(request, task_id):
    membership = _membership_or_pending(request)
    if not isinstance(membership, OrganizationMember):
        return membership
    task = get_object_or_404(Task, pk=task_id, organization=membership.organization)
    if not can_delete_task(membership, task.created_by_id):
        raise Http404
    task.status = Task.STATUS_OPEN if task.status == Task.STATUS_DONE else Task.STATUS_DONE
    task.completed_at = timezone.now() if task.status == Task.STATUS_DONE else None
    task.save(update_fields=['status', 'completed_at'])
    _activity(membership.organization, request.user, 'task_status', f'Статус задачи изменён: {task.status}', school=task.school)
    return redirect('schedule_app:crm_tasks')


@login_required
def organization_schools(request):
    membership = _membership_or_pending(request)
    if not isinstance(membership, OrganizationMember):
        return membership
    require_permission(membership, 'view_crm')
    return render(request, 'crm/schools.html', {
        'organization': membership.organization,
        'membership': membership,
        'schools': membership.organization.schools.select_related('city', 'city__region').all(),
        'can_manage': can_manage_members(membership),
    })


@login_required
@require_http_methods(['GET', 'POST'])
def manage_members(request):
    membership = _membership_or_pending(request)
    if not isinstance(membership, OrganizationMember):
        return membership
    require_permission(membership, 'manage_members')
    if request.method == 'POST':
        username = (request.POST.get('username') or '').strip()
        role = request.POST.get('role')
        user = User.objects.filter(username__iexact=username).first()
        allowed_roles = {OrganizationMember.ROLE_ADMIN, OrganizationMember.ROLE_MANAGER}
        if not user or role not in allowed_roles:
            messages.error(request, 'Укажите существующий аккаунт и допустимую роль.')
        else:
            OrganizationMember.objects.update_or_create(
                organization=membership.organization, user=user,
                defaults={'role': role, 'is_active': True},
            )
            _activity(membership.organization, request.user, 'member_added', f'Добавлен участник с ролью {role}')
            messages.success(request, 'Участник добавлен.')
            return redirect('schedule_app:crm_members')
    members = OrganizationMember.objects.filter(organization=membership.organization).select_related('user')
    return render(request, 'crm/members.html', {'organization': membership.organization, 'members': members, 'membership': membership})


@login_required
@require_http_methods(['POST'])
def member_remove(request, member_id):
    membership = _membership_or_pending(request)
    if not isinstance(membership, OrganizationMember):
        return membership
    require_permission(membership, 'manage_members')
    member = get_object_or_404(OrganizationMember, pk=member_id, organization=membership.organization)
    if member.role == OrganizationMember.ROLE_OWNER:
        messages.error(request, 'Владельца нельзя удалить из организации.')
    elif member.user_id == request.user.id:
        messages.error(request, 'Нельзя удалить самого себя через этот экран.')
    else:
        member.is_active = False
        member.save(update_fields=['is_active'])
        _activity(membership.organization, request.user, 'member_removed', 'Участник деактивирован')
        messages.success(request, 'Доступ участника отключён.')
    return redirect('schedule_app:crm_members')
