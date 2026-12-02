from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from cities_light.models import City

from schedule_app.models import School


SCHOOLS = (
    'МАОУ «СОШ № 4 им. В.Г. Некрасова»',
    'МАОУ «СОШ № 5»',
    'МАОУ «СОШ № 10»',
    'МБОУ «СОШ № 11»',
    'МАОУ «СОШ № 13»',
    'МОУ «СОШ № 14»',
    'МАОУ «СОШ № 40»',
    'МКОУ «Специальная (коррекционная) школа-интернат VIII вида»',
    'Детская школа искусств № 2',
    'Спортивная школа им. олимпийского чемпиона В.И. Гундарцева',
    'Центр дополнительного образования детей «Радуга»',
    'Школа робототехники и программирования «Лига Роботов»',
)


class Command(BaseCommand):
    help = 'Добавляет предоставленный список образовательных учреждений города Сатка.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Показать, какие записи будут созданы, не изменяя базу.',
        )

    def handle(self, *args, **options):
        city = City.objects.filter(
            country__code2='RU',
            name__iexact='Satka',
        ).select_related('region').first()

        if city is None:
            city = City.objects.filter(
                country__code2='RU',
                display_name__icontains='Satka',
            ).select_related('region').first()

        if city is None:
            raise CommandError(
                'Город Satka не найден в cities_light. Сначала загрузите справочник '
                'городов командой `python manage.py cities_light`.'
            )

        self.stdout.write(
            f'Город: {city.name}; регион: {city.region.name if city.region else "не указан"}'
        )

        existing_names = set(
            School.objects.filter(city=city).values_list('name', flat=True)
        )
        missing_names = [name for name in SCHOOLS if name not in existing_names]

        if not missing_names:
            self.stdout.write(self.style.SUCCESS('Все школы из списка уже есть; изменений нет.'))
            return

        if options['dry_run']:
            self.stdout.write('Будут добавлены:')
            for name in missing_names:
                self.stdout.write(f'  - {name}')
            self.stdout.write(self.style.WARNING(f'Предпросмотр: новых записей {len(missing_names)}.'))
            return

        with transaction.atomic():
            created_count = 0
            for name in missing_names:
                _, created = School.objects.get_or_create(city=city, name=name)
                created_count += int(created)

        self.stdout.write(
            self.style.SUCCESS(
                f'Создано школ: {created_count}; всего учреждений из указанного списка: {len(SCHOOLS)}.'
            )
        )
