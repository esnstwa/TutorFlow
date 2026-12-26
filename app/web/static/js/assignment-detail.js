(() => {
  "use strict";
  const {json, write, readText, readTestFile} = window.TutorFlowProgramming;
  const fields = ["title", "description", "due_at"];
  const suiteFields = ["function_name", "input_format", "output_format", "constraints"];
  let activeEditor;

  function initFilters(root) {
    const search = root.querySelector("[data-assignment-search]");
    const status = root.querySelector("[data-assignment-status]");
    const rows = [...root.querySelectorAll("[data-recipient-row]")].map((row) => ({
      row, name: row.querySelector("[data-student-name]").textContent.toLocaleLowerCase("ru"),
    }));
    const buttons = root.querySelectorAll("[data-assignment-filter]");
    const empty = root.querySelector("[data-assignment-empty]");
    const reset = root.querySelector("[data-assignment-reset]");
    const table = root.querySelector("[data-assignment-table]");
    const count = root.querySelector("[data-assignment-count]");
    function filter() {
      const terms = search.value.toLocaleLowerCase("ru").trim().split(/\s+/);
      const filtered = Boolean(search.value.trim() || status.value);
      let visible = 0;
      for (const {row, name} of rows) {
        row.hidden = (status.value && row.dataset.recipientRow !== status.value) ||
          !terms.every((term) => name.includes(term));
        if (!row.hidden) visible++;
      }
      buttons.forEach((button) => {
        button.setAttribute("aria-pressed", String(button.dataset.assignmentFilter === status.value));
      });
      table.hidden = !visible;
      empty.hidden = Boolean(visible);
      reset.hidden = !filtered;
      if (!visible && rows.length) {
        root.querySelector("[data-assignment-empty-title]").textContent = search.value.trim() ?
          "Ученики не найдены" : "Нет учеников с таким статусом";
      }
      count.textContent = "Показано " + visible + " из " + rows.length;
    }
    search.addEventListener("input", filter);
    status.addEventListener("change", filter);
    reset.addEventListener("click", () => {
      search.value = status.value = "";
      filter();
      search.focus();
    });
    buttons.forEach((button) => button.addEventListener("click", () => {
      status.value = button.dataset.assignmentFilter;
      filter();
    }));
    filter();
  }

  function initEditor(root) {
    const find = (selector) => root.querySelector(selector);
    const statement = find("[data-assignment-statement]");
    const editor = find("[data-assignment-edit]");
    const programming = editor.hasAttribute("data-programming-edit");
    const form = editor.querySelector("form");
    const inputs = form.elements;
    const fieldset = find("[data-edit-fields]");
    const save = find("[data-save-assignment]");
    const errorBox = find("[data-edit-error]");
    const url = root.dataset.homeworkUrl;
    const tabs = [...editor.querySelectorAll("[role=tab]")];
    let tests = [], selected, original, trigger, revision = 0, saving = false, loadingFile = false;

    function message(text = "") {
      errorBox.textContent = text;
      errorBox.hidden = !text;
    }

    function showTab(tab, focus = false) {
      if (!tab) return;
      for (const button of tabs) {
        const current = button === tab;
        button.setAttribute("aria-selected", String(current));
        button.tabIndex = current ? 0 : -1;
        find("#" + button.getAttribute("aria-controls")).hidden = !current;
      }
      form.scrollTop = 0;
      if (focus) tab.focus();
    }

    function values(names) {
      return Object.fromEntries(names.map((name) => [name, inputs[name].value]));
    }

    function draft() {
      return {
        ...values(fields),
        ...(programming ? {programming: {
          language: "python3.12", ...values(suiteFields),
          function_name: inputs.function_name.value.trim() || null,
          tests: tests.map(({number, public: visibility, stdin, expected}) => ({
            number, public: visibility, stdin, expected,
          })),
        }} : {}),
      };
    }

    const dirty = () => original && JSON.stringify(original) !== JSON.stringify(draft());

    function renderTests(focusSelected = false) {
      const list = find("[data-test-nav]");
      const scroll = list.scrollTop, offset = list.scrollLeft;
      const rows = tests.map((test) => {
        const button = document.createElement("button");
        button.type = "button";
        button.classList.toggle("active", test === selected);
        button.setAttribute("aria-pressed", String(test === selected));
        const name = document.createElement("span");
        const label = document.createElement("strong");
        label.textContent = "Тест " + test.number;
        const visibility = document.createElement("small");
        visibility.textContent = test.public ? "Открытый" : "Скрытый";
        name.append(label, visibility);
        button.append(name);
        button.addEventListener("click", () => {
          selected = test;
          renderTests(true);
        });
        return button;
      });
      list.replaceChildren(...rows);
      list.scrollTop = scroll;
      list.scrollLeft = offset;
      find("[data-edit-test-count]").textContent = tests.length;
      find("[data-insert-test]").disabled = tests.length >= 20;
      find("[data-no-tests]").hidden = Boolean(selected);
      find("[data-test-editor]").hidden = !selected;
      if (!selected) return;
      find("[data-test-heading]").textContent = "Тест " + selected.number;
      inputs.test_visibility.checked = selected.public;
      for (const key of ["stdin", "expected"]) inputs[key].value = selected[key];
      if (focusSelected) rows[tests.indexOf(selected)].focus();
    }

    async function openEdit(button) {
      const opened = ++revision;
      trigger = button;
      original = null;
      loadingFile = false;
      tests = [];
      selected = null;
      form.reset();
      showTab(tabs[0]);
      fieldset.disabled = save.disabled = true;
      message(programming ? "Загружаем тесты…" : "");
      activeEditor = {preventClose};
      editor.showModal();
      try {
        if (programming) {
          const suite = await json(url + "/programming");
          if (opened !== revision || !root.isConnected) return;
          for (const key of suiteFields) inputs[key].value = suite[key] ?? "";
          tests = suite.tests;
          selected = tests[0];
          find("[data-edit-version]").textContent = suite.version;
          renderTests();
        }
        original = draft();
        fieldset.disabled = save.disabled = false;
        message();
      } catch (error) {
        if (opened === revision) message(error.message);
      }
    }

    function preventClose() {
      return saving || (dirty() && !window.confirm("Закрыть окно без сохранения изменений?"));
    }

    function close(dialog) {
      if (dialog !== editor || !preventClose()) dialog.close();
    }

    for (const dialog of [statement, editor]) {
      dialog.querySelectorAll("[data-close-dialog]").forEach((button) => {
        button.addEventListener("click", () => close(dialog));
      });
      dialog.addEventListener("cancel", (event) => {
        event.preventDefault();
        close(dialog);
      });
      let backdropPressed = false;
      const onBackdrop = (event) => {
        if (event.target !== dialog) return false;
        const {left, top, right, bottom} = dialog.getBoundingClientRect();
        return event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom;
      };
      dialog.addEventListener("pointerdown", (event) => { backdropPressed = onBackdrop(event); });
      dialog.addEventListener("click", (event) => {
        if (backdropPressed && onBackdrop(event)) close(dialog);
        backdropPressed = false;
      });
    }
    editor.addEventListener("close", () => {
      revision++;
      activeEditor = null;
      if (trigger?.isConnected) trigger.focus();
    });
    find("[data-open-statement]").addEventListener("click", () => statement.showModal());
    find("[data-open-edit]").addEventListener("click", (event) => openEdit(event.currentTarget));
    find("[data-edit-from-statement]").addEventListener("click", () => {
      statement.close();
      openEdit(find("[data-open-statement]"));
    });
    editor.addEventListener("keydown", (event) => {
      const index = tabs.indexOf(event.target);
      if (index < 0 || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const next = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 :
        (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
      showTab(tabs[next], true);
    });
    tabs.forEach((tab) => tab.addEventListener("click", () => showTab(tab)));

    if (programming) {
      find("[data-insert-test]").addEventListener("click", () => {
        const used = new Set(tests.map((test) => test.number));
        const number = Array.from({length: 20}, (_, index) => index + 1).find((n) => !used.has(n));
        if (!number) return;
        selected = {number, public: true, stdin: "", expected: ""};
        tests.push(selected);
        tests.sort((a, b) => a.number - b.number);
        renderTests(true);
      });
      find("[data-delete-test]").addEventListener("click", () => {
        const position = tests.indexOf(selected);
        tests.splice(position, 1);
        selected = tests[Math.min(position, tests.length - 1)];
        renderTests(Boolean(selected));
        if (!selected) find("[data-insert-test]").focus();
      });
      inputs.test_visibility.addEventListener("change", () => {
        selected.public = inputs.test_visibility.checked;
        const button = find("[data-test-nav] button[aria-pressed=true]");
        button.querySelector("small").textContent = selected.public ? "Открытый" : "Скрытый";
      });
      for (const key of ["stdin", "expected"]) inputs[key].addEventListener("input", () => {
        selected[key] = inputs[key].value;
      });
      editor.querySelectorAll("[data-choose-file]").forEach((button) => {
        button.addEventListener("click", () => {
          if (!loadingFile) find("#" + button.dataset.chooseFile).click();
        });
      });
      editor.querySelectorAll("input[type=file]").forEach((input) => {
        input.addEventListener("change", async () => {
          const file = input.files[0];
          input.value = "";
          if (!file || loadingFile || !original || saving) return;
          loadingFile = save.disabled = true;
          const opened = revision;
          const target = selected;
          const key = input.dataset.assignmentTestFile;
          try {
            if (key) {
              const content = await readText(file, 16_384);
              if (opened !== revision || !tests.includes(target) || saving) return;
              if (content.includes("\0")) throw new Error("Текст не должен содержать нулевой символ.");
              target[key] = content;
              if (target === selected) inputs[key].value = content;
            } else {
              const imported = await readTestFile(file);
              if (opened !== revision || saving) return;
              tests = imported.sort((a, b) => a.number - b.number);
              selected = tests[0];
              renderTests();
            }
            message();
          } catch (error) {
            if (opened === revision) message(error instanceof SyntaxError ? "Некорректный JSON." : error.message);
          } finally {
            if (opened === revision) loadingFile = save.disabled = false;
          }
        });
      });
    }

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (saving || loadingFile || !original) return;
      const payload = draft();
      if (programming && !tests.length) {
        showTab(tabs[1]);
        message("Добавьте хотя бы один тест.");
        return;
      }
      if (!dirty()) {
        editor.close();
        return;
      }
      if (programming && JSON.stringify(payload.programming) === JSON.stringify(original.programming)) {
        delete payload.programming;
      }
      for (const name of fields) {
        if (payload[name] === original[name]) delete payload[name];
      }
      if (payload.due_at === "") payload.due_at = null;
      saving = fieldset.disabled = save.disabled = true;
      message("Сохраняем изменения…");
      try {
        await json(url, write("PATCH", payload));
        saving = false;
        original = null;
        editor.close();
        await window.TutorFlow.navigate(location.href, {replace: true});
        window.TutorFlow.showToast("Задание сохранено");
      } catch (error) {
        saving = fieldset.disabled = save.disabled = false;
        message(error.message);
      }
    });
    form.addEventListener("invalid", (event) => {
      if (tabs.length && event.target.closest("[hidden]")) showTab(tabs[0]);
    }, true);
  }

  function activate() {
    const page = document.querySelector("[data-assignment-detail]");
    if (!page || page.dataset.assignmentReady) return;
    page.dataset.assignmentReady = "true";
    initFilters(page);
    initEditor(page);
  }

  document.addEventListener("tutorflow:before-navigate", (event) => {
    if (activeEditor?.preventClose()) event.preventDefault();
  });
  document.addEventListener("tutorflow:navigated", () => {
    activeEditor = null;
    activate();
  });
  activate();
})();
