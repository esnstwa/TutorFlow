(() => {
  "use strict";

  const {highlightPython, labels, json, write, working} = window.TutorFlowProgramming;
  const verdict = (status) => ({accepted: "Все тесты пройдены", system_error: "Системная ошибка"})[status] || labels[status];
  const tone = (status) => status === "accepted" ? "green" :
    working(status) || status === "wrong_answer" ? "amber" : "red";
  const modeName = (mode) => mode === "examples" ? "Запуск примеров" : "Отправленное решение";
  const date = new Intl.DateTimeFormat("ru", {dateStyle: "short", timeStyle: "short"});
  const value = (text) => text === "" ? "∅" : text ?? "—";

  function element(tag, text, className = "") {
    const node = document.createElement(tag);
    node.textContent = text;
    node.className = className;
    return node;
  }

  function chip(node, text, color) {
    node.className = "chip " + color;
    node.replaceChildren(element("span", "", "dot"), text);
  }

  function init(root) {
    if (root.dataset.programmingReady) return;
    root.dataset.programmingReady = "true";

    const find = (selector) => root.querySelector(selector);
    const dialog = find("[data-review-history]");
    const historyUrl = root.dataset.historyUrl;
    const historyRows = find("[data-history-rows]");
    const historyMessage = find("[data-history-message]");
    const more = find("[data-history-more]");
    const testList = find("[data-test-list]");
    const toggleTests = find("[data-toggle-tests]");
    const reviewForm = find("[data-programming-decision]");
    const reviewNote = find("[data-decision-note]");
    const errorBox = find("[data-review-error]");
    const description = find("[data-review-description]");
    const testEmpty = find("[data-test-empty]");
    const currentDescription = description.textContent;
    const progress = find("[data-progress]");
    let history, selected, pinned, detail, next, toastTimer;
    let mode = "all", detailRequest = 0, historyRequest = 0, saving = false, decisionError = "";

    function updateDecision() {
      const current = history?.latest_solution;
      const isHistorical = Boolean(selected && current?.id !== selected.id);
      const enabled = history?.review_available && detail?.id === current?.id &&
        detail?.id === selected?.id && !working(detail?.status) && !saving;
      Array.from(reviewForm.elements).forEach((control) => { control.disabled = !enabled; });
      reviewNote.textContent = decisionError || (saving ? "Сохраняем решение…" :
        isHistorical ? "Выберите последнее отправленное решение для принятия или возврата." :
        working(selected?.status) ? "Решение преподавателя доступно после автоматической проверки." : "");
      reviewNote.hidden = !reviewNote.textContent;
    }

    function updateCounts(data) {
      const count = find("[data-history-count]");
      count.textContent = data.counts.all;
      count.hidden = !data.counts.all;
      root.querySelectorAll("[data-history-filter]").forEach((button) => {
        const badge = button.querySelector("span");
        badge.textContent = data.counts[button.dataset.historyFilter];
        badge.hidden = false;
      });
    }

    function updateSummary(attempt, message) {
      const results = attempt?.results ?? [];
      const score = attempt?.score ?? null;
      const color = attempt && message !== "Загрузка…" ? tone(attempt.status) : "gray";
      chip(find("[data-auto-status]"), message || verdict(attempt.status), color);
      const scoreMetric = find("[data-score]");
      const passedMetric = find("[data-passed]");
      scoreMetric.replaceChildren(score == null ? "—" : String(score));
      if (score != null) scoreMetric.append(element("span", " / 100"));
      const hasTests = results.length || score != null;
      passedMetric.replaceChildren(hasTests ? String(results.filter((row) => row.status === "accepted").length) : "—");
      if (hasTests) passedMetric.append(element("span", " / " + results.length));
      for (const metric of [scoreMetric, passedMetric]) {
        metric.classList.toggle("pending", score == null && !results.length);
        metric.classList.toggle("bad", color === "red" || attempt?.status === "wrong_answer");
      }
      if (score == null) progress.removeAttribute("aria-valuenow");
      else progress.setAttribute("aria-valuenow", score);
      progress.firstElementChild.style.width = (score ?? 0) + "%";
      progress.firstElementChild.className = color === "red" ? "bad" : color === "amber" ? "partial" : "";
      find("[data-attempt-meta]").replaceChildren(...(attempt ? [
        modeName(attempt.mode), "Версия тестов v" + attempt.version, date.format(new Date(attempt.created_at)),
      ].map((text) => element("span", text)) : []));
    }

    function renderTests(attempt, keepExpanded) {
      const open = keepExpanded ? new Set(Array.from(testList.querySelectorAll("details[open]"),
        (item) => item.dataset.testNumber)) : new Set();
      const results = attempt?.results ?? [];
      const template = find("[data-test-template]");
      testList.replaceChildren(...results.map((test) => {
        const item = template.content.firstElementChild.cloneNode(true);
        item.dataset.testNumber = test.number;
        item.open = open.has(String(test.number));
        item.querySelector(".testname").textContent = "Тест " + test.number;
        item.querySelector(".chip").textContent = test.public ? "Открытый" : "Скрытый";
        const time = item.querySelector(".testtime");
        time.textContent = test.elapsed_ms == null ? "" : test.elapsed_ms + " мс";
        const status = item.querySelector(".teststatus");
        status.textContent = test.status === "accepted" ? "Пройден" : verdict(test.status);
        status.classList.toggle("fail", test.status !== "accepted");
        item.querySelectorAll("[data-test-value]").forEach((field) => {
          field.textContent = value(test[field.dataset.testValue]);
        });
        return item;
      }));
      const count = find("[data-test-count]");
      count.textContent = results.length;
      count.hidden = !results.length;
      testEmpty.hidden = Boolean(results.length);
      toggleTests.hidden = !results.length;
      toggleTests.textContent = "Развернуть все";
      testEmpty.textContent = working(attempt?.status) ? "Результаты появятся после проверки." :
        attempt?.status === "system_error" ? "Автопроверка не сформировала результаты тестов." : "Результатов пока нет.";
    }

    async function showAttempt(row, verifyPending = false) {
      selected = row;
      updateDecision();
      if (!row || (!verifyPending && detail?.id === row.id && detail.status === row.status)) return;
      const request = ++detailRequest;
      const url = historyUrl + "/" + row.id;
      if (detail?.id !== row.id) {
        detail = null;
        updateSummary(row, working(row.status) ? verdict(row.status) : "Загрузка…");
        find("[data-code-card]").hidden = true;
        renderTests(row, false);
      }
      try {
        const attempt = await json(url);
        if (!root.isConnected || request !== detailRequest) return;
        const keepExpanded = detail?.id === attempt.id;
        selected = detail = attempt;
        const statement = attempt.statement;
        description.textContent = statement.description ?? currentDescription;
        find("[data-statement-fallback]").hidden = statement.description != null;
        find("[data-statement-version]").textContent = "v" + attempt.version;
        root.querySelectorAll("[data-review-statement-field]").forEach((field) => {
          const text = statement[field.dataset.reviewStatementField];
          field.querySelector("p").textContent = text;
          field.hidden = !text;
        });
        find("[data-review-example]").hidden = !statement.example;
        find("[data-example-input]").textContent = value(statement.example?.stdin);
        find("[data-example-output]").textContent = value(statement.example?.expected);
        updateSummary(attempt);
        find("[data-code]").replaceChildren(highlightPython(attempt.source));
        find("[data-code-lines]").textContent = attempt.source.split("\n").map((_, index) => index + 1).join("\n");
        find("[data-source-download]").href = url + "/source";
        find("[data-code-card]").hidden = false;
        if (!keepExpanded) {
          const code = find(".code-scroll");
          code.scrollLeft = code.scrollTop = 0;
        }
        renderTests(attempt, keepExpanded);
        errorBox.hidden = true;
      } catch (error) {
        if (request !== detailRequest) return;
        errorBox.textContent = error.message;
        errorBox.hidden = false;
      }
      updateDecision();
    }

    async function refresh() {
      try {
        history = await json(historyUrl);
        if (!root.isConnected) return;
        updateCounts(history);
        errorBox.hidden = true;
        chip(find("[data-review-status]"), history.recipient_label,
          ({COMPLETED: "green", REVISION_REQUIRED: "amber"})[history.recipient_status] || "gray");
        const row = pinned ? history.attempts.find((item) => item.id === pinned) || selected :
          history.latest_solution || history.attempts[0];
        if (!row) {
          updateSummary(null, "Проверок пока нет");
          renderTests(null, false);
        }
        await showAttempt(row, pinned && working(row?.status) && !history.attempts.some((item) => item.id === pinned));
      } catch (error) {
        errorBox.textContent = error.message;
        errorBox.hidden = false;
        history = null;
        updateDecision();
      }
    }

    async function poll() {
      if (!root.isConnected) return;
      await refresh();
      setTimeout(poll, working(history?.latest_solution?.status) || working(selected?.status) ? 1200 : 6500);
    }

    async function loadHistory(append = false) {
      const request = ++historyRequest;
      const params = new URLSearchParams();
      if (mode !== "all") params.set("mode", mode);
      if (append) params.set("before", next);
      else {
        historyRows.replaceChildren();
        historyMessage.textContent = "Загружаем историю…";
        historyMessage.hidden = false;
        more.hidden = true;
      }
      more.disabled = true;
      try {
        const data = await json(historyUrl + "?" + params);
        if (request !== historyRequest) return;
        updateCounts(data);
        historyMessage.textContent = "В этой категории пока нет проверок.";
        historyMessage.hidden = Boolean(data.attempts.length || append);
        for (const row of data.attempts) {
          const button = element("button", "", "historyrow");
          button.type = "button";
          button.dataset.attemptId = row.id;
          button.setAttribute("aria-current", String(selected?.id === row.id));
          const title = element("div", "");
          const latest = data.latest_solution?.id === row.id ? " · Последняя сдача" : "";
          title.append(element("strong", modeName(row.mode) + " · " + date.format(new Date(row.created_at))),
            element("div", "Версия тестов v" + row.version + latest, "histmeta"));
          const result = element("div", "", "histresult");
          result.append(element("span", verdict(row.status), "chip " + tone(row.status)),
            element("small", row.score == null ? "—" : row.score + " / 100"));
          button.append(title, result);
          button.addEventListener("click", () => {
            pinned = data.latest_solution?.id === row.id ? null : row.id;
            decisionError = "";
            dialog.close();
            showAttempt(row);
          });
          historyRows.append(button);
        }
        next = data.next;
        more.hidden = !next;
      } catch (error) {
        if (request !== historyRequest) return;
        historyMessage.textContent = error.message;
        historyMessage.hidden = false;
      } finally {
        if (request === historyRequest) more.disabled = false;
      }
    }

    find("[data-open-history]").addEventListener("click", () => {
      dialog.showModal();
      find("[data-close-history]").focus();
      loadHistory();
    });
    find("[data-close-history]").addEventListener("click", () => dialog.close());
    dialog.addEventListener("click", (event) => {
      if (event.target !== dialog) return;
      const bounds = dialog.getBoundingClientRect();
      if (event.clientX < bounds.left || event.clientX > bounds.right ||
          event.clientY < bounds.top || event.clientY > bounds.bottom) dialog.close();
    });
    dialog.addEventListener("close", () => find("[data-open-history]").focus());
    dialog.addEventListener("click", (event) => {
      const button = event.target.closest("[data-history-filter]");
      if (!button || mode === button.dataset.historyFilter) return;
      mode = button.dataset.historyFilter;
      dialog.querySelectorAll("[data-history-filter]").forEach((item) => {
        item.setAttribute("aria-pressed", String(item === button));
      });
      find(".modalbody").scrollTop = 0;
      loadHistory();
    });
    more.addEventListener("click", () => loadHistory(true));

    testList.addEventListener("toggle", () => {
      toggleTests.textContent = testList.querySelector("details:not([open])") ? "Развернуть все" : "Свернуть все";
    }, true);
    toggleTests.addEventListener("click", () => {
      const expand = Boolean(testList.querySelector("details:not([open])"));
      testList.querySelectorAll("details").forEach((item) => { item.open = expand; });
    });

    find("[data-copy-source]").addEventListener("click", async () => {
      if (!detail) return;
      const toast = find("[data-review-toast]");
      try {
        await navigator.clipboard.writeText(detail.source);
        toast.textContent = "Код скопирован";
      } catch {
        toast.textContent = "Не удалось скопировать код. Его можно скачать в .py.";
      }
      toast.hidden = false;
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => { toast.hidden = true; }, 2500);
    });

    reviewForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (saving || !event.submitter || detail?.id !== history?.latest_solution?.id ||
          detail?.id !== selected?.id || !history?.review_available || working(detail?.status)) return;
      const payload = {
        action: event.submitter.value,
        teacher_comment: reviewForm.elements.teacher_comment.value,
        programming_attempt_id: detail.id,
      };
      saving = true;
      decisionError = "";
      updateDecision();
      try {
        await json("/api/homework-recipients/" + root.dataset.recipientId + "/reviews", write("POST", payload));
        location.reload();
      } catch (error) {
        saving = false;
        decisionError = error.message;
        await refresh();
        updateDecision();
      }
    });

    poll();
  }

  const activate = () => document.querySelectorAll("[data-programming-teacher]").forEach(init);
  activate();
  document.addEventListener("tutorflow:navigated", activate);
})();
