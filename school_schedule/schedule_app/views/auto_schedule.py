"""JSON endpoints for automatic schedule generation and document downloads."""

from __future__ import annotations

import json
import logging
from datetime import date
from urllib.parse import quote

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.http import require_POST

from ..services.auto_schedule_service import (
    ScheduleGenerationError,
    generate_schedule,
)
from ..services.schedule_document_service import (
    ScheduleDocumentError,
    create_schedule_workbook,
)

logger = logging.getLogger(__name__)

MAX_JSON_BYTES = 5 * 1024 * 1024
XLSX_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)


def _read_json_body(request: HttpRequest) -> dict:
    raw_body = request.body or b"{}"
    if len(raw_body) > MAX_JSON_BYTES:
        raise ValueError("Слишком большой запрос.")
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Передан некорректный JSON.") from None
    if not isinstance(payload, dict):
        raise ValueError("Ожидался JSON-объект.")
    return payload


def _json_error(message: str, status: int = 400) -> JsonResponse:
    return JsonResponse({"status": "error", "error": message}, status=status)


@require_POST
def generate_auto_schedule(request: HttpRequest) -> JsonResponse:
    """POST template plus optional day/seed; return one day or Monday–Saturday."""
    try:
        payload = _read_json_body(request)
        template = payload.get("template")
        if not isinstance(template, dict):
            return _json_error("Передайте шаблон в поле «template».")

        day = payload.get("day") or None
        if day is not None and not isinstance(day, str):
            return _json_error("Поле «day» должно быть строкой.")

        schedule = generate_schedule(
            template,
            day=day,
            seed=payload.get("seed"),
        )
        return JsonResponse(
            {
                "status": "ok",
                "schedule": schedule,
                "days": list(schedule.keys()),
            }
        )
    except (ValueError, ScheduleGenerationError) as error:
        return _json_error(str(error))
    except Exception:
        logger.exception("Unexpected schedule generation error")
        return _json_error("Не удалось построить расписание. Проверьте шаблон и повторите попытку.", 500)


@require_POST
def download_schedule_documents(request: HttpRequest) -> HttpResponse:
    """POST a generated schedule and return a multi-sheet XLSX workbook."""
    try:
        payload = _read_json_body(request)
        schedule = payload.get("week", payload.get("schedule"))
        day = payload.get("day")

        if isinstance(schedule, list):
            if not isinstance(day, str) or not day:
                return _json_error("Для расписания одного дня укажите поле «day».")
            schedule = {day: schedule}
        if not isinstance(schedule, dict):
            return _json_error("Передайте расписание в поле «schedule» или «week».")

        content = create_schedule_workbook(
            schedule,
            school_name=str(payload.get("school_name") or ""),
            template_name=str(payload.get("template_name") or ""),
        )
        filename = f"komplekt-raspisaniy-{date.today().isoformat()}.xlsx"
        response = HttpResponse(content, content_type=XLSX_CONTENT_TYPE)
        response["Content-Disposition"] = (
            f"attachment; filename=\"{filename}\"; "
            f"filename*=UTF-8''{quote(filename)}"
        )
        response["X-Content-Type-Options"] = "nosniff"
        return response
    except (ValueError, ScheduleDocumentError) as error:
        return _json_error(str(error))
    except Exception:
        logger.exception("Unexpected schedule document generation error")
        return _json_error("Не удалось сформировать Excel-документ.", 500)


__all__ = ["generate_auto_schedule", "download_schedule_documents"]