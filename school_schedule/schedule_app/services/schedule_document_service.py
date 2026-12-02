"""Excel documents for teachers, classes, and classrooms."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from io import BytesIO
from collections.abc import Mapping, Sequence
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .auto_schedule_service import DAY_LABELS, DAY_ORDER, ScheduleGenerationError


class ScheduleDocumentError(ValueError):
    """Raised when the supplied schedule cannot be rendered as a workbook."""


HEADERS = ("День", "Урок", "Класс", "Предмет", "Учитель", "Кабинет")
NAVY = "0B3B5C"
PALE_BLUE = "EAF2F8"
GRID = "D4DEE7"
WHITE = "FFFFFF"


def _text(value: Any) -> str:
    """Return a safe Excel text value (avoid writing user input as a formula)."""
    if value is None:
        return ""
    value = str(value).strip()
    if value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def _rooms_for_lesson(lesson: Mapping[str, Any]) -> str:
    rooms = lesson.get("classrooms", lesson.get("rooms", [])) or []
    if isinstance(rooms, str):
        return rooms.strip()
    if not isinstance(rooms, Sequence):
        return ""
    names = []
    for room in rooms:
        if isinstance(room, Mapping):
            name = room.get("classroom", room.get("name", ""))
        else:
            name = room
        name = str(name or "").strip()
        if name and name not in names:
            names.append(name)
    return ", ".join(names)


def _day_sort_key(record: Mapping[str, Any]) -> tuple[int, int]:
    try:
        day_index = DAY_ORDER.index(record["day_key"])
    except (ValueError, KeyError):
        day_index = len(DAY_ORDER)
    return day_index, int(record.get("Урок", 0))


def _flatten_schedule(schedule_by_day: Mapping[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(schedule_by_day, Mapping):
        raise ScheduleDocumentError("Расписание должно быть словарём дней недели.")

    records = []
    day_keys = [day for day in DAY_ORDER if day in schedule_by_day]
    day_keys.extend(day for day in schedule_by_day if day not in DAY_ORDER)
    for day_key in day_keys:
        classes = schedule_by_day[day_key]
        if not isinstance(classes, Sequence) or isinstance(classes, (str, bytes)):
            raise ScheduleDocumentError(f"Данные за день «{day_key}» должны быть списком классов.")

        for class_data in classes:
            if not isinstance(class_data, Mapping):
                continue
            class_name = str(class_data.get("name") or "").strip()
            lessons = class_data.get("lessons") or []
            if not isinstance(lessons, Sequence) or isinstance(lessons, (str, bytes)):
                continue
            for period, lesson in enumerate(lessons, start=1):
                if not isinstance(lesson, Mapping):
                    continue
                subject = str(lesson.get("subject") or "").strip()
                if not subject or subject == "--|--":
                    continue
                records.append(
                    {
                        "day_key": day_key,
                        "День": DAY_LABELS.get(day_key, day_key),
                        "Урок": period,
                        "Класс": class_name or "—",
                        "Предмет": subject,
                        "Учитель": str(
                            lesson.get("teacherName", lesson.get("teacher", "")) or ""
                        ).strip(),
                        "Кабинет": _rooms_for_lesson(lesson),
                    }
                )
    if not records:
        raise ScheduleDocumentError("В расписании нет занятий для экспорта.")
    return records


def _unique_title(title: str, used: set[str]) -> str:
    forbidden = set(r"[]:*?/\\")
    base = "".join("-" if char in forbidden else char for char in str(title)).strip()
    base = (base or "Расписание")[:31]
    candidate = base
    counter = 2
    while candidate in used:
        suffix = f" {counter}"
        candidate = f"{base[:31 - len(suffix)]}{suffix}"
        counter += 1
    used.add(candidate)
    return candidate


def _style_sheet(sheet, headers: Sequence[str], row_count: int) -> None:
    sheet.freeze_panes = "A2"
    sheet.sheet_view.showGridLines = False
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(row_count, 1)}"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.print_title_rows = "1:1"

    header_fill = PatternFill("solid", fgColor=NAVY)
    header_font = Font(name="Arial", size=10, bold=True, color=WHITE)
    body_font = Font(name="Arial", size=10, color="203040")
    thin_border = Border(
        left=Side(style="thin", color=GRID),
        right=Side(style="thin", color=GRID),
        top=Side(style="thin", color=GRID),
        bottom=Side(style="thin", color=GRID),
    )

    for cell in sheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border
    sheet.row_dimensions[1].height = 25

    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.font = body_font
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = thin_border
            if cell.row % 2 == 0:
                cell.fill = PatternFill("solid", fgColor=PALE_BLUE)

    for column_index, header in enumerate(headers, start=1):
        values = [len(str(header))]
        values.extend(len(str(sheet.cell(row=row, column=column_index).value or "")) for row in range(2, row_count + 1))
        sheet.column_dimensions[get_column_letter(column_index)].width = min(max(max(values, default=12) + 3, 12), 36)


def _add_table(workbook: Workbook, title: str, headers: Sequence[str], rows: Sequence[Sequence[Any]], used_titles: set[str]):
    sheet = workbook.create_sheet(_unique_title(title, used_titles))
    sheet.append(list(headers))
    for row in rows:
        sheet.append([_text(value) for value in row])
    _style_sheet(sheet, headers, sheet.max_row)
    return sheet


def create_schedule_workbook(
    schedule_by_day: Mapping[str, Any],
    *,
    school_name: str = "",
    template_name: str = "",
    generated_at: datetime | None = None,
) -> bytes:
    """Build an XLSX workbook with summary and separate teacher/class/room sheets.

    The returned bytes are ready for a Django ``HttpResponse`` or file storage.
    """
    records = _flatten_schedule(schedule_by_day)
    records.sort(key=_day_sort_key)

    workbook = Workbook()
    summary = workbook.active
    summary.title = "Сводка"
    summary.sheet_view.showGridLines = False
    generated_at = generated_at or datetime.now().astimezone()
    summary_rows = [
        ("Показатель", "Значение"),
        ("Школа", school_name or "—"),
        ("Шаблон", template_name or "—"),
        ("Дата формирования", generated_at.strftime("%d.%m.%Y %H:%M")),
        ("Дней в расписании", len({row["day_key"] for row in records})),
        ("Классов", len({row["Класс"] for row in records})),
        ("Учителей с назначениями", len({row["Учитель"] for row in records if row["Учитель"]})),
        ("Кабинетов", len({row["Кабинет"] for row in records if row["Кабинет"]})),
        ("Занятий", len(records)),
    ]
    for row in summary_rows:
        summary.append([_text(value) for value in row])
    _style_sheet(summary, ("Показатель", "Значение"), summary.max_row)
    summary.column_dimensions["A"].width = 28
    summary.column_dimensions["B"].width = 42

    used_titles = {"Сводка"}
    all_rows = [
        [row["День"], row["Урок"], row["Класс"], row["Предмет"], row["Учитель"], row["Кабинет"]]
        for row in records
    ]
    _add_table(workbook, "Все занятия", HEADERS, all_rows, used_titles)

    teacher_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    class_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    room_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in records:
        if row["Учитель"]:
            teacher_groups[row["Учитель"]].append(row)
        class_groups[row["Класс"]].append(row)
        if row["Кабинет"]:
            for room in (part.strip() for part in row["Кабинет"].split(",")):
                if room:
                    room_groups[room].append(row)

    teacher_rows = [
        [row["День"], row["Урок"], row["Класс"], row["Предмет"], row["Учитель"], row["Кабинет"]]
        for row in records
        if row["Учитель"]
    ]
    class_rows = [
        [row["День"], row["Урок"], row["Класс"], row["Предмет"], row["Учитель"], row["Кабинет"]]
        for row in records
    ]
    room_rows = [
        [row["День"], row["Урок"], row["Класс"], row["Предмет"], row["Учитель"], row["Кабинет"]]
        for row in records
        if row["Кабинет"]
    ]
    _add_table(workbook, "Все учителя", HEADERS, teacher_rows, used_titles)
    _add_table(workbook, "Все классы", HEADERS, class_rows, used_titles)
    _add_table(workbook, "Все кабинеты", HEADERS, room_rows, used_titles)

    teacher_headers = ("День", "Урок", "Класс", "Предмет", "Кабинет")
    for teacher, rows in sorted(teacher_groups.items(), key=lambda item: item[0].casefold()):
        rows.sort(key=_day_sort_key)
        _add_table(
            workbook,
            f"Учитель - {teacher}",
            teacher_headers,
            [[row["День"], row["Урок"], row["Класс"], row["Предмет"], row["Кабинет"]] for row in rows],
            used_titles,
        )

    class_headers = ("День", "Урок", "Предмет", "Учитель", "Кабинет")
    for class_name, rows in sorted(class_groups.items(), key=lambda item: item[0].casefold()):
        rows.sort(key=_day_sort_key)
        _add_table(
            workbook,
            f"Класс - {class_name}",
            class_headers,
            [[row["День"], row["Урок"], row["Предмет"], row["Учитель"], row["Кабинет"]] for row in rows],
            used_titles,
        )

    room_headers = ("День", "Урок", "Класс", "Предмет", "Учитель")
    for room, rows in sorted(room_groups.items(), key=lambda item: item[0].casefold()):
        rows.sort(key=_day_sort_key)
        _add_table(
            workbook,
            f"Кабинет - {room}",
            room_headers,
            [[row["День"], row["Урок"], row["Класс"], row["Предмет"], row["Учитель"]] for row in rows],
            used_titles,
        )

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


__all__ = ["ScheduleDocumentError", "create_schedule_workbook"]