from io import BytesIO

import openpyxl
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from cities_light.models import City, Country, Region

from schedule_app.models import Profile, SavedSchedule, School


class ScheduleExcelUploadTests(TestCase):
    def setUp(self):
        country = Country.objects.create(
            name='Import Test Country', name_ascii='Import Test Country',
            slug='import-test-country', continent='EU', code2='ZX',
        )
        region = Region.objects.create(
            name='Import Test Region', name_ascii='Import Test Region',
            slug='import-test-region', display_name='Import Test Region', country=country,
        )
        city = City.objects.create(
            name='Import Test City', name_ascii='Import Test City', slug='import-test-city',
            display_name='Import Test City', country=country, region=region,
        )
        self.school = School.objects.create(name='Import Test School', city=city)
        self.user = User.objects.create_user(
            username='excel-import-teacher', password='StrongPass123!',
        )
        Profile.objects.create(
            user=self.user, full_name='Excel Import Teacher', is_verified=True,
            region=region, city=city, school=self.school,
        )
        self.client.force_login(self.user)

    def make_workbook_upload(self):
        workbook = openpyxl.Workbook()
        first = workbook.active
        first.title = 'Первые классы'
        first.append(['Понедельник'])
        first.append([None, '1а', '1б', '1и', '2а', '2б', '2в', '3а', '3б', '4а', '4б', '4в'])
        first.append([1, '', '', '', '', 'БАССЕЙН', '', '', 'АНГ ЯЗ(1) 20', '', '', ''])

        second = workbook.create_sheet('Старшие классы')
        second.append(['Понедельник'])
        second.append([None, '8А', '9Б'])
        second.append([1, 'ФИЗИКА', 'БИОЛОГИЯ'])

        stream = BytesIO()
        workbook.save(stream)
        return SimpleUploadedFile(
            'понедельник.xlsx', stream.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )

    def test_upload_saves_classes_from_all_worksheets(self):
        response = self.client.post(reverse('schedule_app:process_upload'), {
            'excel_file': self.make_workbook_upload(),
        })

        self.assertEqual(response.status_code, 200, response.content.decode())
        expected = {'1А', '1Б', '1И', '2А', '2Б', '2В', '3А', '3Б', '4А', '4Б', '4В', '8А', '9Б'}
        self.assertEqual(set(response.json()['summary']['monday']['classes']), expected)
        saved = SavedSchedule.objects.get(user=self.user, school=self.school, day='monday')
        self.assertEqual({item['name'] for item in saved.schedule_data}, expected)
        self.assertEqual(next(item for item in saved.schedule_data if item['name'] == '1А')['lessons'], [])
        self.assertEqual(next(item for item in saved.schedule_data if item['name'] == '2Б')['lessons'][0]['subject'], 'БАССЕЙН')


if __name__ == '__main__':
    import unittest
    unittest.main()
