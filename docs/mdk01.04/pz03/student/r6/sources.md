# Источники и границы доказательств Р6

Проверено 07.12.2026. Локальный HEAD и удалённая main совпадают: `6b35db3065c3f2f217896fe81483ece75e46387e`. Основные источники закреплены этим SHA, а не подвижной ссылкой main.

## Происхождение и согласование CR

- [Текущая формулировка CR-001](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/docs/mdk03.02/pz01/CR001_SCHEDULE_CONFLICTS.md#L1): статус ожидает решения преподавателя; продуктовая политика подтверждена владельцем.
- [Последняя редакция файла](https://github.com/esnstwa/TutorFlow/blob/15987f456d191a7b15d5b20fd83dbdb6a3d15e22/docs/mdk03.02/pz01/CR001_SCHEDULE_CONFLICTS.md), [коммит](https://github.com/esnstwa/TutorFlow/commit/15987f456d191a7b15d5b20fd83dbdb6a3d15e22): Git author `esnstwa`, дата 25.11.2026; GitHub связывает коммит с аккаунтом esnstwa. `git log --follow` содержит одну фиксацию этого пути. Это подтверждает автора записи CR, не утверждает авторство всей исходной идеи FR-07.
- [Уточнение требований расписания](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/docs/mdk03.02/pz01/SCHEDULE_REQUIREMENTS.md#L3) называет автора Исаков Артём Александрович. Указанная там [A-02 в PR №19](https://github.com/esnstwa/TutorFlow/pull/19) относится к продуктовой политике/объёму расписания. Просмотренные описание, опубликованные комментарии и review PR №19 не дали подлинной отметки преподавателя о CR.
- [Историческое предложение FR-07](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/docs/mdk03.02/pz01/FR07_OVERLAP_CHANGE_PROPOSAL.md) — отдельный pending-документ. Его история отличается от записи CR; он не выдаётся за согласование.
- [Существующий анализ Артёма](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/docs/mdk01.04/pz03/cr-001.md#L3) сообщает о согласовании со слов владельца, но сам указывает, что подтверждающий материал в репозитории не обнаружен. Последняя редакция этого файла: `a0b5410a6aa3c3458f3499a9f269cf04e733236a`. Это косвенное сообщение, не подлинная отметка; расхождение с основным CR сохранено явно.

**Итог:** нет подтверждённой документами отметки преподавателя, нет установленной даты согласования. Отсутствие найденного подтверждения не доказывает, что устного разговора не было. Его содержание не реконструируется. Новых сообщений преподавателю/участникам не отправлялось.

## Граница и архитектура своего участка

- [Контракт вложений](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/docs/mdk01.04/pz03/student/ATTACHMENT-CONTRACT.md): ответственность, владение и отказ.
- [ADR-003](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/docs/mdk01.04/pz03/student/ADR-003-STUDENT-ATTACHMENT.md): выбранная файловая граница и уточнение после review.
- [Таблица Р4](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/docs/mdk01.04/pz03/student/R4-SYSTEM-BOUNDARIES.md) и [протокол Р5](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/docs/mdk01.04/pz03/student/R5-RESOURCE-CHECKS.md): ресурсные обязанности и исторические проверки; не обновляются ради гипотетического воздействия.
- [Профиль системной сложности](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/docs/mdk01.04/pz03/student/SYSTEM-COMPLEXITY-PROFILE.md): файловый ресурс и межкомпонентная передача.
- [Карта модулей](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/docs/module-map.md), [общая архитектура](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/docs/architecture.md), [календарный ADR-002](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/docs/mdk01.04/pz02/schedule/ADR-002-SCHEDULE-CALENDAR.md): исторические/общие записи и отдельный календарный контур. ADR-002 ученического кандидата ПР №2 не изменён.

## Конкретный код

- [Файловый модуль](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/app/student/attachment_storage.py#L52): независимый от Lesson вход и результат; открытие :39, закрытие :44/:49, ExitStack :75, публикация :99, очистка :101–106.
- [Ученический обработчик](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/app/web/router.py#L586): owner_id :588, сохранение Engine/закрытие Session :594–595, поток :597–599, передача worker :604–614.
- [Проверка роли/профиля](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/app/core/auth.py#L46): она не вводит зависимость загрузки от статуса занятия.
- [Владение опубликованным файлом и Session](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/app/student/attachment_upload.py#L17): отмена :32–44, старт :46–50, Session/получение соединения :52–62, FileResource/commit :64–87.
- [Компенсация с проверкой ссылки](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/app/materials.py#L85): при невозможности проверить БД файл сохраняется, удаляется только при подтверждённом отсутствии ссылки.
- [Текущая проверка слота](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/app/services.py#L357): строгие сравнения интервалов, teacher_id, exclude_id; фильтра cancelled нет. Р6 не меняет преподавательский код.

## Проверки, рассмотренные без исполнения

- [Модульные проверки файлового ресурса](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/tests/test_student_attachment_storage.py#L64): success :64, open error :73, failure after open :98, secondary errors :133, identity OSError :154.
- [API и передача владения](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/tests/test_student_attachment_api.py#L99): 422 :99, cancellation handoff :116, unknown commit :158, cancel inside commit :179, parallel pool :281, connection acquisition failure :347.
- [Исходные проверки отмены и касания](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/tests/test_teacher_schedule.py#L177): status-only :177 и touching boundaries :203; [создание с overlap](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/tests/test_schedule_pz02.py#L174) и [перенос без изменения при отказе](https://github.com/esnstwa/TutorFlow/blob/6b35db3065c3f2f217896fe81483ece75e46387e/tests/test_schedule_pz02.py#L244). Будущие изменения относятся к владельцу расписания и согласованию CR, не к файловому модулю.

В таблице «после» нет ссылки на несуществующий commit реализации CR: это ограниченный анализ последствий опубликованной формулировки. Подтверждения преподавателя нет, поэтому полное формальное завершение п. 4.6 не заявляется.
