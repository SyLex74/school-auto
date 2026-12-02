"""Encryption and keyed lookup helpers for CRM personal data."""

import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import models


class EncryptedMixin:
    prefix = 'enc:v1:'

    @classmethod
    def _fernet(cls):
        return Fernet(settings.CRM_ENCRYPTION_KEY.encode('ascii'))

    def from_db_value(self, value, expression, connection):
        return self._decrypt(value)

    def to_python(self, value):
        return self._decrypt(value)

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value in (None, '') or (isinstance(value, str) and value.startswith(self.prefix)):
            return value
        token = self._fernet().encrypt(value.encode('utf-8')).decode('ascii')
        return f'{self.prefix}{token}'

    @classmethod
    def _decrypt(cls, value):
        if value is None or not isinstance(value, str) or not value.startswith(cls.prefix):
            return value
        try:
            return Fernet(settings.CRM_ENCRYPTION_KEY.encode('ascii')).decrypt(
                value[len(cls.prefix):].encode('ascii')
            ).decode('utf-8')
        except (InvalidToken, UnicodeDecodeError) as exc:
            raise ValueError(
                'CRM data decryption failed; verify CRM_ENCRYPTION_KEY and restore the matching key.'
            ) from exc


class EncryptedCharField(EncryptedMixin, models.CharField):
    pass


class EncryptedTextField(EncryptedMixin, models.TextField):
    pass


def encrypt_legacy_org_data(apps, schema_editor):
    """Encrypt pre-CRM organization/application values during schema migration."""
    Organization = apps.get_model('schedule_app', 'Organization')
    OrganizationApplication = apps.get_model('schedule_app', 'OrganizationApplication')
    cipher = Fernet(settings.CRM_ENCRYPTION_KEY.encode('ascii'))

    def encrypt(value):
        if not value:
            return value
        if isinstance(value, str) and value.startswith('enc:v1:'):
            return value
        return 'enc:v1:' + cipher.encrypt(str(value).encode('utf-8')).decode('ascii')

    with schema_editor.connection.cursor() as cursor:
        for model in (OrganizationApplication, Organization):
            columns = {field.name for field in model._meta.fields}
            fields = [field for field in ('name', 'organization_name', 'contact_name', 'email', 'phone', 'tax_id', 'password_hash') if field in columns]
            for obj in model.objects.all().iterator():
                updates = {}
                for field in fields:
                    value = getattr(obj, field)
                    if value and field in ('contact_name', 'email', 'phone', 'tax_id', 'password_hash'):
                        updates[field] = encrypt(value)
                if updates:
                    model.objects.filter(pk=obj.pk).update(**updates)


def backfill_lookup_digests(apps, schema_editor):
    digest_value = lookup_digest

    for model_name in ('Organization', 'OrganizationApplication'):
        model = apps.get_model('schedule_app', model_name)
        fields = {field.name for field in model._meta.fields}
        if 'email_lookup' not in fields:
            continue
        for record in model.objects.all().iterator():
            email = getattr(record, 'email', '') or ''
            tax_id = getattr(record, 'tax_id', '') or ''
            if isinstance(email, str) and email.startswith(EncryptedCharField.prefix):
                email = EncryptedCharField._decrypt(email)
            if isinstance(tax_id, str) and tax_id.startswith(EncryptedCharField.prefix):
                tax_id = EncryptedCharField._decrypt(tax_id)
            updates = {'email_lookup': digest_value(email)}
            if 'tax_id_lookup' in fields:
                updates['tax_id_lookup'] = digest_value(tax_id)
            model.objects.filter(pk=record.pk).update(**updates)


def lookup_digest(value):
    if not value:
        return ''
    key = settings.CRM_LOOKUP_KEY.encode('utf-8')
    normalized = value.strip().casefold().encode('utf-8')
    return hmac.new(key, normalized, hashlib.sha256).hexdigest()
