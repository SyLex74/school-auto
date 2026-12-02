"""Python timetable generation with teacher/classroom collision checks.

Input template shape is compatible with the browser wizard:
{
    "classes": [{"name": "5А"}],
    "subjects": [{"name": "Математика", "preferredClassrooms": ["101"]}],
    "classrooms": [{"name": "101"}],
    "teachers": ["Иванов И.И."],
    "classSubjectHours": [{
        "className": "5А",
        "subjectName": "Математика",
        "hoursPerWeek": 4,
        "preferredDays": ["monday", "tuesday"],
        "teacherName": "Иванов И.И."
    }]
}
"""

from __future__ import annotations

import random
import re
import uuid
from collections.abc import Mapping, Sequence
from typing import Any


DAY_ORDER = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
)

DAY_LABELS = {
    "monday": "Понедельник",
    "tuesday": "Вторник",
    "wednesday": "Среда",
    "thursday": "Четверг",
    "friday": "Пятница",
    "saturday": "Суббота",
}

MAX_HOURS_PER_SUBJECT = 60


class ScheduleGenerationError(ValueError):
    """Raised when a schedule template is incomplete or inconsistent."""


def _clean_name(value: Any, field_name: str) -> str:
    if isinstance(value, Mapping):
        value = value.get("name")
    name = str(value or "").strip()
    if not name:
        raise ScheduleGenerationError(f"Не заполнено название: {field_name}.")
    return name


def _read_names(items: Any, field_name: str) -> list[str]:
    if not isinstance(items, Sequence) or isinstance(items, (str, bytes)):
        raise ScheduleGenerationError(f"Поле «{field_name}» должно быть списком.")
    names = []
    seen = set()
    for item in items:
        name = _clean_name(item, field_name)
        if name not in seen:
            seen.add(name)
            names.append(name)
    return names


def _read_hours(value: Any, class_name: str, subject_name: str) -> int:
    label = f"{class_name} — {subject_name}"
    if isinstance(value, bool):
        raise ScheduleGenerationError(f"Количество часов для «{label}» должно быть числом.")
    try:
        hours = int(value)
    except (TypeError, ValueError):
        raise ScheduleGenerationError(f"Количество часов для «{label}» должно быть целым числом.") from None
    if str(value).strip() not in (str(hours), f"{hours}.0"):
        raise ScheduleGenerationError(f"Количество часов для «{label}» должно быть целым числом.")
    if hours < 0 or hours > MAX_HOURS_PER_SUBJECT:
        raise ScheduleGenerationError(
            f"Для «{label}» укажите от 0 до {MAX_HOURS_PER_SUBJECT} часов в неделю."
        )
    return hours


def _normalise_template(template: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(template, Mapping):
        raise ScheduleGenerationError("Шаблон расписания должен быть JSON-объектом.")

    classes = _read_names(template.get("classes", []), "classes")
    if not classes:
        raise ScheduleGenerationError("Добавьте в шаблон хотя бы один класс.")

    raw_subjects = template.get("subjects", [])
    if not isinstance(raw_subjects, Sequence) or isinstance(raw_subjects, (str, bytes)):
        raise ScheduleGenerationError("Поле «subjects» должно быть списком.")

    subjects: dict[str, dict[str, Any]] = {}
    for raw_subject in raw_subjects:
        name = _clean_name(raw_subject, "subjects")
        preferred_rooms = []
        if isinstance(raw_subject, Mapping):
            raw_rooms = raw_subject.get("preferredClassrooms", raw_subject.get("preferred_classrooms", []))
            if isinstance(raw_rooms, Sequence) and not isinstance(raw_rooms, (str, bytes)):
                preferred_rooms = [str(room).strip() for room in raw_rooms if str(room).strip()]
        subjects[name] = {"preferredClassrooms": preferred_rooms}

    if not subjects:
        raise ScheduleGenerationError("Выберите хотя бы один предмет.")

    classrooms = _read_names(template.get("classrooms", []), "classrooms")
    raw_entries = template.get("classSubjectHours", template.get("class_subject_hours", []))
    if not isinstance(raw_entries, Sequence) or isinstance(raw_entries, (str, bytes)):
        raise ScheduleGenerationError("Поле «classSubjectHours» должно быть списком.")

    entries = []
    seen_pairs = set()
    for raw_entry in raw_entries:
        if not isinstance(raw_entry, Mapping):
            raise ScheduleGenerationError("Каждая запись часов должна быть объектом.")
        class_name = _clean_name(raw_entry.get("className", raw_entry.get("class_name")), "className")
        subject_name = _clean_name(
            raw_entry.get("subjectName", raw_entry.get("subject_name")),
            "subjectName",
        )
        if class_name not in classes:
            raise ScheduleGenerationError(f"Класс «{class_name}» отсутствует в шаблоне.")
        if subject_name not in subjects:
            raise ScheduleGenerationError(f"Предмет «{subject_name}» отсутствует в шаблоне.")

        pair = (class_name, subject_name)
        if pair in seen_pairs:
            raise ScheduleGenerationError(
                f"В шаблоне повторяется пара «{class_name} — {subject_name}»."
            )
        seen_pairs.add(pair)

        hours = _read_hours(
            raw_entry.get("hoursPerWeek", raw_entry.get("hours_per_week", 0)),
            class_name,
            subject_name,
        )
        raw_days = raw_entry.get("preferredDays", raw_entry.get("preferred_days", [])) or []
        if not isinstance(raw_days, Sequence) or isinstance(raw_days, (str, bytes)):
            raise ScheduleGenerationError(f"Предпочтительные дни для «{class_name} — {subject_name}» должны быть списком.")
        invalid_days = [day for day in raw_days if day not in DAY_ORDER]
        if invalid_days:
            raise ScheduleGenerationError(f"В шаблоне указаны неизвестные дни: {', '.join(map(str, invalid_days))}.")
        preferred_days = [day for day in DAY_ORDER if day in set(raw_days)]

        teacher_name = str(
            raw_entry.get("teacherName", raw_entry.get("teacher_name", "")) or ""
        ).strip()
        entries.append(
            {
                "className": class_name,
                "subjectName": subject_name,
                "hoursPerWeek": hours,
                "preferredDays": preferred_days,
                "teacherName": teacher_name,
            }
        )

    total_hours = sum(entry["hoursPerWeek"] for entry in entries)
    if total_hours and not classrooms:
        raise ScheduleGenerationError("Добавьте хотя бы один кабинет.")

    return {
        "classes": classes,
        "subjects": subjects,
        "classrooms": classrooms,
        "classSubjectHours": entries,
    }


def _preferred_rooms(subject_name: str, template: Mapping[str, Any]) -> list[str]:
    all_rooms = template["classrooms"]
    preferred = template["subjects"][subject_name]["preferredClassrooms"]
    configured = [room for room in preferred if room in all_rooms]
    # If a preference points only to rooms excluded from the template, fall back
    # to configured rooms rather than producing an impossible schedule.
    return configured or list(all_rooms)


def _lessons_for_day(
    template: Mapping[str, Any],
    day: str,
    rng: random.Random,
) -> dict[str, list[dict[str, Any]]]:
    lessons_by_class: dict[str, list[dict[str, Any]]] = {
        class_name: [] for class_name in template["classes"]
    }

    for entry in template["classSubjectHours"]:
        hours = entry["hoursPerWeek"]
        if not hours:
            continue
        days = entry["preferredDays"] or list(DAY_ORDER)
        if day not in days:
            continue

        base, remainder = divmod(hours, len(days))
        day_index = days.index(day)
        lessons_today = base + (1 if day_index < remainder else 0)
        lesson = {
            "subject": entry["subjectName"],
            "teacherName": entry["teacherName"],
            "preferredClassrooms": _preferred_rooms(entry["subjectName"], template),
        }
        lessons_by_class[entry["className"]].extend(
            dict(lesson) for _ in range(lessons_today)
        )

    for lessons in lessons_by_class.values():
        rng.shuffle(lessons)
    return lessons_by_class


def _generate_day(
    template: Mapping[str, Any],
    day: str,
    rng: random.Random,
) -> list[dict[str, Any]]:
    queues = _lessons_for_day(template, day, rng)
    max_rounds = max((len(items) for items in queues.values()), default=0)
    task_count = sum(len(items) for items in queues.values())

    slots: list[dict[str, dict[str, Any]]] = []
    classes_by_slot: list[set[str]] = []
    teachers_by_slot: list[set[str]] = []
    rooms_by_slot: list[set[str]] = []

    for round_index in range(max_rounds):
        tasks = [
            {"className": class_name, **lessons[round_index]}
            for class_name, lessons in queues.items()
            if round_index < len(lessons)
        ]
        rng.shuffle(tasks)
        tasks.sort(
            key=lambda item: (
                len(item["preferredClassrooms"]),
                0 if item["teacherName"] else 1,
            )
        )

        for task in tasks:
            assigned = False
            for slot_index in range(task_count + 1):
                while len(slots) <= slot_index:
                    slots.append({})
                    classes_by_slot.append(set())
                    teachers_by_slot.append(set())
                    rooms_by_slot.append(set())

                class_name = task["className"]
                teacher_name = task["teacherName"]
                if class_name in classes_by_slot[slot_index]:
                    continue
                if teacher_name and teacher_name in teachers_by_slot[slot_index]:
                    continue

                room_name = next(
                    (
                        room
                        for room in task["preferredClassrooms"]
                        if room not in rooms_by_slot[slot_index]
                    ),
                    None,
                )
                if not room_name:
                    continue

                slots[slot_index][class_name] = {
                    "subject": task["subject"],
                    "teacherName": teacher_name,
                    "classroom": room_name,
                }
                classes_by_slot[slot_index].add(class_name)
                if teacher_name:
                    teachers_by_slot[slot_index].add(teacher_name)
                rooms_by_slot[slot_index].add(room_name)
                assigned = True
                break

            if not assigned:
                raise ScheduleGenerationError(
                    "Не удалось разместить урок. Проверьте список кабинетов и ограничения."
                )

    result = []
    for class_name in template["classes"]:
        lessons = []
        for slot_index in range(len(slots)):
            assigned = slots[slot_index].get(class_name)
            if not assigned:
                # Keep empty periods so that teacher/classroom documents preserve
                # the same lesson numbers across all classes.
                lessons.append({"subject": "", "teacherName": "", "classrooms": []})
                continue
            lessons.append(
                {
                    "subject": assigned["subject"],
                    "teacherName": assigned["teacherName"],
                    "classrooms": [{"classroom": assigned["classroom"], "type": ""}],
                }
            )
        result.append(
            {
                "id": f"auto_{re.sub(r'[^A-Za-z0-9_-]+', '_', class_name)}_{uuid.uuid4().hex[:8]}",
                "name": class_name,
                "lessons": lessons,
            }
        )
    return result


def generate_day(
    template: Mapping[str, Any],
    day: str,
    *,
    seed: Any = None,
) -> list[dict[str, Any]]:
    """Generate a single weekday and return a class-oriented schedule."""
    if day not in DAY_ORDER:
        raise ScheduleGenerationError(f"Неизвестный день недели: {day}.")
    normalised = _normalise_template(template)
    rng = random.Random(seed)
    return _generate_day(normalised, day, rng)


def generate_week(
    template: Mapping[str, Any],
    *,
    seed: Any = None,
) -> dict[str, list[dict[str, Any]]]:
    """Generate Monday–Saturday, distributing weekly hours across days."""
    normalised = _normalise_template(template)
    rng = random.Random(seed)
    return {
        day: _generate_day(normalised, day, rng)
        for day in DAY_ORDER
    }


def generate_schedule(
    template: Mapping[str, Any],
    day: str | None = None,
    *,
    seed: Any = None,
) -> dict[str, list[dict[str, Any]]]:
    """Convenience wrapper returning either one day or the complete week."""
    if day is not None:
        return {day: generate_day(template, day, seed=seed)}
    return generate_week(template, seed=seed)