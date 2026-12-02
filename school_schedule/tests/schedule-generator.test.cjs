const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const staticRoot = path.join(__dirname, '..', 'static', 'js', 'auto');
const context = vm.createContext({});
for (const [filename, globalName, className] of [
    ['scheduleGenerator.js', 'ScheduleGenerator', 'ScheduleGenerator'],
    ['scheduleDocumentManager.js', 'ScheduleDocumentManager', 'ScheduleDocumentManager']
]) {
    const source = fs.readFileSync(path.join(staticRoot, filename), 'utf8');
    vm.runInContext(`${source}\nthis.${globalName} = ${className};`, context, { filename });
}

const dayNames = {
    monday: 'Понедельник',
    tuesday: 'Вторник',
    wednesday: 'Среда',
    thursday: 'Четверг',
    friday: 'Пятница',
    saturday: 'Суббота'
};

const template = {
    classes: [{ name: '5А' }, { name: '5Б' }, { name: '6А' }],
    subjects: [
        { name: 'Математика', preferredClassrooms: ['101'] },
        { name: 'Физика', preferredClassrooms: ['Лаборатория'] }
    ],
    classrooms: [{ name: '101' }, { name: 'Лаборатория' }],
    teachers: ['Иванов И.И.', 'Петров П.П.'],
    classSubjectHours: [
        {
            className: '5А',
            subjectName: 'Математика',
            hoursPerWeek: 4,
            preferredDays: ['monday', 'tuesday'],
            teacherName: 'Иванов И.И.'
        },
        {
            className: '5Б',
            subjectName: 'Математика',
            hoursPerWeek: 4,
            preferredDays: ['monday', 'tuesday'],
            teacherName: 'Иванов И.И.'
        },
        {
            className: '6А',
            subjectName: 'Физика',
            hoursPerWeek: 2,
            preferredDays: ['monday', 'tuesday'],
            teacherName: 'Петров П.П.'
        }
    ]
};

test('weekly hours are preserved and teachers/rooms never overlap', () => {
    for (let run = 0; run < 25; run++) {
        const week = new context.ScheduleGenerator(template, 'monday', dayNames).generateFullWeek();
        const totals = new Map();
        for (const [day, classes] of Object.entries(week)) {
            const teacherSlots = new Set();
            const roomSlots = new Set();
            for (const classData of classes) {
                for (let period = 0; period < classData.lessons.length; period++) {
                    const lesson = classData.lessons[period];
                    if (!lesson.subject) continue;
                    const slotKey = `${day}:${period}`;
                    if (lesson.teacherName) {
                        const key = `${slotKey}:${lesson.teacherName}`;
                        assert.equal(teacherSlots.has(key), false, `teacher conflict: ${key}`);
                        teacherSlots.add(key);
                    }
                    for (const room of lesson.classrooms) {
                        const key = `${slotKey}:${room.classroom}`;
                        assert.equal(roomSlots.has(key), false, `room conflict: ${key}`);
                        roomSlots.add(key);
                    }
                    const key = `${classData.name}:${lesson.subject}`;
                    totals.set(key, (totals.get(key) || 0) + 1);
                }
            }
        }
        assert.equal(totals.get('5А:Математика'), 4);
        assert.equal(totals.get('5Б:Математика'), 4);
        assert.equal(totals.get('6А:Физика'), 2);
    }
});

test('document manager creates teacher, class, and room records', () => {
    const manager = new context.ScheduleDocumentManager(dayNames);
    const generatedDay = new context.ScheduleGenerator(template, 'monday', dayNames).generate();
    const day = generatedDay.map(classItem => ({
        ...classItem,
        lessons: classItem.lessons.map((lesson, index) => ({
            ...lesson,
            ...(classItem.name === '5\u0410' && index === 0 ? { teacherName: '\u0418\u0432\u0430\u043d\u043e\u0432 \u0418.\u0418.' } : {})
        }))
    }));
    const records = manager.getRecords({ monday: day });
    assert.ok(records.length > 0);
    assert.ok(records.some(record => record.Учитель === 'Иванов И.И.'));
    assert.ok(records.some(record => record.Класс === '5А'));
    assert.ok(records.some(record => record.Кабинет === '101'));
    assert.ok(manager.uniqueSheetName('Учитель/Иванов', new Set()).includes('-'));
});
