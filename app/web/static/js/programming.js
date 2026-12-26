(() => {
  "use strict";
  const find = (root, selector) => root.querySelector(selector);
  const fields = (form) => find(form, "[data-programming-fields]");
  const drafts = new Map();
  const staleVersionMessage = "Преподаватель обновил задание. Обновите условие перед повторной отправкой";
  const originalTestTexts = new WeakMap();

  function setTestText(input, value) {
    input.value = value;
    originalTestTexts.set(input, {original: value, displayed: input.value});
  }

  function testText(input) {
    const saved = originalTestTexts.get(input);
    return saved?.displayed === input.value ? saved.original : input.value;
  }
  const labels = {
    queued: "В очереди", running: "Выполняется", accepted: "Тесты пройдены",
    wrong_answer: "Неверный ответ", syntax_error: "Синтаксическая ошибка",
    runtime_error: "Ошибка выполнения", time_limit_exceeded: "Превышено время",
    memory_limit_exceeded: "Превышена память", output_limit_exceeded: "Слишком большой вывод",
    system_error: "Системная ошибка. Можно отправить решение повторно.",
  };
  const working = (status) => ["queued", "running"].includes(status);

  function node(tag, text = "") {
    const element = document.createElement(tag);
    element.textContent = text;
    return element;
  }

  async function json(url, options) {
    const response = await fetch(url, {cache: "no-store", ...options});
    if (response.redirected) throw new Error("Сессия истекла. Войди снова.");
    const body = await response.json();
    if (!response.ok) {
      const error = new Error(body.detail || "Не удалось выполнить запрос");
      error.status = response.status;
      throw error;
    }
    return body;
  }

  const write = (method, body) => ({
    method, headers: {"Content-Type": "application/json"}, body: JSON.stringify(body),
  });

  async function readText(file, max) {
    if (file.size > max) throw new Error("Файл слишком большой.");
    try {
      return new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
    } catch {
      throw new Error("Выберите текстовый файл в UTF-8.");
    }
  }

  async function readTestFile(file) {
    const rows = JSON.parse(await readText(file, 4_000_000));
    const shape = (row) => row && Object.keys(row).length === 4 &&
      Number.isInteger(row.number) && row.number >= 1 && row.number <= 20 &&
      typeof row.public === "boolean" && [row.stdin, row.expected].every((v) =>
        typeof v === "string" && !v.includes("\0") && new TextEncoder().encode(v).length <= 16_384);
    if (!Array.isArray(rows) || !rows.length || rows.length > 20 ||
        !rows.every(shape) || new Set(rows.map((row) => row.number)).size !== rows.length) {
      throw new Error("Проверьте поля и номера тестов в JSON.");
    }
    return rows;
  }

  function addTest(group, test = {}) {
    const list = find(group, "[data-programming-tests]");
    const numbers = [...list.querySelectorAll("[name=test_number]")].map((el) => Number(el.value));
    if (numbers.length >= 20) throw new Error("Можно добавить до 20 тестов.");
    const row = find(group, "[data-test-template]").content.firstElementChild.cloneNode(true);
    const free = Array.from({length: 20}, (_, i) => i + 1).find((n) => !numbers.includes(n));
    find(row, "[name=test_number]").value = test.number ?? free;
    find(row, "[name=test_public]").checked = test.public ?? true;
    setTestText(find(row, "[name=test_stdin]"), test.stdin ?? "");
    setTestText(find(row, "[name=test_expected]"), test.expected ?? "");
    list.append(row);
    return row;
  }

  function readSuite(form) {
    const group = fields(form);
    const tests = [...group.querySelectorAll("[data-test]")].map((row) => ({
      number: Number(find(row, "[name=test_number]").value),
      public: find(row, "[name=test_public]").checked,
      stdin: testText(find(row, "[name=test_stdin]")),
      expected: testText(find(row, "[name=test_expected]")),
    }));
    if (!tests.length) throw new Error("Добавьте хотя бы один тест.");
    return {
      language: "python3.12", tests,
      function_name: form.elements.function_name?.value.trim() || null,
      input_format: form.elements.input_format.value,
      output_format: form.elements.output_format.value,
      constraints: form.elements.constraints.value,
    };
  }

  function reset(form) {
    const group = fields(form);
    if (!group) return;
    group.hidden = true;
    if (form.elements.function_name) form.elements.function_name.value = "";
    group.disabled = true;
    find(group, "[data-programming-tests]").replaceChildren();
    find(group, "[data-test-message]").textContent = "";
  }

  document.addEventListener("input", (event) => {
    originalTestTexts.delete(event.target);
  });

  document.addEventListener("change", async (event) => {
    const input = event.target;
    if (input.matches("[data-homework-form] [name=kind]")) {
      const group = fields(input.form);
      group.hidden = group.disabled = input.value !== "programming";
      return;
    }
    if (!input.matches("[data-test-file], [data-import-tests]") || !input.files.length) return;
    const group = input.closest("[data-programming-fields]");
    const message = find(group, "[data-test-message]");
    try {
      if (input.dataset.testFile) {
        const target = find(input.closest("[data-test]"), "[name=" + input.dataset.testFile + "]");
        setTestText(target, await readText(input.files[0], 16_384));
        message.textContent = "Текст загружен.";
      } else {
        const rows = await readTestFile(input.files[0]);
        find(group, "[data-programming-tests]").replaceChildren();
        rows.forEach((row) => addTest(group, row));
        message.textContent = "Импортировано тестов: " + rows.length;
      }
    } catch (error) {
      message.textContent = error instanceof SyntaxError ? "Некорректный JSON." : error.message;
    } finally {
      input.value = "";
    }
  });

  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-add-test], [data-remove-test]");
    if (!button) return;
    if (button.matches("[data-remove-test]")) {
      button.closest("[data-test]").remove();
      return;
    }
    const group = button.closest("[data-programming-fields]");
    try {
      find(addTest(group), "[name=test_stdin]").focus();
      find(group, "[data-test-message]").textContent = "";
    } catch (error) {
      find(group, "[data-test-message]").textContent = error.message;
    }
  });

  const syntax = /(#.*)|("""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?)|(\b(?:False|None|True|and|as|assert|async|await|break|class|continue|def|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|nonlocal|not|or|pass|raise|return|try|while|with|yield)\b)|(\b\d+(?:\.\d+)?\b)|(\b(?:bool|dict|enumerate|float|input|int|len|list|map|max|min|print|range|set|sorted|str|sum|tuple|zip)\b)/g;

  function highlightPython(value) {
    const fragment = document.createDocumentFragment();
    let cursor = 0;
    for (const match of value.matchAll(syntax)) {
      fragment.append(value.slice(cursor, match.index));
      const token = node("span", match[0]);
      token.className = ["comment", "string", "keyword", "number", "builtin"][match.slice(1).findIndex(Boolean)];
      fragment.append(token);
      cursor = match.index + match[0].length;
    }
    fragment.append(value.slice(cursor));
    return fragment;
  }

  function activateEditor(source) {
    const highlight = find(source.parentElement, ".programming-highlight");
    const lines = find(source.closest(".programming-editor"), ".programming-lines");
    function resize() {
      highlight.style.width = source.clientWidth + "px";
      highlight.style.height = lines.style.height = source.clientHeight + "px";
      scroll();
    }
    function scroll() {
      highlight.scrollTop = lines.scrollTop = source.scrollTop;
      highlight.scrollLeft = source.scrollLeft;
    }
    function render() {
      highlight.replaceChildren(highlightPython(source.value), "\n");
      lines.textContent = source.value.split("\n").map((_, i) => i + 1).join("\n");
      resize();
    }
    source.addEventListener("input", render);
    source.addEventListener("scroll", scroll);
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(resize).observe(source);
    source.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        source.dataset.releaseTab = "true";
        return;
      }
      if (event.key !== "Tab" && event.key !== "Enter") return;
      if (event.shiftKey || source.dataset.releaseTab) {
        delete source.dataset.releaseTab;
        return;
      }
      const line = source.value.slice(0, source.selectionStart).split("\n").at(-1);
      const indent = line.match(/^[ \t]*/)[0];
      const text = event.key === "Tab" ? "    " : "\n" + indent + (line.trimEnd().endsWith(":") ? "    " : "");
      event.preventDefault();
      source.setRangeText(text, source.selectionStart, source.selectionEnd, "end");
      render();
    });
    render();
    return render;
  }


  function testOutput(target, label, value) {
    target.append(node("strong", label), node("pre", value === "" ? "∅" : value));
  }

  function renderResult(target, attempt) {
    const results = attempt.results;
    const passed = results.filter((row) => row.status === "accepted").length;
    const summary = attempt.score === null ? "" : " · " + passed + " из " + results.length + " · " + attempt.score + "/100";
    const heading = node("p",
      labels[attempt.status] + summary + " · версия тестов " + attempt.version);
    heading.setAttribute("data-attempt-summary", "");
    target.replaceChildren(heading);
    for (const test of results) {
      const row = node("details");
      const title = "Тест " + test.number + (test.public ? "" : " (скрытый)") + " · " + labels[test.status];
      row.append(node("summary", title + (test.elapsed_ms == null ? "" : " · " + test.elapsed_ms + " мс")));
      if (Object.hasOwn(test, "stdin")) {
        testOutput(row, "Вход", test.stdin);
        testOutput(row, "Ожидаемый вывод", test.expected);
        testOutput(row, "Фактический вывод", test.stdout);
        target.append(row);
      } else {
        target.append(node("p", title));
      }
    }
    const source = node("details");
    source.append(node("summary", "Отправленный код"), node("pre", attempt.source));
    target.append(source);
  }

  async function studentSetup(panel, url) {
    const form = find(panel, "form");
    const source = form.elements.source;
    const buttons = [...form.querySelectorAll("button[type=submit]")];
    const notice = find(panel, "[data-programming-notice]");
    const reload = find(panel, "[data-programming-reload]");
    let suite, stale = false;
    const restoreButtons = () => buttons.forEach((button) => {
      button.disabled = !suite?.can_submit || stale || (button.value === "examples" && !suite.tests.length);
    });
    source.value = drafts.get(url) || "";
    const render = activateEditor(source);
    source.addEventListener("input", () => drafts.set(url, source.value));
    find(panel, "[data-programming-source-file]").addEventListener("change", async (event) => {
      const file = event.target.files[0];
      if (!file) return;
      try {
        if (!/\.py$/i.test(file.name)) throw new Error("Выберите файл .py.");
        source.value = await readText(file, 65_536);
        drafts.set(url, source.value);
        render();
        if (!stale) notice.textContent = file.name + " загружен.";
      } catch (error) {
        notice.textContent = error.message;
      } finally {
        event.target.value = "";
      }
    });
    async function loadSuite() {
      const current = await json(url);
      const statement = find(panel, "[data-programming-statement]");
      const description = find(panel.closest("[data-student-homework]"), "[data-programming-description]");
      const contents = document.createDocumentFragment();
      contents.append(node("small", "Версия тестов " + current.version));
      if (current.function_name) {
        contents.append(node("h4", "Решение в виде функции"),
          node("p", "Загрузите файл .py или введите только определение функции. Каждый пример передаётся одним аргументом. Верните результат через return. Ввод и печать выполнит система."),
          node("pre", "def " + current.function_name + "(data):\n    ..."));
      }
      for (const [field, label] of [["input_format", "Входные данные"],
                                    ["output_format", "Выходные данные"], ["constraints", "Ограничения"]]) {
        if (current[field]) contents.append(node("h4", label), node("p", current[field]));
      }
      for (const test of current.tests) {
        const entry = node("details");
        entry.append(node("summary", "Пример " + test.number));
        testOutput(entry, "Вход", test.stdin);
        testOutput(entry, "Вывод", test.expected);
        contents.append(entry);
      }
      description.textContent = current.description || "Описание не добавлено.";
      statement.replaceChildren(contents);
      suite = current;
      stale = false;
      reload.hidden = true;
      restoreButtons();
      form.hidden = !suite.can_submit;
      notice.textContent = suite.can_submit ? "" : suite.completed ?
        "Работа принята преподавателем." : "Автоматическая проверка отключена.";
    }

    await loadSuite();
    reload.addEventListener("click", async () => {
      reload.disabled = true;
      try {
        await loadSuite();
      } catch (error) {
        notice.textContent = error.message;
      } finally {
        reload.disabled = false;
      }
    });
    return {
      restoreButtons,
      version: () => stale ? null : suite.version,
      invalidate() {
        stale = true;
        reload.hidden = false;
        restoreButtons();
      },
    };
  }

  async function activatePanel(panel) {
    if (panel.dataset.programmingReady) return;
    panel.dataset.programmingReady = "true";
    const url = panel.dataset.programmingUrl;
    const status = find(panel, "[data-programming-status]");
    const older = find(panel, "[data-older-attempts]");
    const list = find(panel, "[data-attempts]");
    const result = find(panel, "[data-attempt-result]");
    let selected, detailsKey, displayedId, rendered = "", next, olderRows = [], refreshBusy = false;
    let olderLoaded = false, detailsRequest = 0;
    let attempts = [];
    let assignment;

    async function showAttempt() {
      const row = attempts.find((item) => item.id === selected);
      if (!row) return;
      const key = row.id + row.status;
      if (key === detailsKey) return;
      const request = ++detailsRequest;
      const attemptUrl = url + "/attempts/" + row.id;
      if (displayedId !== row.id) result.replaceChildren(node("p", "Загружаем попытку…"));
      const attempt = await json(attemptUrl);
      if (request !== detailsRequest || selected !== row.id || !panel.isConnected) return;
      detailsKey = attempt.id + attempt.status;
      displayedId = attempt.id;
      renderResult(result, attempt);
    }

    async function refresh() {
      if (refreshBusy || !panel.isConnected) return;
      refreshBusy = true;
      try {
        const history = await json(url + "/attempts");
        const recentIds = new Set(history.attempts.map((row) => row.id));
        attempts = [...history.attempts, ...olderRows.filter((row) => !recentIds.has(row.id))];
        if (!olderLoaded) next = history.next;
        older.hidden = !next;
        selected ??= attempts[0]?.id;
        status.textContent = attempts.length ? "" : "Попыток пока нет.";
        const key = JSON.stringify([attempts, selected]);
        if (key !== rendered) {
          list.replaceChildren(...attempts.map((row) => {
            const time = new Intl.DateTimeFormat("ru", {dateStyle: "short", timeStyle: "short"})
              .format(new Date(row.created_at));
            const button = node("button", time + " · " +
              (row.mode === "examples" ? "Примеры" : "Решение") + " · " + labels[row.status]);
            button.type = "button";
            button.className = "dashboard-secondary";
            button.dataset.attemptId = row.id;
            button.setAttribute("aria-pressed", String(selected === row.id));
            return button;
          }));
          rendered = key;
        }
        if (history.recipient_status === "COMPLETED" && assignment) {
          find(panel, "form").hidden = true;
          find(panel, "[data-programming-notice]").textContent = "Работа принята преподавателем.";
        }
        await showAttempt();
      } catch (error) {
        status.textContent = error.message;
      } finally {
        refreshBusy = false;
      }
    }

    list.addEventListener("click", (event) => {
      const button = event.target.closest("[data-attempt-id]");
      if (!button) return;
      selected = button.dataset.attemptId;
      list.querySelectorAll("button").forEach((item) => item.setAttribute("aria-pressed", String(item === button)));
      showAttempt().catch((error) => { status.textContent = error.message; });
    });
    older.addEventListener("click", async () => {
      if (!next) return;
      older.disabled = true;
      try {
        const history = await json(url + "/attempts?before=" + encodeURIComponent(next));
        olderLoaded = true;
        olderRows.push(...history.attempts);
        next = history.next;
        older.hidden = !next;
        await refresh();
      } catch (error) {
        status.textContent = error.message;
      } finally {
        older.disabled = false;
      }
    });
    try {
      assignment = await studentSetup(panel, url);
    } catch (error) {
      find(panel, "[data-programming-notice]").textContent = error.message;
    }
    const form = find(panel, "form");
    const notice = find(panel, "[data-programming-notice]");
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const version = assignment?.version();
      if (version == null) return;
      const code = form.elements.source.value;
      const mode = event.submitter?.value || "full";
      form.querySelectorAll("button").forEach((button) => { button.disabled = true; });
      try {
        notice.textContent = "Отправляем код…";
        const attempt = await json(url + "/attempts", write("POST", {mode, source: code, version}));
        selected = attempt.id;
        notice.textContent = "";
        result.replaceChildren(node("p", labels.queued));
        await refresh();
      } catch (error) {
        notice.textContent = error.message;
        if (error.status === 409 && error.message === staleVersionMessage) assignment.invalidate();
      } finally {
        assignment.restoreButtons();
      }
    });
    async function poll() {
      if (!panel.isConnected) return;
      await refresh();
      setTimeout(poll, attempts.some((item) => working(item.status)) ? 1500 : 8000);
    }
    poll();
  }

  window.TutorFlowProgramming = {
    readSuite, reset, highlightPython, labels, json, write, working, readText, readTestFile,
    saveDraft(root) {
      const panel = find(root, "[data-programming-panel]");
      const source = panel && find(panel, "[name=source]");
      if (source) drafts.set(panel.dataset.programmingUrl, source.value);
    },
  };
  const initPanels = () => document.querySelectorAll("[data-programming-panel]").forEach(activatePanel);
  initPanels();
  document.addEventListener("tutorflow:navigated", initPanels);
  const assignmentPanel = document.querySelector("[data-assignment-panel]");
  if (assignmentPanel) new MutationObserver(initPanels).observe(assignmentPanel, {childList: true});
})();
