from django import forms
from django.contrib.auth.models import User
from django.utils import timezone

from .crypto_fields import lookup_digest
from .models import Contact, Deal, Organization, OrganizationApplication, OrganizationMember, Task


class OrganizationApplicationForm(forms.ModelForm):
    password = forms.CharField(label='Пароль владельца', min_length=10, widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))
    password_confirm = forms.CharField(label='Повторите пароль', widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))

    class Meta:
        model = OrganizationApplication
        fields = ('organization_name', 'tax_id', 'contact_name', 'email', 'phone', 'username')
        labels = {
            'organization_name': 'Название организации', 'tax_id': 'ИНН',
            'contact_name': 'Представитель', 'email': 'Рабочая почта',
            'phone': 'Телефон', 'username': 'Логин владельца',
        }

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('password') != cleaned.get('password_confirm'):
            self.add_error('password_confirm', 'Пароли не совпадают.')
        return cleaned

    def clean_tax_id(self):
        tax_id = ''.join(c for c in (self.cleaned_data.get('tax_id') or '') if c.isdigit())
        if tax_id and len(tax_id) not in (10, 12):
            raise forms.ValidationError('ИНН должен содержать 10 или 12 цифр.')
        digest = lookup_digest(tax_id)
        if tax_id and (Organization.objects.filter(tax_id_lookup=digest).exists() or OrganizationApplication.objects.filter(
            tax_id_lookup=digest,
            status__in=(OrganizationApplication.STATUS_PENDING, OrganizationApplication.STATUS_APPROVED),
        ).exclude(pk=self.instance.pk).exists()):
            raise forms.ValidationError('Заявка с таким ИНН уже существует.')
        return tax_id or ''

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('Аккаунт с такой почтой уже существует.')
        digest = lookup_digest(email)
        if (
            Organization.objects.filter(email_lookup=digest).exists()
            or OrganizationApplication.objects.filter(
                email_lookup=digest,
                status__in=(OrganizationApplication.STATUS_PENDING, OrganizationApplication.STATUS_APPROVED),
            ).exclude(pk=self.instance.pk).exists()
        ):
            raise forms.ValidationError('Заявка с такой почтой уже существует.')
        return email

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError('Такой логин уже занят.')
        if OrganizationApplication.objects.filter(
            username__iexact=username,
            status__in=(OrganizationApplication.STATUS_PENDING, OrganizationApplication.STATUS_APPROVED),
        ).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Заявка с таким логином уже существует.')
        return username


class ContactForm(forms.ModelForm):
    class Meta:
        model = Contact
        fields = ('name', 'company', 'email', 'phone', 'position', 'notes')
        widgets = {'notes': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization

    def save(self, commit=True, owner=None):
        contact = super().save(commit=False)
        if not contact.pk:
            contact.organization = self.organization
            contact.owner = owner
        if commit:
            contact.save()
        return contact


class DealForm(forms.ModelForm):
    class Meta:
        model = Deal
        fields = ('title', 'contact', 'amount', 'status', 'expected_close', 'notes')
        widgets = {'expected_close': forms.DateInput(attrs={'type': 'date'}), 'notes': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.fields['contact'].queryset = Contact.objects.filter(organization=organization)

    def save(self, commit=True, owner=None):
        deal = super().save(commit=False)
        if not deal.pk:
            deal.organization = self.organization
            deal.owner = owner
        if commit:
            deal.save()
        return deal


class TaskForm(forms.ModelForm):
    class Meta:
        model = Task
        fields = ('title', 'description', 'due_at', 'status', 'assigned_to', 'deal')
        widgets = {'due_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}), 'description': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        members = OrganizationMember.objects.filter(organization=organization, is_active=True).select_related('user')
        self.fields['assigned_to'].queryset = User.objects.filter(organization_memberships__in=members)
        self.fields['deal'].queryset = Deal.objects.filter(organization=organization)

    def save(self, commit=True, actor=None):
        task = super().save(commit=False)
        if not task.pk:
            task.organization = self.organization
            task.created_by = actor
        if commit:
            task.save()
        return task
