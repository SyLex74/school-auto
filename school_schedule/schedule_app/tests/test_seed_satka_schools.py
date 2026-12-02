from io import StringIO

from cities_light.models import City, Country, Region
from django.core.management import call_command
from django.test import TestCase

from schedule_app.management.commands.seed_satka_schools import SCHOOLS
from schedule_app.models import School


class SeedSatkaSchoolsCommandTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        country = Country.objects.create(
            name='Russia',
            name_ascii='Russia',
            slug='satka-russia',
            continent='EU',
            code2='RU',
        )
        region = Region.objects.create(
            name='Chelyabinsk',
            name_ascii='Chelyabinsk',
            slug='satka-chelyabinsk',
            display_name='Chelyabinsk, Russia',
            country=country,
        )
        cls.city = City.objects.create(
            name='Satka',
            name_ascii='Satka',
            slug='satka-test',
            display_name='Satka, Chelyabinsk, Russia',
            country=country,
            region=region,
        )

    def test_dry_run_lists_missing_schools_without_writing(self):
        output = StringIO()

        call_command('seed_satka_schools', '--dry-run', stdout=output)

        self.assertEqual(School.objects.filter(city=self.city).count(), 0)
        self.assertIn(SCHOOLS[0], output.getvalue())
        self.assertIn('Предпросмотр', output.getvalue())

    def test_command_creates_all_schools_and_is_idempotent(self):
        call_command('seed_satka_schools', stdout=StringIO())
        call_command('seed_satka_schools', stdout=StringIO())

        self.assertEqual(School.objects.filter(city=self.city).count(), len(SCHOOLS))
        self.assertEqual(
            School.objects.filter(city=self.city, name=SCHOOLS[0]).count(),
            1,
        )
