"""Run against the disposable browser-test stand with linked demo accounts.

Set TF_REVIEW_PASSWORD in the process environment. The script briefly stops the
dispatcher in the dedicated tutorflow-programming-audit project to observe queuing.
Requires Playwright and Microsoft Edge.
"""
import os
from pathlib import Path
import re
import subprocess
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

BASE = "http://127.0.0.1:8078"
PROJECT = "tutorflow-programming-audit"
PARTIAL = "import time\nif True:\n    time.sleep(2)\n    print(int(input()) + 1)"
CORRECT = "print(int(input()) + 1)"
STATEMENT = "Считай целое число.\nНапечатай число на единицу больше."
STUDENT_VERDICT = "[data-attempt-summary]"
VERDICTS = "[data-auto-status]"


def login(page, email):
    page.goto(BASE + "/login")
    page.locator("input[type=email]").fill(email)
    page.locator("input[type=password]").fill(os.environ["TF_REVIEW_PASSWORD"])
    page.get_by_role("button", name="Войти", exact=True).click()
    expect(page).not_to_have_url(re.compile("/login"))


def headers(page):
    return {"Origin": BASE, "X-CSRF-Token": page.locator('meta[name="csrf-token"]').get_attribute("content")}


def create(teacher, title, *, programming=True):
    data = {"title": title, "description": STATEMENT, "recipient_ids": [1]}
    if programming:
        data.update(kind="programming", programming={
            "input_format": "Одно целое число", "output_format": "Одно число",
            "constraints": "От 0 до 1000",
            "tests": [
                {"number": 1, "public": True, "stdin": "4\n", "expected": "5\n"},
                {"number": 2, "public": False, "stdin": "731\n", "expected": "733\n"},
            ],
        })
    response = teacher.request.post(BASE + "/api/homework", data=data, headers=headers(teacher))
    assert response.ok, response.status
    return response.json()["homework"]


def submit(student, code):
    student.locator("#python-source").fill(code)
    with student.expect_response(lambda response: response.url.endswith("/programming/attempts")
                                 and response.request.method == "POST") as submitted:
        student.get_by_role("button", name="Отправить решение").click()
    assert submitted.value.status == 202
    return submitted.value.json()["id"]


def dispatcher(action):
    subprocess.run(["docker", "compose", "-p", PROJECT, "--profile", "programming",
                    action, "programming-dispatcher"], check=True, timeout=30)


def notification(teacher, title, *, all_events=False):
    teacher.goto(BASE + "/dashboard")
    teacher.evaluate("window.reviewDocumentMarker = true")
    if all_events:
        teacher.get_by_role("link", name="Все события").click()
    target = teacher.locator("a[data-spa].dashboard-attention-row").filter(has_text=title).first
    target.click()
    expect(teacher.locator("[data-review-page]")).to_be_visible()
    assert teacher.evaluate("window.reviewDocumentMarker === true"), "expected SPA navigation"


def capture(page, name):
    if directory := os.getenv("TF_REVIEW_EVIDENCE"):
        page.screenshot(path=Path(directory) / (name + ".png"), full_page=not page.get_by_role("dialog").is_visible())


def check_test(page, number, values, verdict):
    details = page.locator(f"[data-test-number='{number}']")
    details.locator("summary").click()
    expect(details.locator("summary")).to_have_text(re.compile(fr"\d+ мс\s*{verdict}"))
    assert [text.strip() for text in details.locator("pre").all_text_contents()] == values
    for pre in details.locator("pre").all():
        expect(pre).to_be_visible()


def select(page, attempt_id):
    page.locator("[data-open-history]").click()
    page.locator(f"[data-attempt-id='{attempt_id}']").click()


def assert_summary(page, score, passed, version):
    expect(page.locator("[data-score]")).to_have_text(f"{score} / 100")
    expect(page.locator("[data-passed]")).to_have_text(passed)
    expect(page.locator("[data-statement-version]")).to_have_text(f"v{version}")


def large_history(teacher):
    title = "Сумма чисел в диапазоне"
    code = "def solve():\n    start, end = map(int, input().split())\n    print(sum(range(start, end + 1)))\n\n"
    code += "".join(f"# Строка {n} " + "x" * 155 + "\n" for n in range(1, 142))
    code += "\nsolve()\n"
    data = {"kind": "programming", "title": title,
            "description": "Даны два целых числа A и B. Найдите сумму всех чисел от A до B включительно.",
            "recipient_ids": [1], "programming": {
                "input_format": "Два целых числа A и B через пробел.",
                "output_format": "Одно целое число — сумма диапазона.",
                "constraints": "−10⁶ ≤ A ≤ B ≤ 10⁶",
                "tests": [{"number": n, "public": n <= 3, "stdin": f"1 {n}\n",
                           "expected": f"{n * (n + 1) // 2}\n"} for n in range(1, 21)],
            }}
    response = teacher.request.post(BASE + "/api/homework", data=data, headers=headers(teacher))
    assert response.ok, response.status
    recipient = response.json()["homework"]["recipients"][0]["id"]
    # Seed only the disposable audit database to check UI states at scale.
    fixture = f"""
from datetime import timedelta
from app.core.database import SessionLocal
from app.models import HomeworkRecipient, HomeworkSubmission
from app.programming.models import Attempt
from app.programming.schemas import RUNTIME_VERSION
from app.programming.service import latest_suite, now
with SessionLocal() as db:
    recipient = db.get(HomeworkRecipient, {recipient})
    suite = latest_suite(db, recipient.homework_id)
    for n in range(40):
        mode = "examples" if n % 2 == 0 else "full"
        status = {{0: "runtime_error", 1: "system_error"}}.get(n, "accepted")
        at = now() - timedelta(minutes=40 - n)
        results = [] if status == "system_error" else [
            dict(number=t.number, status=status, stdout=t.expected if status == "accepted" else "",
                 elapsed_ms=15 + t.number, exit_code=0 if status == "accepted" else 1)
            for t in suite.tests if t.public or mode == "full"
        ]
        submission_id = None
        if n == 39:
            submission = HomeworkSubmission(recipient=recipient, created_at=at, updated_at=at)
            db.add(submission)
            recipient.status, recipient.submitted_at = "SUBMITTED", at
            db.flush()
            submission_id = submission.id
        db.add(Attempt(recipient_id=recipient.id, submission_id=submission_id, suite_id=suite.id,
                       source={ascii(code)} + f"# {{n}}",
                       mode=mode, runtime=RUNTIME_VERSION, status=status, created_at=at, available_at=at,
                       finished_at=at, score={{"accepted": 100, "runtime_error": 0}}.get(status), results=results))
    db.commit()
"""
    subprocess.run(["docker", "exec", "-i", f"{PROJECT}-web-1", "python", "-"],
                   input=fixture.encode(), check=True, timeout=30)
    teacher.set_viewport_size({"width": 1440, "height": 1050})
    teacher.goto(f"{BASE}/homework-recipients/{recipient}")
    expect(teacher.locator("[data-code]")).to_contain_text("# 39")
    expect(teacher.locator("[data-test-list] details")).to_have_count(20)
    expect(teacher.locator("[data-test-list] details[open]")).to_have_count(0)
    assert teacher.locator(".code-scroll").evaluate("(el) => el.scrollHeight > el.clientHeight")
    assert teacher.locator(".code-scroll").evaluate("(el) => el.scrollWidth > el.clientWidth")
    expect(teacher.locator("[data-history-rows] button")).to_have_count(0)
    expect(teacher.get_by_role("button", name="Принять работу")).to_be_enabled()
    capture(teacher, "06-desktop")
    teacher.get_by_role("button", name="Развернуть все").click()
    expect(teacher.locator("[data-test-list] details[open]")).to_have_count(20)
    teacher.get_by_role("button", name="Свернуть все").click()
    expect(teacher.locator("[data-test-list] details[open]")).to_have_count(0)
    teacher.locator("[data-open-history]").click()
    dialog = teacher.get_by_role("dialog")
    expect(dialog.locator("[data-history-filter=all]")).to_contain_text("40")
    expect(dialog.locator("[data-history-filter=full]")).to_contain_text("20")
    expect(dialog.locator("[data-history-filter=examples]")).to_contain_text("20")
    expect(dialog.locator(".historyrow")).to_have_count(20)
    assert dialog.locator(".modalbody").evaluate("(el) => el.scrollHeight > el.clientHeight")
    capture(teacher, "07-history")
    dialog.locator("[data-history-more]").click()
    expect(dialog.locator(".historyrow")).to_have_count(40)
    dialog.get_by_role("button", name=re.compile("Ошибка выполнения")).click()
    expect(dialog).to_be_hidden()
    expect(teacher.locator(VERDICTS)).to_have_text("Ошибка выполнения")
    expect(teacher.locator("[data-code]")).to_contain_text("# 0")
    expect(teacher.locator("[data-test-list] details")).to_have_count(3)
    expect(teacher.get_by_role("button", name="Принять работу")).to_be_disabled()
    teacher.locator("[data-open-history]").click()
    dialog.locator("[data-history-filter=full]").click()
    expect(dialog.locator(".historyrow")).to_have_count(20)
    expect(dialog.locator("[data-history-more]")).to_be_hidden()
    dialog.get_by_role("button", name=re.compile("Системная ошибка")).click()
    expect(teacher.locator(VERDICTS)).to_have_text("Системная ошибка")
    expect(teacher.locator("[data-test-empty]")).to_be_visible()
    capture(teacher, "08-system-error")
    teacher.set_viewport_size({"width": 390, "height": 844})
    teacher.locator("[data-open-history]").click()
    dialog.locator("[data-history-filter=examples]").click()
    expect(dialog.locator(".historyrow")).to_have_count(20)
    assert dialog.evaluate("(el) => el.getBoundingClientRect().width <= innerWidth")
    capture(teacher, "09-mobile-history")
    teacher.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(teacher.locator("[data-open-history]")).to_be_focused()
    teacher.reload()
    expect(teacher.locator("[data-test-list] details")).to_have_count(20)
    assert teacher.evaluate("document.documentElement.scrollWidth <= innerWidth")
    teacher.locator("[data-test-number='1'] summary").click()
    capture(teacher, "10-mobile")
    print("40 attempts, all filters, pagination, 20 tests, long code, runtime/system errors and 390px layout verified.",
          flush=True)


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        teacher = browser.new_page(viewport={"width": 1280, "height": 900}, accept_downloads=True, permissions=["clipboard-read", "clipboard-write"])
        student = browser.new_page()
        login(teacher, "teacher@example.com")
        login(student, "student@example.com")

        title = "Проверка кабинета " + uuid4().hex[:8]
        task = create(teacher, title)
        recipient = task["recipients"][0]["id"]
        student_url = f"{BASE}/student/homework/{recipient}"
        dispatcher("stop")
        try:
            student.goto(student_url)
            first = submit(student, PARTIAL)
            teacher.goto(f"{BASE}/assignments/{task['id']}")
            teacher.locator(f"a[href$='/homework-recipients/{recipient}']").click()
            expect(teacher.locator(VERDICTS)).to_contain_text("В очереди")
            expect(teacher.get_by_text("Решение преподавателя", exact=True)).to_be_visible()
            expect(teacher.get_by_role("button", name="Принять работу")).to_be_disabled()
            expect(teacher.locator("[data-code]")).to_contain_text("import time")
            capture(teacher, "01-queued")
        finally:
            dispatcher("start")

        expect(teacher.locator(VERDICTS)).to_contain_text("Выполняется", timeout=25000)
        capture(teacher, "02-running")
        expect(student.locator(STUDENT_VERDICT)).to_contain_text("1 из 2 · 50/100", timeout=40000)
        expect(teacher.locator(VERDICTS)).to_contain_text("Неверный ответ", timeout=25000)

        notification(teacher, title, all_events=True)
        assert_summary(teacher, 50, "1 / 2", 1)
        expect(teacher.get_by_role("heading", name="Условие задачи")).to_be_visible()
        assert teacher.locator("[data-review-description]").text_content() == STATEMENT
        expect(teacher.get_by_text("Одно целое число", exact=True)).to_be_visible()
        expect(teacher.get_by_text("Одно число", exact=True)).to_be_visible()
        expect(teacher.get_by_text("От 0 до 1000", exact=True)).to_be_visible()
        expect(teacher.locator(".programming-code")).to_have_text(re.compile(r"import time"))
        expect(teacher.locator(".programming-code .keyword").first).to_have_text("import")
        expect(teacher.locator("[data-test-list] details[open]")).to_have_count(0)
        teacher.locator("[data-copy-source]").click()
        expect(teacher.locator("[data-review-toast]")).to_have_text("Код скопирован")
        assert teacher.evaluate("navigator.clipboard.readText()").replace("\r\n", "\n") == PARTIAL
        check_test(teacher, 1, ["4", "5", "5"], "Пройден")
        check_test(teacher, 2, ["731", "733", "732"], "Неверный ответ")
        with teacher.expect_download() as downloaded:
            teacher.get_by_role("link", name="Скачать .py").click()
        assert downloaded.value.suggested_filename == "solution.py"
        assert downloaded.value.path().read_bytes() == PARTIAL.encode()
        capture(teacher, "03-notification-results-and-code")
        print("SPA notification: complete statement, syntax, download, verdict and both test results are visible.", flush=True)

        student_result = student.locator("[data-attempt-result]")
        expect(student_result.get_by_text("Тест 2 (скрытый) · Неверный ответ", exact=True)).to_be_visible()
        for hidden_value in ("731", "733", "732"):
            expect(student_result).not_to_contain_text(hidden_value)
        source_url = f"{BASE}/api/homework-recipients/{recipient}/programming/attempts/{first}/source"
        assert student.request.get(source_url).status == 403
        capture(student, "04-student-hidden-test")

        teacher.get_by_role("textbox", name="Комментарий преподавателя").fill("Проверь второй случай.")
        teacher.get_by_role("button", name="На доработку").click()
        expect(teacher.locator("[data-review-status]")).to_have_text("На доработке")
        expect(teacher.get_by_text("Проверь второй случай.", exact=True)).to_be_visible()
        student.reload()
        expect(student.locator(".assignment-feedback").get_by_text("Проверь второй случай.", exact=True)).to_be_visible()

        old_suite = teacher.request.get(f"{BASE}/api/homework/{task['id']}/programming").json()
        old_suite.pop("version")
        old_suite["input_format"] = "Целое число в одной строке"
        old_suite["tests"][1]["expected"] = "732\n"
        patch = teacher.request.patch(f"{BASE}/api/homework/{task['id']}",
                                      headers=headers(teacher), data={"programming": old_suite, "description": "Условие новой версии"})
        assert patch.ok, patch.status
        second = submit(student, CORRECT)
        expect(student.locator(STUDENT_VERDICT)).to_contain_text("2 из 2 · 100/100", timeout=40000)

        notification(teacher, title)
        assert_summary(teacher, 100, "2 / 2", 2)
        expect(teacher.get_by_text("Целое число в одной строке", exact=True)).to_be_visible()
        expect(teacher.locator("[data-review-description]")).to_have_text("Условие новой версии")
        select(teacher, first)
        expect(teacher.get_by_role("button", name="Принять работу")).to_be_disabled()
        assert_summary(teacher, 50, "1 / 2", 1)
        expect(teacher.get_by_text("Одно целое число", exact=True)).to_be_visible()
        check_test(teacher, 2, ["731", "733", "732"], "Неверный ответ")
        select(teacher, second)
        assert_summary(teacher, 100, "2 / 2", 2)
        check_test(teacher, 2, ["731", "732", "732"], "Пройден")
        teacher.get_by_role("textbox", name="Комментарий преподавателя").fill("Решение принято.")
        teacher.get_by_role("button", name="Принять работу").click()
        expect(teacher.locator("[data-review-status]")).to_have_text("Выполнено")
        expect(teacher.locator(VERDICTS)).to_contain_text("Все тесты пройдены")
        expect(teacher.get_by_text("Решение принято.", exact=True)).to_be_visible()
        capture(teacher, "05-accepted")
        print("Older attempt and test version preserved. Revision and manual acceptance verified.", flush=True)

        title = "Обычная работа " + uuid4().hex[:8]
        regular = create(teacher, title, programming=False)
        student.goto(f"{BASE}/student/homework/{regular['recipients'][0]['id']}")
        student.locator("[data-student-submission-form] [name=comment]").fill("Текст обычной сдачи")
        student.locator("[data-student-submit]").click()
        expect(student.get_by_text("Ответ на проверке", exact=True)).to_be_visible()
        notification(teacher, title, all_events=True)
        expect(teacher.get_by_text("Текст обычной сдачи", exact=True)).to_be_visible()
        expect(teacher.locator("[data-programming-teacher]")).to_have_count(0)
        teacher.get_by_role("button", name="Принять работу").click()
        expect(teacher.locator("[data-review-status]")).to_have_text("Выполнено")
        print("Ordinary homework submission and review still work through notifications.", flush=True)
        large_history(teacher)
        browser.close()


if __name__ == "__main__":
    main()
