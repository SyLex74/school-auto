from io import BytesIO
import smtplib

import openpyxl
from captcha.models import CaptchaStore
from cities_light.models import City, Country, Region
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import User
from django.db import connection
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from unittest.mock import patch
from django.urls import reverse

from .models import (
    Activity, Contact, Deal, EmailVerification, Organization,
    OrganizationApplication, OrganizationMember, Profile, School, Task,
)

from .services.import_service import (
    day_from_filename,
    parse_schedule_rows,
    read_excel_rows,
)


class ImportServiceTests(SimpleTestCase):
    def test_day_from_filename_supports_russian_and_english(self):
        self.assertEqual(day_from_filename('понедельник.xlsx'), 'monday')
        self.assertEqual(day_from_filename('Tuesday.xls'), 'tuesday')
        self.assertIsNone(day_from_filename('schedule.xlsx'))

    def test_parse_schedule_cell_formats(self):
        rows = [
            ['Понедельник'],
            [None, '5А', '5Б'],
            [1, 'МАТЕМ 12', 'ФИЗ-РА'],
            [2, 'АНГ ЯЗ 11/18', '--'],
            [3, 'ФИЗИКА 8', 'ИСТОРИЯ 4'],
        ]

        parsed = parse_schedule_rows(rows)

        self.assertIn('monday', parsed)
        classes = {item['name']: item for item in parsed['monday']}
        self.assertEqual(classes['5А']['lessons'][0]['subject'], 'МАТЕМ')
        self.assertEqual(
            classes['5А']['lessons'][0]['classrooms'],
            [{'classroom': '12', 'type': ''}],
        )
        self.assertEqual(classes['5Б']['lessons'][0]['subject'], 'ФИЗ-РА')
        self.assertEqual(
            classes['5Б']['lessons'][0]['classrooms'],
            [{'classroom': 'Спортзал', 'type': ''}],
        )
        self.assertEqual(classes['5А']['lessons'][1]['subject'], 'АНГ ЯЗ')
        self.assertEqual(classes['5Б']['lessons'][1]['subject'], '--|--')
        self.assertEqual(classes['5Б']['lessons'][2]['subject'], 'ИСТОРИЯ')

    def test_read_excel_rows_reads_active_sheet(self):
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.append(['Понедельник'])
        sheet.append([None, '5А', '5Б'])
        sheet.append([1, 'МАТЕМ 12', 'РУССКИЙ 3'])

        content = BytesIO()
        workbook.save(content)
        upload = SimpleUploadedFile(
            'понедельник.xlsx',
            content.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )

        rows = read_excel_rows(upload)

        self.assertEqual(rows[0], ['Понедельник', None, None])
        self.assertEqual(rows[1][1:], ['5А', '5Б'])
        self.assertEqual(rows[2][1], 'МАТЕМ 12')


class OrganizationRegistrationTests(TestCase):
    def valid_payload(self):
        return {
            'organization_name': 'ООО Тест',
            'tax_id': '7701234567',
            'contact_name': 'Иван Иванов',
            'email': 'owner@example.com',
            'phone': '+79990000000',
            'username': 'orgowner',
            'password': 'VeryStrongPass123!',
            'password_confirm': 'VeryStrongPass123!',
        }

    def test_application_waits_for_moderation_and_password_is_hashed(self):
        response = self.client.post(
            reverse('schedule_app:auth'),
            {'form_type': 'register', **self.valid_payload()},
        )

        self.assertRedirects(response, '/auth/#register')
        application = OrganizationApplication.objects.get(username='orgowner')
        self.assertEqual(application.status, OrganizationApplication.STATUS_PENDING)
        self.assertTrue(application.password_hash.startswith('pbkdf2_sha256$'))
        self.assertTrue(check_password('VeryStrongPass123!', application.password_hash))
        self.assertFalse(User.objects.filter(username='orgowner').exists())
        self.assertFalse(Organization.objects.exists())

    def test_password_mismatch_does_not_create_application(self):
        payload = self.valid_payload()
        payload['password_confirm'] = 'different'

        response = self.client.post(
            reverse('schedule_app:auth'),
            {'form_type': 'register', **payload},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Пароли не совпадают.')
        self.assertFalse(OrganizationApplication.objects.exists())

    def test_moderator_approval_creates_organization_and_owner(self):
        application = OrganizationApplication.objects.create(
            organization_name='ООО Тест',
            tax_id='7701234567',
            contact_name='Иван Иванов',
            email='owner@example.com',
            phone='+79990000000',
            username='orgowner',
            password_hash=make_password('VeryStrongPass123!'),
        )
        moderator = User.objects.create_superuser('moderator', 'moderator@example.com', 'ModPassword123!')
        self.client.force_login(moderator)

        response = self.client.post(
            reverse('admin:schedule_app_organizationapplication_changelist'),
            {'action': 'approve_applications', '_selected_action': [str(application.pk)]},
        )

        self.assertEqual(response.status_code, 302)
        application.refresh_from_db()
        self.assertEqual(application.status, OrganizationApplication.STATUS_APPROVED)
        self.assertEqual(application.reviewed_by, moderator)
        self.assertIsNotNone(application.organization_id)
        self.assertEqual(application.organization.owner.username, 'orgowner')
        self.assertTrue(check_password('VeryStrongPass123!', application.created_user.password))
        self.assertTrue(application.created_user.profile.is_verified)


class CRMTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username='crm-owner', password='StrongPass123!')
        self.member_user = User.objects.create_user(username='crm-member', password='StrongPass123!')
        self.other_owner = User.objects.create_user(username='other-owner', password='StrongPass123!')
        self.organization = Organization.objects.create(
            name='Northwind', tax_id='7701234567', contact_name='Алексей Иванов',
            email='owner@northwind.example', phone='+70000000001', owner=self.owner,
        )
        OrganizationMember.objects.create(
            organization=self.organization, user=self.owner, role=OrganizationMember.ROLE_OWNER,
        )
        self.other_organization = Organization.objects.create(
            name='Contoso', tax_id='7801234567', contact_name='Мария Петрова',
            email='owner@contoso.example', phone='+70000000002', owner=self.other_owner,
        )
        OrganizationMember.objects.create(
            organization=self.other_organization, user=self.other_owner, role=OrganizationMember.ROLE_OWNER,
        )

    def test_sensitive_contact_values_are_encrypted_in_database(self):
        contact = Contact.objects.create(
            organization=self.organization, owner=self.owner,
            name='Анна Сидорова', company='Acme',
            email='anna@example.com', phone='+79991234567', notes='Секретные заметки',
        )
        with connection.cursor() as cursor:
            cursor.execute(
                'SELECT name, email, phone, notes FROM schedule_app_contact WHERE id = %s',
                [contact.pk],
            )
            raw_name, raw_email, raw_phone, raw_notes = cursor.fetchone()

        self.assertTrue(raw_name.startswith('enc:v1:'))
        self.assertTrue(raw_email.startswith('enc:v1:'))
        self.assertTrue(raw_phone.startswith('enc:v1:'))
        self.assertTrue(raw_notes.startswith('enc:v1:'))
        self.assertNotIn('Анна', raw_name)
        self.assertNotIn('Секретные заметки', raw_notes)
        self.assertNotIn('anna@example.com', raw_email)
        with connection.cursor() as cursor:
            cursor.execute('SELECT name, email, tax_id FROM schedule_app_organization WHERE id = %s', [self.organization.pk])
            org_name, org_email, org_tax_id = cursor.fetchone()
        self.assertTrue(org_name.startswith('enc:v1:'))
        self.assertTrue(org_email.startswith('enc:v1:'))
        self.assertTrue(org_tax_id.startswith('enc:v1:'))
        contact.refresh_from_db()
        self.assertEqual(contact.email, 'anna@example.com')
        self.assertEqual(contact.notes, 'Секретные заметки')

    def test_contacts_are_tenant_scoped(self):
        own_contact = Contact.objects.create(
            organization=self.organization, owner=self.owner,
            name='Наш контакт', email='our@example.com',
        )
        foreign_contact = Contact.objects.create(
            organization=self.other_organization, owner=self.other_owner,
            name='Чужой контакт', email='foreign@example.com',
        )
        self.client.force_login(self.owner)

        response = self.client.get(reverse('schedule_app:crm_contacts'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Наш контакт')
        self.assertNotContains(response, 'Чужой контакт')
        foreign_response = self.client.get(reverse('schedule_app:crm_contact_edit', args=[foreign_contact.pk]))
        self.assertEqual(foreign_response.status_code, 404)

    def test_crm_contact_deal_task_and_activity_flow(self):
        self.client.force_login(self.owner)
        contact_response = self.client.post(reverse('schedule_app:crm_contact_new'), {
            'name': 'Новый контакт', 'company': 'Тест', 'email': 'new@example.com',
            'phone': '12345', 'position': '', 'notes': 'Создан из CRM',
        })
        self.assertEqual(contact_response.status_code, 302, contact_response.content.decode()[:2000])
        contact = Contact.objects.get(organization=self.organization)
        self.assertEqual(contact.name, 'Новый контакт')
        self.assertTrue(Activity.objects.filter(organization=self.organization, kind='contact_created').exists())

        deal_response = self.client.post(reverse('schedule_app:crm_deal_new'), {
            'title': 'Поставка', 'contact': contact.pk, 'amount': '1500.00',
            'status': Deal.STATUS_NEW, 'expected_close': '', 'notes': 'Переговоры',
        })
        self.assertRedirects(deal_response, reverse('schedule_app:crm_deals'))
        deal = Deal.objects.get(organization=self.organization)
        self.assertEqual(deal.title, 'Поставка')
        self.assertEqual(deal.owner, self.owner)

        task_response = self.client.post(reverse('schedule_app:crm_task_new'), {
            'title': 'Позвонить', 'description': 'Уточнить сроки', 'due_at': '',
            'status': Task.STATUS_OPEN, 'assigned_to': self.owner.pk, 'deal': deal.pk,
        })
        self.assertRedirects(task_response, reverse('schedule_app:crm_tasks'))
        task = Task.objects.get(organization=self.organization)
        self.assertEqual(task.title, 'Позвонить')
        self.assertEqual(task.created_by, self.owner)
        self.assertEqual(task.organization, self.organization)

    def test_user_without_organization_cannot_open_crm(self):
        user = User.objects.create_user(username='no-org', password='StrongPass123!')
        self.client.force_login(user)
        response = self.client.get(reverse('schedule_app:crm_home'))
        self.assertEqual(response.status_code, 403)

    def test_crm_navigation_visible_only_to_organization_members(self):
        self.client.force_login(self.owner)
        member_page = self.client.get(reverse('schedule_app:index'))
        self.assertContains(member_page, 'CRM')

        ordinary_user = User.objects.create_user(username='ordinary', password='StrongPass123!')
        self.client.force_login(ordinary_user)
        ordinary_page = self.client.get(reverse('schedule_app:index'))
        self.assertNotContains(ordinary_page, '>CRM</a>')


class AuthenticationFlowTests(TestCase):
    def setUp(self):
        self.country = Country.objects.create(
            name='Russia', name_ascii='Russia', slug='auth-russia',
            continent='EU', code2='RU',
        )
        self.region = Region.objects.create(
            name='Test Region', name_ascii='Test Region', slug='auth-region',
            display_name='Test Region, Russia', country=self.country,
        )
        self.city = City.objects.create(
            name='Test City', name_ascii='Test City', slug='auth-city',
            display_name='Test City, Test Region, Russia',
            country=self.country, region=self.region,
        )
        self.school = School.objects.create(name='Test School', city=self.city)

    def user_registration_payload(self):
        captcha_key = CaptchaStore.generate_key()
        captcha_value = CaptchaStore.objects.get(hashkey=captcha_key).response
        return {
            'form_type': 'register',
            'registration_kind': 'user',
            'username': 'teacher',
            'full_name': 'Иван Иванов',
            'email': 'teacher@example.com',
            'region': str(self.region.pk),
            'city': str(self.city.pk),
            'school': str(self.school.pk),
            'position': 'Учитель',
            'password1': 'TeacherPass123',
            'password2': 'TeacherPass123',
            'captcha_0': captcha_key,
            'captcha_1': captcha_value,
        }

    def test_login_page_renders_login_tab_by_default(self):
        response = self.client.get(reverse('schedule_app:auth'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="login-form" class="auth-form active"')
        self.assertContains(response, 'id="register-form"')
        self.assertContains(response, 'Название организации')

    @patch('schedule_app.legacy_views.send_verification_email')
    def test_user_registration_still_sends_verification_and_keeps_profile_flow(self, send_email):
        response = self.client.post(
            reverse('schedule_app:auth'),
            self.user_registration_payload(),
        )

        self.assertRedirects(response, reverse('schedule_app:verify_email'))
        send_email.assert_called_once()
        verification = EmailVerification.objects.get(email='teacher@example.com')
        self.assertEqual(verification.user_data['username'], 'teacher')
        self.assertFalse(User.objects.filter(username='teacher').exists())
        self.assertEqual(self.client.session['pending_verification_email'], 'teacher@example.com')

    def test_registration_switch_has_both_account_types(self):
        response = self.client.get(reverse('schedule_app:auth'))

        self.assertContains(response, 'data-kind="user"')
        self.assertContains(response, 'data-kind="organization"')
        self.assertContains(response, 'Создать аккаунт')
        self.assertContains(response, 'Отправить заявку на проверку')

    def test_invalid_organization_registration_keeps_registration_tab_active(self):
        response = self.client.post(reverse('schedule_app:auth'), {
            'form_type': 'register',
            'organization_name': 'ООО Тест',
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="register-form" class="auth-form active"')
        self.assertContains(response, 'Рабочая почта')

    def test_legacy_organization_registration_url_redirects_to_combined_page(self):
        response = self.client.get(reverse('schedule_app:organization_register'))

        self.assertRedirects(response, '/auth/#register', fetch_redirect_response=False)

    def test_unknown_username_shows_immediate_login_error(self):
        response = self.client.post(reverse('schedule_app:auth'), {
            'form_type': 'login',
            'username': 'missing-user',
            'password': 'NoSuchPassword123',
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Пользователь с таким именем не найден')

    def test_verified_user_can_log_in(self):
        user = User.objects.create_user(username='teacher', password='TestPass123')
        Profile.objects.create(user=user, full_name='Иван Иванов', is_verified=True)

        response = self.client.post(reverse('schedule_app:auth'), {
            'form_type': 'login',
            'username': 'teacher',
            'password': 'TestPass123',
        })

        self.assertRedirects(response, reverse('schedule_app:profile'))
        self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)

    def test_verification_code_is_not_exposed_and_wrong_code_is_rejected(self):
        EmailVerification.objects.create(
            email='teacher@example.com',
            code='123456',
            user_data={'username': 'teacher'},
        )
        session = self.client.session
        session['pending_verification_email'] = 'teacher@example.com'
        session.save()

        response = self.client.get(reverse('schedule_app:verify_email'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '123456')

        response = self.client.post(reverse('schedule_app:verify_email'), {'code': '654321'})

        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username='teacher').exists())
        self.assertFalse(EmailVerification.objects.get(email='teacher@example.com').is_used)
