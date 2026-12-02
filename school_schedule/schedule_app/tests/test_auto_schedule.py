from io import BytesIO
import unittest

from openpyxl import load_workbook

from schedule_app.services.auto_schedule_service import (
    ScheduleGenerationError,
    generate_week,
)
from schedule_app.services.schedule_document_service import create_schedule_workbook


TEMPLATE = {
    "classes": [{"name": "5А"}, {"name": "5Б"}, {"name": "6А"}],
    "subjects": [
        {"name": "Математика", "preferredClassrooms": ["101"]},
        {"name": "Физика", "preferredClassrooms": ["Лаборатория"]},
    ],
    "classrooms": [{"name": "101"}, {"name": "Лаборатория"}],
    "teachers": ["Иванов И.И.", "Петров П.П."],
    "classSubjectHours": [
        {
            "className": "5А",
            "subjectName": "Математика",
            "hoursPerWeek": 4,
            "preferredDays": ["monday", "tuesday"],
            "teacherName": "Иванов И.И.",
        },
        {
            "className": "5Б",
            "subjectName": "Математика",
            "hoursPerWeek": 4,
            "preferredDays": ["monday", "tuesday"],
            "teacherName": "Иванов И.И.",
        },
        {
            "className": "6А",
            "subjectName": "Физика",
            "hoursPerWeek": 2,
            "preferredDays": ["monday", "tuesday"],
            "teacherName": "Петров П.П.",
        },
    ],
}


class AutoScheduleServiceTests(unittest.TestCase):
    def test_weekly_hours_and_collision_constraints(self):
        week = generate_week(TEMPLATE, seed=42)
        self.assertEqual(set(week), {
            "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"
        })

        totals = {}
        for day, classes in week.items():
            teachers_by_period = {}
            rooms_by_period = {}
            for class_data in classes:
                for period, lesson in enumerate(class_data["lessons"]):
                    if not lesson["subject"]:
                        continue
                    if lesson["teacherName"]:
                        key = (period, lesson["teacherName"])
                        self.assertNotIn(key, teachers_by_period, f"{day}: {key}")
                        teachers_by_period[key] = class_data["name"]
                    for room in lesson["classrooms"]:
                        key = (period, room["classroom"])
                        self.assertNotIn(key, rooms_by_period, f"{day}: {key}")
                        rooms_by_period[key] = class_data["name"]
                    key = (class_data["name"], lesson["subject"])
                    totals[key] = totals.get(key, 0) + 1

        self.assertEqual(totals, {
            ("5А", "Математика"): 4,
            ("5Б", "Математика"): 4,
            ("6А", "Физика"): 2,
        })

    def test_workbook_has_individual_teacher_class_and_room_sheets(self):
        week = generate_week(TEMPLATE, seed=7)
        content = create_schedule_workbook(
            week,
            school_name="Школа № 1",
            template_name="Основной шаблон",
        )
        workbook = load_workbook(BytesIO(content), read_only=True)
        self.assertIn("Сводка", workbook.sheetnames)
        self.assertIn("Учитель - Иванов И.И.", workbook.sheetnames)
        self.assertIn("Класс - 5А", workbook.sheetnames)
        self.assertIn("Кабинет - 101", workbook.sheetnames)

    def test_invalid_day_is_rejected(self):
        with self.assertRaises(ScheduleGenerationError):
            generate_week({**TEMPLATE, "classSubjectHours": [
                {**TEMPLATE["classSubjectHours"][0], "preferredDays": ["sunday"]}
            ]})


if __name__ == "__main__":
    unittest.main()