"""Organization roles and school-scope authorization."""
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from .models import OrganizationMember, School

ROLE_PERMISSIONS = {
    OrganizationMember.ROLE_OWNER: {
        'view_crm', 'manage_contacts', 'delete_contact', 'manage_tasks',
        'delete_task', 'manage_members', 'manage_settings', 'manage_schedule',
        'view_activity',
    },
    OrganizationMember.ROLE_ADMIN: {
        'view_crm', 'manage_contacts', 'delete_contact', 'manage_tasks',
        'delete_task', 'manage_members', 'manage_settings', 'manage_schedule',
        'view_activity',
    },
    OrganizationMember.ROLE_MANAGER: {
        'view_crm', 'manage_contacts', 'delete_own_contact', 'manage_tasks',
        'delete_own_task', 'manage_schedule', 'view_activity',
    },
}


def get_membership(user):
    membership = OrganizationMember.objects.filter(user=user, is_active=True).select_related('organization').first()
    if membership:
        return membership
    organization = getattr(user, 'owned_organization', None)
    if organization:
        membership, _ = OrganizationMember.objects.get_or_create(
            organization=organization, user=user,
            defaults={'role': OrganizationMember.ROLE_OWNER},
        )
        return membership
    return None


def require_permission(membership, permission):
    if permission not in ROLE_PERMISSIONS.get(membership.role, set()):
        raise PermissionDenied('У вашей роли нет разрешения на это действие.')


def can_manage_members(membership):
    return 'manage_members' in ROLE_PERMISSIONS.get(membership.role, set())


def can_delete_contact(membership, owner_id):
    permissions = ROLE_PERMISSIONS.get(membership.role, set())
    return 'delete_contact' in permissions or (
        'delete_own_contact' in permissions and owner_id == membership.user_id
    )


def can_delete_task(membership, creator_id):
    permissions = ROLE_PERMISSIONS.get(membership.role, set())
    return 'delete_task' in permissions or (
        'delete_own_task' in permissions and creator_id == membership.user_id
    )


def organization_schools(organization):
    return School.objects.filter(organizations=organization)


def get_authorized_school(membership, school_id):
    return get_object_or_404(organization_schools(membership.organization), pk=school_id)


def require_school_access(user, school_id):
    membership = get_membership(user)
    if not membership:
        raise PermissionDenied('Нет активного членства в организации.')
    require_permission(membership, 'manage_schedule')
    return membership, get_authorized_school(membership, school_id)
