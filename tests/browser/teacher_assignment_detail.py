"""Run on the disposable audit stand with the linked demo accounts."""
import json
from pathlib import Path
import os
import re
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from programming_teacher_review import BASE, STUDENT_VERDICT, create, headers, login, submit


def screenshot(page, name, *, full_page=False):
    if directory := os.getenv("TF_ASSIGNMENT_EVIDENCE"):
        page.screenshot(path=Path(directory) / (name + ".png"), full_page=full_page)


def create_program(teacher):
    title = "Сумма чисел " + uuid4().hex[:6]
    data = {
        "title": title, "description": "Сложите два целых числа.", "kind": "programming",
        "recipient_ids": [1], "due_at": "2099-12-11T12:00",
        "programming": {
            "input_format": "Два числа через пробел.", "output_format": "Выведите одно число.",
            "constraints": "−1000 ≤ a, b ≤ 1000",
            "tests": [
                {"number": 1, "public": True, "stdin": "-5 2\n", "expected": "-3\n"},
                {"number": 3, "public": False, "stdin": "379 444\n", "expected": "823\n"},
            ],
        },
    }
    response = teacher.request.post(BASE + "/api/homework", data=data, headers=headers(teacher))
    assert response.ok, response.text()
    return response.json()["homework"]


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        teacher = browser.new_page(viewport={"width": 1440, "height": 1000})
        student = browser.new_page()
        login(teacher, "teacher@example.com")
        login(student, "student@example.com")
        task = create_program(teacher)
        recipient = task["recipients"][0]["id"]
        student.goto(f"{BASE}/student/homework/{recipient}")
        attempt = submit(student, "print(sum(map(int, input().split())))")
        expect(student.locator(STUDENT_VERDICT)).to_contain_text("2 из 2 · 100/100", timeout=35000)

        teacher.goto(BASE + "/assignments")
        teacher.evaluate("window.assignmentSpaMarker = true")
        teacher.locator(f"a[data-spa][href$='/assignments/{task['id']}']").first.click()
        expect(teacher.locator("[data-assignment-detail] h1")).to_have_text(task["title"])
        assert teacher.evaluate("window.assignmentSpaMarker === true")
        row = teacher.locator("[data-recipient-row]")
        empty = teacher.locator("[data-assignment-empty]")
        editor = teacher.locator("[data-assignment-edit]")
        statement = teacher.locator("[data-assignment-statement]")
        expect(row).to_contain_text("100 / 100")
        expect(row).to_contain_text("2 из 2 · версия 1")
        expect(row).to_contain_text("На проверке")
        expect(empty).to_be_hidden()
        assert empty.evaluate("el => getComputedStyle(el).display") == "none"
        expect(editor).to_be_hidden()
        assert "379 444" not in teacher.content()
        screenshot(teacher, "01-assignment-desktop", full_page=True)

        teacher.locator("[data-assignment-filter=COMPLETED]").click()
        expect(row).to_be_hidden()
        expect(empty).to_be_visible()
        expect(empty).to_contain_text("Нет учеников с таким статусом")
        teacher.locator("[data-assignment-reset]").click()
        expect(row).to_be_visible()
        expect(empty).to_be_hidden()
        search = teacher.get_by_role("searchbox", name="Поиск ученика")
        search.fill("нет такого ученика")
        expect(empty).to_contain_text("Ученики не найдены")
        expect(empty).to_be_visible()
        teacher.locator("[data-assignment-reset]").click()
        expect(search).to_be_focused()
        search.fill("иван")
        teacher.get_by_label("Статус ученика").select_option("SUBMITTED")
        expect(row).to_be_visible()
        expect(empty).to_be_hidden()
        teacher.get_by_label("Статус ученика").select_option("OVERDUE")
        expect(empty).to_be_visible()
        teacher.locator("[data-assignment-reset]").click()

        open_statement = teacher.get_by_role("button", name="Условие задачи", exact=True)
        open_statement.click()
        expect(statement).to_be_visible()
        expect(statement).to_contain_text("Два числа через пробел.")
        expect(statement).to_contain_text("Выведите одно число.")
        expect(statement).to_contain_text("−1000 ≤ a, b ≤ 1000")
        expect(statement).to_contain_text("-5 2")
        expect(statement).not_to_contain_text("379 444")
        screenshot(teacher, "02-statement")
        teacher.keyboard.press("Escape")
        expect(statement).to_be_hidden()
        expect(open_statement).to_be_focused()

        open_statement.click()
        statement.get_by_role("button", name="Редактировать задачу").click()
        expect(editor).to_be_visible()
        expect(editor.get_by_label("Название задания")).to_be_enabled()
        screenshot(teacher, "03-editor-general")
        editor.get_by_role("tab", name="Условие и параметры").focus()
        teacher.keyboard.press("ArrowRight")
        expect(editor.get_by_role("tab", name=re.compile("Тесты"))).to_have_attribute("aria-selected", "true")
        nav = editor.locator("[data-test-nav]")
        nav.get_by_role("button", name=re.compile("Тест 3")).click()
        expect(editor.get_by_label("Открытый тест")).not_to_be_checked()
        expect(editor.get_by_label("Входные данные", exact=True)).to_have_value("379 444\n")
        editor.get_by_role("button", name="Добавить тест").click()
        expect(editor.locator("[data-test-heading]")).to_have_text("Тест 2")
        editor.locator("#assignment-file-stdin").set_input_files({
            "name": "input.txt", "mimeType": "text/plain", "buffer": b"10 20\r\n",
        })
        expect(editor.get_by_label("Входные данные", exact=True)).to_have_value("10 20\n")
        editor.get_by_label("Ожидаемый вывод", exact=True).fill("30")
        editor.get_by_label("Открытый тест").uncheck()
        expect(nav.get_by_role("button", name="Тест 2 Скрытый")).to_be_visible()
        editor.get_by_role("button", name="Удалить тест").click()
        expect(nav.get_by_role("button")).to_have_count(2)
        editor.locator("#assignment-import").set_input_files({
            "name": "invalid.json", "mimeType": "application/json", "buffer": b"[]",
        })
        expect(editor.get_by_role("alert")).to_contain_text("Проверьте поля и номера")
        expect(nav.get_by_role("button")).to_have_count(2)

        cases = [{"number": number, "public": number <= 2, "stdin": f"1 {number}\r\n",
                  "expected": f"{number + 1}\n"} for number in range(1, 21)]
        editor.locator("#assignment-import").set_input_files({
            "name": "tests.json", "mimeType": "application/json", "buffer": json.dumps(cases).encode(),
        })
        expect(nav.get_by_role("button")).to_have_count(20)
        assert nav.evaluate("el => el.scrollHeight > el.clientHeight")
        screenshot(teacher, "04-editor-tests")
        teacher.once("dialog", lambda dialog: dialog.dismiss())
        teacher.keyboard.press("Escape")
        expect(editor).to_be_visible()

        teacher.set_viewport_size({"width": 768, "height": 1024})
        too_many = cases + [
            {"number": number, "public": False, "stdin": "", "expected": ""}
            for number in range(21, 31)
        ]
        editor.locator("#assignment-import").set_input_files({
            "name": "30-tests.json", "mimeType": "application/json", "buffer": json.dumps(too_many).encode(),
        })
        expect(editor.get_by_role("alert")).to_contain_text("Проверьте поля и номера")
        expect(nav.get_by_role("button")).to_have_count(20)
        expect(editor.get_by_role("button", name="Добавить тест")).to_be_disabled()
        assert editor.evaluate("el => el.getBoundingClientRect().width <= innerWidth")
        assert teacher.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert nav.evaluate("el => el.scrollWidth > el.clientWidth")
        screenshot(teacher, "07-editor-768px-limit")

        teacher.set_viewport_size({"width": 390, "height": 844})
        assert nav.evaluate("el => el.scrollWidth > el.clientWidth")
        assert editor.evaluate("el => el.getBoundingClientRect().width <= innerWidth")
        screenshot(teacher, "05-editor-mobile")
        editor.get_by_role("tab", name="Условие и параметры").click()
        editor.get_by_label("Условие", exact=True).fill("Обновлённое условие задачи.")
        editor.get_by_role("button", name="Сохранить изменения").click()
        expect(editor).to_be_hidden()
        expect(teacher.get_by_text("v2", exact=True)).to_be_visible()
        expect(teacher.locator(".overmain p")).to_have_text("Обновлённое условие задачи.")
        expect(row).to_contain_text("2 из 2 · версия 1")
        assert teacher.evaluate("document.documentElement.scrollWidth <= innerWidth")
        screenshot(teacher, "06-assignment-mobile", full_page=True)
        suite_url = f"{BASE}/api/homework/{task['id']}/programming"
        saved = teacher.request.get(suite_url).json()
        assert saved["tests"] == cases and saved["version"] == 2

        teacher.get_by_role("button", name="Редактировать", exact=True).click()
        expect(editor.get_by_label("Название задания")).to_be_enabled()
        editor.get_by_label("Условие", exact=True).fill("Будет отменено")
        teacher.once("dialog", lambda dialog: dialog.accept())
        editor.get_by_role("button", name="Отмена").click()
        expect(editor).to_be_hidden()
        expect(teacher.locator(".overmain p")).to_have_text("Обновлённое условие задачи.")
        teacher.get_by_role("button", name="Редактировать", exact=True).click()
        expect(editor.get_by_label("Название задания")).to_be_enabled()
        editor.get_by_label("Название задания").fill("Новое название")
        editor.get_by_role("tab", name=re.compile("Тесты")).click()
        unchanged = [{key: case[key] for key in reversed(case)} for case in reversed(cases)]
        editor.locator("#assignment-import").set_input_files({
            "name": "same-tests.json", "mimeType": "application/json", "buffer": json.dumps(unchanged).encode(),
        })
        expect(editor.locator("[data-test-nav] button").first).to_contain_text("Тест 1")
        editor.get_by_role("button", name="Сохранить изменения").click()
        expect(teacher.locator("h1")).to_have_text("Новое название")
        assert teacher.request.get(suite_url).json()["version"] == 2

        row.get_by_role("link", name="Посмотреть решение").click()
        expect(teacher.locator("[data-programming-teacher]")).to_be_visible()
        expect(teacher.locator("[data-source-download]")).to_have_attribute("href", re.compile(attempt))
        assert teacher.evaluate("window.assignmentSpaMarker === true")
        print("Programming assignment, 20 tests, both modals, filters, editing and review passed.", flush=True)

        regular = create(teacher, "Обычное задание " + uuid4().hex[:6], programming=False)
        teacher.goto(f"{BASE}/assignments/{regular['id']}")
        teacher.get_by_role("button", name="Показать задание").click()
        expect(statement).to_contain_text("Считай целое число.")
        teacher.keyboard.press("Escape")
        teacher.get_by_role("button", name="Редактировать", exact=True).click()
        expect(editor.get_by_role("tab")).to_have_count(0)
        editor.get_by_label("Название задания").fill("Обычное задание после правки")
        editor.get_by_role("button", name="Сохранить изменения").click()
        expect(teacher.locator("h1")).to_have_text("Обычное задание после правки")
        expect(teacher.get_by_role("link", name="Посмотреть работу")).to_be_visible()
        print("Regular assignment creation, statement and editing passed.", flush=True)
        browser.close()


if __name__ == "__main__":
    main()
