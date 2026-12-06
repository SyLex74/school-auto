from io import BytesIO
import unittest

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile

from schedule_app.services.import_service import parse_schedule_rows, read_excel_rows


class ExcelImportServiceTests(unittest.TestCase):
    def test_day_label_inside_vertical_block_keeps_first_grade_classes(self):
        rows = [
            [None, '5А', '5Б', '5В', '5Г', '6А', '6Б'],
            ['ПОНЕДЕЛЬНИК', None, None, None, None, None, None],
            [1, 'МАТЕМ 5', 'РУСС ЯЗ 12', 'ИСТОРИЯ 6', 'БИОЛОГ 21', 'ФИЗИКА 1', 'ГЕОГРАФ 23'],
            [2, 'ИСТОРИЯ 6', 'МАТЕМ 5', 'РУСС ЯЗ 12', 'БИОЛОГ 21', 'РУСС ЯЗ 12', 'МАТЕМ 13'],
        ]

        result = parse_schedule_rows(rows)

        self.assertIn('monday', result)
        classes = {item['name']: item for item in result['monday']}
        self.assertEqual(set(classes), {'5А', '5Б', '5В', '5Г', '6А', '6Б'})
        self.assertEqual(classes['5А']['lessons'][0]['subject'], 'МАТЕМ')

    def test_keeps_empty_classes_from_primary_grade_header(self):
        rows = [
            [None, '1а', '1б', '1и', '2а', '2б', '2в', '3а', '3б', '4а', '4б', '4в'],
            ['ПОНЕДЕЛЬНИК'],
            [1, '', '', '', '', 'БАССЕЙН', '', '', 'АНГ ЯЗ(1) 20', '', '', ''],
        ]

        result = parse_schedule_rows(rows)

        classes = {item['name']: item for item in result['monday']}
        self.assertEqual(
            set(classes),
            {'1А', '1Б', '1И', '2А', '2Б', '2В', '3А', '3Б', '4А', '4Б', '4В'},
        )
        self.assertEqual(classes['1А']['lessons'], [])
        self.assertEqual(classes['2Б']['lessons'][0]['subject'], 'БАССЕЙН')

    def test_single_class_header_with_spacing_and_suffix(self):
        rows = [
            ['Среда'],
            [None, '5 А класс'],
            [1, 'МАТЕМАТИКА'],
            [2, 'РУССКИЙ ЯЗЫК 12'],
        ]

        result = parse_schedule_rows(rows)

        classes = {item['name']: item for item in result['wednesday']}
        self.assertEqual(set(classes), {'5А'})
        self.assertEqual(classes['5А']['lessons'][0]['subject'], 'МАТЕМАТИКА')
        self.assertEqual(classes['5А']['lessons'][1]['subject'], 'РУССКИЙ ЯЗЫК')

    def test_multiple_class_blocks_keep_every_class(self):
        rows = [
            ['Понедельник'],
            [None, '5А', '5Б', '6А'],
            [1, 'МАТЕМ', 'РУССКИЙ', 'ИСТОРИЯ'],
            [],
            ['Понедельник'],
            ['7В'],
            [1, 'ГЕОГРАФИЯ'],
        ]

        result = parse_schedule_rows(rows)

        self.assertEqual({item['name'] for item in result['monday']}, {'5А', '5Б', '6А', '7В'})

    def test_xlsx_import_combines_populated_worksheets(self):
        workbook = openpyxl.Workbook()
        first = workbook.active
        first.title = 'Основная'
        first.append(['Вторник'])
        first.append([None, '5А', '5Б'])
        first.append([1, 'МАТЕМ', 'РУССКИЙ'])
        second = workbook.create_sheet('Дополнительная')
        second.append(['Вторник'])
        second.append(['6В'])
        second.append([1, 'ФИЗИКА'])
        content = BytesIO()
        workbook.save(content)
        upload = SimpleUploadedFile('tuesday.xlsx', content.getvalue())

        result = parse_schedule_rows(read_excel_rows(upload))

        self.assertEqual({item['name'] for item in result['tuesday']}, {'5А', '5Б', '6В'})

    def test_header_does_not_mistake_lesson_cell_for_class(self):
        result = parse_schedule_rows([
            ['Пятница'],
            [None, '5А', '5Б'],
            [1, 'Математика 5А', 'Русский язык 5Б'],
        ])

        self.assertEqual({item['name'] for item in result['friday']}, {'5А', '5Б'})
        self.assertIn('Математика 5А', result['friday'][0]['lessons'][0]['subject'])


if __name__ == '__main__':
    unittest.main()
