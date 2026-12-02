"""Organization-scoped CRM dashboard and CRUD views."""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from .crm_forms import ContactForm, DealForm, TaskForm
from .models import Activity, Contact, Deal, OrganizationApplication, OrganizationMember, Task


def current_organization(view):
    @wraps(view)
    @login_required
    def wrapped(request, *args, **kwargs):
        membership = OrganizationMember.objects.filter(
            user=request.user, is_active=True
        ).select_related('organization').first()
        if membership is None:
            if hasattr(request.user, 'owned_organization'):
                organization = request.user.owned_organization
                membership, _ = OrganizationMember.objects.get_or_create(
                    organization=organization,
                    user=request.user,
                    defaults={'role': OrganizationMember.ROLE_OWNER},
                )
            else:
                application = OrganizationApplication.objects.filter(
                    created_user=request.user,
                    status=OrganizationApplication.STATUS_PENDING,
                ).first()
                return render(request, 'crm/pending.html', {'application': application}, status=403)
        return view(request, membership.organization, *args, **kwargs)
    return wrapped


def _record_activity(org, user, kind, summary, contact=None, deal=None, details=''):
    Activity.objects.create(
        organization=org,
        actor=user,
        kind=kind,
        summary=summary,
        contact=contact,
        deal=deal,
        details=details,
    )


@login_required
def crm_home(request):
    membership = OrganizationMember.objects.filter(user=request.user, is_active=True).select_related('organization').first()
    if membership is None and hasattr(request.user, 'owned_organization'):
        organization = request.user.owned_organization
        membership, _ = OrganizationMember.objects.get_or_create(
            organization=organization, user=request.user,
            defaults={'role': OrganizationMember.ROLE_OWNER},
        )
    if membership is None:
        return render(request, 'crm/pending.html', {'application': OrganizationApplication.objects.filter(created_user=request.user).first()}, status=403)

    org = membership.organization
    return render(request, 'crm/dashboard.html', {
        'organization': org,
        'membership': membership,
        'contact_count': Contact.objects.filter(organization=org).count(),
        'open_deals': Deal.objects.filter(organization=org).exclude(status__in=(Deal.STATUS_WON, Deal.STATUS_LOST)).count(),
        'pipeline_value': Deal.objects.filter(organization=org).exclude(status__in=(Deal.STATUS_WON, Deal.STATUS_LOST)).aggregate(total=Sum('amount'))['total'] or 0,
        'open_tasks': Task.objects.filter(organization=org, status=Task.STATUS_OPEN).count(),
        'recent_activity': Activity.objects.filter(organization=org).select_related('actor')[:12],
        'deals_by_stage': Deal.objects.filter(organization=org).values('status').annotate(total=Count('id')),
    })


@login_required
def contact_list(request):
    membership = _get_membership(request)
    return render(request, 'crm/contact_list.html', {
        'organization': membership.organization,
        'contacts': Contact.objects.filter(organization=membership.organization).order_by('-updated_at'),
    })


@login_required
@require_http_methods(['GET', 'POST'])
def contact_edit(request, contact_id=None):
    membership = _get_membership(request)
    org = membership.organization
    instance = get_object_or_404(Contact, pk=contact_id, organization=org) if contact_id else None
    form = ContactForm(request.POST or None, instance=instance, organization=org)
    if request.method == 'POST' and form.is_valid():
        contact = form.save(owner=request.user)
        _record_activity(org, request.user, 'contact_updated' if instance else 'contact_created', f'Контакт: {contact.name}', contact=contact)
        messages.success(request, 'Контакт сохранён.')
        return redirect('schedule_app:crm_contacts')
    return render(request, 'crm/entity_form.html', {'form': form, 'title': 'Изменить контакт' if instance else 'Новый контакт', 'organization': org})


@login_required
@require_http_methods(['POST'])
def contact_delete(request, contact_id):
    membership = _get_membership(request)
    contact = get_object_or_404(Contact, pk=contact_id, organization=membership.organization)
    _record_activity(membership.organization, request.user, 'contact_deleted', f'Контакт удалён: {contact.name}')
    contact.delete()
    messages.success(request, 'Контакт удалён.')
    return redirect('schedule_app:crm_contacts')


@login_required
def deal_list(request):
    membership = _get_membership(request)
    return render(request, 'crm/deal_list.html', {
        'organization': membership.organization,
        'deals': Deal.objects.filter(organization=membership.organization).select_related('contact', 'owner'),
        'statuses': Deal.STATUS_CHOICES,
    })


@login_required
@require_http_methods(['GET', 'POST'])
def deal_edit(request, deal_id=None):
    membership = _get_membership(request)
    org = membership.organization
    instance = get_object_or_404(Deal, pk=deal_id, organization=org) if deal_id else None
    form = DealForm(request.POST or None, instance=instance, organization=org)
    if request.method == 'POST' and form.is_valid():
        deal = form.save(owner=request.user)
        _record_activity(org, request.user, 'deal_updated' if instance else 'deal_created', f'Сделка: {deal.title}', contact=deal.contact, deal=deal)
        messages.success(request, 'Сделка сохранена.')
        return redirect('schedule_app:crm_deals')
    return render(request, 'crm/entity_form.html', {'form': form, 'title': 'Изменить сделку' if instance else 'Новая сделка', 'organization': org})


@login_required
@require_http_methods(['POST'])
def deal_delete(request, deal_id):
    membership = _get_membership(request)
    deal = get_object_or_404(Deal, pk=deal_id, organization=membership.organization)
    _record_activity(membership.organization, request.user, 'deal_deleted', f'Сделка удалена: {deal.title}')
    deal.delete()
    messages.success(request, 'Сделка удалена.')
    return redirect('schedule_app:crm_deals')


@login_required
def task_list(request):
    membership = _get_membership(request)
    return render(request, 'crm/task_list.html', {
        'organization': membership.organization,
        'tasks': Task.objects.filter(organization=membership.organization).select_related('assigned_to', 'created_by', 'deal'),
    })


@login_required
@require_http_methods(['GET', 'POST'])
def task_edit(request, task_id=None):
    membership = _get_membership(request)
    org = membership.organization
    instance = get_object_or_404(Task, pk=task_id, organization=org) if task_id else None
    form = TaskForm(request.POST or None, instance=instance, organization=org)
    if request.method == 'POST' and form.is_valid():
        task = form.save(actor=request.user)
        _record_activity(org, request.user, 'task_updated' if instance else 'task_created', f'Задача: {task.title}', deal=task.deal)
        messages.success(request, 'Задача сохранена.')
        return redirect('schedule_app:crm_tasks')
    return render(request, 'crm/entity_form.html', {'form': form, 'title': 'Изменить задачу' if instance else 'Новая задача', 'organization': org})


@login_required
@require_http_methods(['POST'])
def task_toggle(request, task_id):
    membership = _get_membership(request)
    task = get_object_or_404(Task, pk=task_id, organization=membership.organization)
    task.status = Task.STATUS_OPEN if task.status == Task.STATUS_DONE else Task.STATUS_DONE
    task.save(update_fields=['status'])
    _record_activity(membership.organization, request.user, 'task_status', f'Статус задачи «{task.title}»: {task.get_status_display()}', deal=task.deal)
    return redirect('schedule_app:crm_tasks')


def _get_membership(request):
    membership = OrganizationMember.objects.filter(
        user=request.user, is_active=True
    ).select_related('organization').first()
    if membership:
        return membership
    if hasattr(request.user, 'owned_organization'):
        membership, _ = OrganizationMember.objects.get_or_create(
            organization=request.user.owned_organization,
            user=request.user,
            defaults={'role': OrganizationMember.ROLE_OWNER},
        )
        return membership
    raise Http404('У пользователя нет доступа к CRM организации.')
