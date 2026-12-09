# Исторические PNG: публикуемые обезличенные копии

Все восемь оригиналов сверены с ранее принятым [каталогом SHA-256](evidence/screenshots-catalog.json). Оригинальные файлы сохранены локально без изменения. Для публикации обрезаны панели терминала и нижний prompt с Windows-аккаунтом; в final_restored дополнительно закрыто значение полного локального пути. Размеры, области обработки, исходные и новые хэши записаны отдельно в каталоге. Без генерации, масштабирования и изменения команд, SHA, результатов или статусов восстановления. Все оставшиеся пиксели сохранены; копии просмотрены после обработки.

| Копия | Сохранённое историческое показание | Обработка |
|---|---|---|
| [06_mutation_01.png](evidence/screenshots/06_mutation_01.png) | 1 failed, 32 passed; exit 1 | Обрезка |
| [07_mutation_02.png](evidence/screenshots/07_mutation_02.png) | 1 failed, 32 passed; exit 1 | Обрезка |
| [08_mutation_03.png](evidence/screenshots/08_mutation_03.png) | 2 failed, 31 passed; exit 1 | Обрезка |
| [09_mutation_04.png](evidence/screenshots/09_mutation_04.png) | 14 failed, 19 passed; exit 1 | Обрезка |
| [10_mutation_05.png](evidence/screenshots/10_mutation_05.png) | 3 failed, 30 passed; exit 1 | Обрезка |
| [11_mutation_06.png](evidence/screenshots/11_mutation_06.png) | 33 passed; exit 0 | Обрезка |
| [12_final_restored.png](evidence/screenshots/12_final_restored.png) | 33 passed; exit 0, чистое восстановление | Обрезка; скрыт локальный путь |
| [13_overview.png](evidence/screenshots/13_overview.png) | 6 внесено / 5 обнаружено / 1 пропущена | Обрезка |

Это сохранённые снимки сводного представления исторических результатов, не новый запуск тестов и не полный первичный stdout. Подпись overview об отсутствии email с пробелами относится к старому объяснению: [MUTATION06.md](MUTATION06.md) уточняет, что обычные пробелы компенсирует EmailStr, а неэквивалентность подтверждается отдельным входом сырой длины 2049. Исторический текст снимка не переписывается; M=6/m=5 не переоцениваются.

PNG подтверждают серию мутаций и её восстановление. Основание n=0 — другая первичная цепочка разработки из [EVIDENCE.md](EVIDENCE.md), а не вывод из этих восьми изображений.
