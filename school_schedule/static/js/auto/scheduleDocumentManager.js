// Creates a print-ready document pack and a multi-sheet Excel workbook.
class ScheduleDocumentManager {
    constructor(dayNamesMap) {
        this.dayNames = dayNamesMap || {};
        this.daysOrder = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday'];
    }

    exportWorkbook(scheduleByDay) {
        if (typeof XLSX === 'undefined') {
            alert('Библиотека для экспорта не загружена');
            return false;
        }

        const records = this.getRecords(scheduleByDay);
        if (!records.length) {
            alert('Сначала сгенерируйте расписание');
            return false;
        }

        const workbook = XLSX.utils.book_new();
        const usedNames = new Set();
        const appendSheet = (title, rows, columns) => {
            const sheetName = this.uniqueSheetName(title, usedNames);
            const worksheet = XLSX.utils.json_to_sheet(rows, { header: columns });
            worksheet['!cols'] = columns.map(column => ({
                wch: Math.min(34, Math.max(12, column.length + 4))
            }));
            if (rows.length) {
                worksheet['!autofilter'] = {
                    ref: XLSX.utils.encode_range({
                        s: { r: 0, c: 0 },
                        e: { r: rows.length, c: columns.length - 1 }
                    })
                };
            }
            XLSX.utils.book_append_sheet(workbook, worksheet, sheetName);
        };

        const commonColumns = ['День', 'Урок', 'Класс', 'Предмет', 'Учитель', 'Кабинет'];
        const sortRows = rows => [...rows].sort((a, b) =>
            this.dayIndex(a.День) - this.dayIndex(b.День)
            || a.Урок - b.Урок
            || String(a.Класс).localeCompare(String(b.Класс), 'ru')
        );

        const counts = {
            days: new Set(records.map(row => row.День)).size,
            classes: new Set(records.map(row => row.Класс)).size,
            teachers: new Set(records.map(row => row.Учитель).filter(Boolean)).size,
            rooms: new Set(records.map(row => row.Кабинет).filter(Boolean)).size
        };
        appendSheet('Сводка', [
            { Показатель: 'Учебных дней', Значение: counts.days },
            { Показатель: 'Классов', Значение: counts.classes },
            { Показатель: 'Учителей с назначениями', Значение: counts.teachers },
            { Показатель: 'Задействованных кабинетов', Значение: counts.rooms },
            { Показатель: 'Дата формирования', Значение: new Date().toLocaleDateString('ru-RU') }
        ], ['Показатель', 'Значение']);
        appendSheet('Все занятия', sortRows(records), commonColumns);
        appendSheet(
            'Расписание учителей',
            sortRows(records.filter(row => row.Учитель)).sort((a, b) =>
                String(a.Учитель).localeCompare(String(b.Учитель), 'ru')
                || this.dayIndex(a.День) - this.dayIndex(b.День)
                || a.Урок - b.Урок
            ),
            commonColumns
        );
        appendSheet(
            'Расписание классов',
            sortRows(records).sort((a, b) =>
                String(a.Класс).localeCompare(String(b.Класс), 'ru')
                || this.dayIndex(a.День) - this.dayIndex(b.День)
                || a.Урок - b.Урок
            ),
            commonColumns
        );
        appendSheet(
            'Расписание кабинетов',
            sortRows(records.filter(row => row.Кабинет)).sort((a, b) =>
                String(a.Кабинет).localeCompare(String(b.Кабинет), 'ru')
                || this.dayIndex(a.День) - this.dayIndex(b.День)
                || a.Урок - b.Урок
            ),
            commonColumns
        );

        this.groupBy(records.filter(row => row.Учитель), 'Учитель').forEach((rows, teacher) => {
            appendSheet(`Учитель - ${teacher}`, sortRows(rows), ['День', 'Урок', 'Класс', 'Предмет', 'Кабинет']);
        });
        this.groupBy(records, 'Класс').forEach((rows, className) => {
            appendSheet(`Класс - ${className}`, sortRows(rows), ['День', 'Урок', 'Предмет', 'Учитель', 'Кабинет']);
        });
        this.groupBy(records.filter(row => row.Кабинет), 'Кабинет').forEach((rows, room) => {
            appendSheet(`Кабинет - ${room}`, sortRows(rows), ['День', 'Урок', 'Класс', 'Предмет', 'Учитель']);
        });

        const date = new Date();
        const dateStamp = [
            date.getFullYear(),
            String(date.getMonth() + 1).padStart(2, '0'),
            String(date.getDate()).padStart(2, '0')
        ].join('-');
        XLSX.writeFile(workbook, `комплект_расписаний_${dateStamp}.xlsx`);
        return true;
    }

    printDocuments(scheduleByDay) {
        const records = this.getRecords(scheduleByDay);
        if (!records.length) {
            alert('Сначала сгенерируйте расписание');
            return false;
        }

        const sections = [];
        this.groupBy(records.filter(row => row.Учитель), 'Учитель').forEach((rows, teacher) => {
            sections.push(this.printSection(
                `Расписание учителя: ${teacher}`,
                rows,
                ['День', 'Урок', 'Класс', 'Предмет', 'Кабинет']
            ));
        });
        this.groupBy(records, 'Класс').forEach((rows, className) => {
            sections.push(this.printSection(
                `Расписание класса: ${className}`,
                rows,
                ['День', 'Урок', 'Предмет', 'Учитель', 'Кабинет']
            ));
        });
        this.groupBy(records.filter(row => row.Кабинет), 'Кабинет').forEach((rows, room) => {
            sections.push(this.printSection(
                `Занятость кабинета: ${room}`,
                rows,
                ['День', 'Урок', 'Класс', 'Предмет', 'Учитель']
            ));
        });

        const printWindow = window.open('', '_blank');
        if (!printWindow) {
            alert('Браузер заблокировал окно печати. Разрешите всплывающие окна и повторите попытку.');
            return false;
        }
        printWindow.document.open();
        printWindow.document.write(`<!doctype html>
            <html lang="ru">
            <head>
                <meta charset="utf-8">
                <meta name="viewport" content="width=device-width, initial-scale=1">
                <title>Комплект расписаний</title>
                <style>
                    * { box-sizing: border-box; }
                    body { font: 12px Arial, sans-serif; color: #172b3a; margin: 22px; }
                    h1 { font-size: 20px; color: #0b3b5c; margin: 0 0 18px; }
                    h2 { font-size: 16px; color: #0b3b5c; margin: 0 0 12px; }
                    .document { page-break-after: always; break-after: page; }
                    .document:last-child { page-break-after: auto; break-after: auto; }
                    table { border-collapse: collapse; width: 100%; }
                    th, td { border: 1px solid #b9c9d5; padding: 6px 8px; text-align: left; }
                    th { background: #eaf1f6; }
                    @media print {
                        body { margin: 12mm; }
                        .no-print { display: none; }
                    }
                </style>
            </head>
            <body>
                <h1>Комплект расписаний · ${this.escapeHtml(new Date().toLocaleDateString('ru-RU'))}</h1>
                ${sections.join('')}
                <script>window.addEventListener('load', () => setTimeout(() => window.print(), 250));</script>
            </body>
            </html>`);
        printWindow.document.close();
        return true;
    }

    getRecords(scheduleByDay) {
        if (!scheduleByDay || typeof scheduleByDay !== 'object') return [];
        const dayKeys = Object.keys(scheduleByDay).sort((a, b) => this.dayIndex(a) - this.dayIndex(b));
        const records = [];
        dayKeys.forEach(dayKey => {
            const classes = Array.isArray(scheduleByDay[dayKey]) ? scheduleByDay[dayKey] : [];
            classes.forEach(classItem => {
                (Array.isArray(classItem.lessons) ? classItem.lessons : []).forEach((lesson, index) => {
                    if (!lesson || !lesson.subject || lesson.subject === '--|--') return;
                    const rooms = Array.isArray(lesson.classrooms)
                        ? lesson.classrooms.map(room => typeof room === 'string' ? room : room?.classroom).filter(Boolean)
                        : [];
                    records.push({
                        День: this.dayNames[dayKey] || dayKey,
                        dayKey,
                        Урок: index + 1,
                        Класс: classItem.name || '—',
                        Предмет: lesson.subject,
                        Учитель: lesson.teacherName || lesson.teacher || '',
                        Кабинет: rooms.join(', ')
                    });
                });
            });
        });
        return records;
    }

    groupBy(rows, key) {
        return rows.reduce((groups, row) => {
            const name = String(row[key] || 'Без назначения');
            if (!groups.has(name)) groups.set(name, []);
            groups.get(name).push(row);
            return groups;
        }, new Map());
    }

    printSection(title, rows, columns) {
        const sorted = [...rows].sort((a, b) =>
            this.dayIndex(a.dayKey) - this.dayIndex(b.dayKey) || a.Урок - b.Урок
        );
        return `<section class="document">
            <h2>${this.escapeHtml(title)}</h2>
            <table>
                <thead><tr>${columns.map(column => `<th>${this.escapeHtml(column)}</th>`).join('')}</tr></thead>
                <tbody>${sorted.map(row => `<tr>${columns.map(column =>
                    `<td>${this.escapeHtml(row[column] || '—')}</td>`
                ).join('')}</tr>`).join('')}</tbody>
            </table>
        </section>`;
    }

    uniqueSheetName(title, usedNames) {
        const base = String(title || 'Расписание').replace(/[\\/?*:[\]]/g, '-').slice(0, 31) || 'Расписание';
        let name = base;
        let suffix = 2;
        while (usedNames.has(name)) {
            const tail = ` ${suffix++}`;
            name = `${base.slice(0, 31 - tail.length)}${tail}`;
        }
        usedNames.add(name);
        return name;
    }

    dayIndex(dayName) {
        const directIndex = this.daysOrder.indexOf(dayName);
        if (directIndex !== -1) return directIndex;
        return Object.keys(this.dayNames).indexOf(
            Object.keys(this.dayNames).find(day => this.dayNames[day] === dayName)
        );
    }

    escapeHtml(value) {
        return String(value ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }
}