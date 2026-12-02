import django.db.models
import schedule_app.crypto_fields
from django.db import migrations


def encrypt_and_index(apps, schema_editor):
    Organization = apps.get_model('schedule_app', 'Organization')
    OrganizationApplication = apps.get_model('schedule_app', 'OrganizationApplication')
    Contact = apps.get_model('schedule_app', 'Contact')
    from schedule_app.crypto_fields import EncryptedCharField, lookup_digest

    decrypt = EncryptedCharField._decrypt

    # Custom fields on historical migration models perform encryption on UPDATE.
    for model, encrypted_fields in (
        (Organization, ('name', 'contact_name', 'email', 'phone', 'tax_id')),
        (OrganizationApplication, ('organization_name', 'contact_name', 'email', 'phone', 'tax_id', 'password_hash')),
        (Contact, ('name', 'company', 'email', 'phone', 'position', 'notes')),
    ):
        existing = {field.name for field in model._meta.fields}
        for obj in model.objects.all().iterator():
            updates = {}
            for field_name in encrypted_fields:
                if field_name not in existing:
                    continue
                raw_value = getattr(obj, field_name)
                if raw_value in (None, ''):
                    continue
                clear_value = raw_value
                if isinstance(raw_value, str) and raw_value.startswith(EncryptedCharField.prefix):
                    clear_value = decrypt(raw_value)
                updates[field_name] = clear_value
            if 'tax_id_lookup' in existing:
                updates['tax_id_lookup'] = lookup_digest(getattr(obj, 'tax_id', '') or '')
            if 'email_lookup' in existing:
                updates['email_lookup'] = lookup_digest(getattr(obj, 'email', '') or '')
            if updates:
                model.objects.filter(pk=obj.pk).update(**updates)


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ('schedule_app', '0011_alter_contact_options'),
    ]

    operations = [
        migrations.AlterField(
            model_name='organization',
            name='name',
            field=schedule_app.crypto_fields.EncryptedCharField(max_length=2048, verbose_name='Название организации'),
        ),
        migrations.AlterField(
            model_name='organizationapplication',
            name='organization_name',
            field=schedule_app.crypto_fields.EncryptedCharField(max_length=2048, verbose_name='Организация'),
        ),
        migrations.RunPython(encrypt_and_index, noop),
    ]
