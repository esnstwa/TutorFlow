"""Check the stale assignment flow on a disposable stand with a real runner."""
import os
from pathlib import Path
import re
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from programming_teacher_review import BASE, CORRECT, STUDENT_VERDICT, create, headers, login


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        teacher = browser.new_page()
        student = browser.new_page()
        login(teacher, "teacher@example.com")
        login(student, "student@example.com")

        for mode, button in (("examples", "Запустить на примерах"), ("full", "Отправить решение")):
            task = create(teacher, "Устаревшая версия " + uuid4().hex[:8])
            recipient = task["recipients"][0]["id"]
            suite_url = f"{BASE}/api/homework/{task['id']}/programming"
            student.goto(f"{BASE}/student/homework/{recipient}")
            statement = student.locator("[data-programming-statement]")
            description = student.locator("[data-programming-description]")
            source = student.locator("#python-source")
            expect(statement).to_contain_text("Версия тестов 1")
            expect(student.get_by_role("button", name="Обновить условие")).to_be_hidden()
            if mode == "examples":
                student.locator("[data-programming-source-file]").set_input_files({
                    "name": "solution.py", "mimeType": "text/x-python", "buffer": CORRECT.encode(),
                })
            else:
                source.fill(CORRECT)
            expect(source).to_have_value(CORRECT)

            suite = teacher.request.get(suite_url).json()
            suite.pop("version")
            suite["tests"][1]["expected"] = "732\n"
            suite["tests"][0].update(stdin="6\n", expected="7\n")
            response = teacher.request.patch(f"{BASE}/api/homework/{task['id']}", headers=headers(teacher),
                                             data={"description": "Условие новой версии", "programming": suite})
            assert response.ok, response.status

            attempt_url = f"{BASE}/api/student/homework/{recipient}/programming/attempts"

            def send(expected_version, status):
                with student.expect_response(lambda response: response.url == attempt_url
                                              and response.request.method == "POST") as submitted:
                    student.get_by_role("button", name=button, exact=True).click()
                reply = submitted.value
                assert reply.status == status
                assert reply.request.post_data_json == {
                    "source": CORRECT, "mode": mode, "version": expected_version,
                }
                return reply.json()

            assert send(1, 409)["detail"] == (
                "Преподаватель обновил задание. Обновите условие перед повторной отправкой"
            )
            expect(source).to_have_value(CORRECT)
            expect(statement).to_contain_text("Версия тестов 1")
            expect(description).not_to_have_text("Условие новой версии")
            statement.get_by_text("Пример 1").click()
            expect(statement.locator("pre").first).to_have_text("4")
            expect(student.get_by_role("button", name=button, exact=True)).to_be_disabled()
            history = student.request.get(attempt_url).json()
            assert not history["attempts"] and history["recipient_status"] == "ASSIGNED"
            if directory := os.getenv("TF_ASSIGNMENT_EVIDENCE"):
                student.screenshot(path=Path(directory) / f"stale-{mode}.png", full_page=True)

            student.get_by_role("button", name="Обновить условие").click()
            expect(description).to_have_text("Условие новой версии")
            expect(statement).to_contain_text("Версия тестов 2")
            expect(source).to_have_value(CORRECT)
            statement.get_by_text("Пример 1").click()
            expect(statement.locator("pre").first).to_have_text("6")
            attempt = send(2, 202)
            expect(student.locator(STUDENT_VERDICT)).to_contain_text(
                re.compile(r"100/100.*версия тестов 2"), timeout=40000,
            )
            final = student.request.get(f"{attempt_url}/{attempt['id']}").json()
            assert (final["version"], final["status"]) == (2, "accepted")
            assert final["source"] == CORRECT
            print(f"{mode}: stale request rejected, code preserved, version 2 accepted by real runner.", flush=True)
        browser.close()


if __name__ == "__main__":
    main()
