def crm_access(request):
    user = request.user
    if not user.is_authenticated:
        return {'crm_has_access': False}
    owns_org = user.__class__.objects.filter(pk=user.pk, owned_organization__isnull=False).exists()
    is_member = user.organization_memberships.filter(is_active=True).exists()
    return {'crm_has_access': owns_org or is_member}
