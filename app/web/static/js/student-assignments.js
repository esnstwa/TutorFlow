(() => {
  "use strict";
  const workspace = document.querySelector("[data-assignment-workspace]");
  if (!workspace) return;

  const detail = workspace.querySelector("[data-assignment-detail]");
  const panel = workspace.querySelector("[data-assignment-panel]");
  const back = workspace.querySelector("[data-assignment-back]");
  const search = workspace.querySelector("[data-assignment-search]");
  const empty = workspace.querySelector("[data-assignment-empty]");
  const groups = [...workspace.querySelectorAll("[data-assignment-group]")];
  const filters = [...workspace.querySelectorAll("[data-assignment-filter]")];
  const links = [...workspace.querySelectorAll(".assignment-row")];
  const drafts = new Map();
  const mobile = matchMedia("(max-width: 700px)");
  const normalize = (text) => text.toLocaleLowerCase("ru").replaceAll("ё", "е");
  const selectedId = () => panel.querySelector("[data-recipient-id]")?.dataset.recipientId;
  let filter = "all", pending;

  function saveDraft() {
    const id = selectedId();
    const form = panel.querySelector("[data-student-submission-form]");
    window.TutorFlowProgramming?.saveDraft(panel);
    // Сохраняем саму форму: выбранные файлы остаются в её input вместе с текстом.
    if (id && form) drafts.set(id, form);
  }

  function showList({navigate = true} = {}) {
    pending?.abort();
    workspace.dataset.view = "list";
    if (navigate && location.pathname !== back.pathname) history.pushState(null, "", back.href);
    const focus = links.find((link) => !link.parentElement.hidden && link.getAttribute("aria-current")) || search;
    focus.focus({preventScroll: true});
    window.scrollTo(0, 0);
  }

  function showMessage(message) {
    saveDraft();
    const text = document.createElement("p");
    text.className = "assignment-empty";
    text.setAttribute("role", "status");
    text.textContent = message;
    panel.replaceChildren(text);
  }

  async function select(link, {navigate = false, reveal = false} = {}) {
    pending?.abort();
    const id = link.parentElement.dataset.assignmentRow;
    if (selectedId() !== id) {
      const controller = new AbortController();
      pending = controller;
      detail.setAttribute("aria-busy", "true");
      try {
        const response = await fetch(link.href, {signal: controller.signal});
        if (!response.ok || response.redirected) throw new Error("Unable to load assignment");
        const page = new DOMParser().parseFromString(await response.text(), "text/html");
        const next = page.querySelector("[data-assignment-panel] > [data-student-homework]");
        if (next?.dataset.recipientId !== id) throw new Error("Unexpected assignment");
        if (controller.signal.aborted) return;
        saveDraft();
        const form = next.querySelector("[data-student-submission-form]");
        const draft = drafts.get(id);
        if (form && draft) form.replaceWith(draft);
        panel.replaceChildren(next);
      } catch (error) {
        if (controller.signal.aborted) return;
        if (reveal && location.pathname !== link.pathname) location.assign(link.href);
        else {
          links.forEach((row) => row.removeAttribute("aria-current"));
          showMessage("Не удалось загрузить задание. Открой его из списка, чтобы попробовать ещё раз.");
        }
        return;
      } finally {
        if (pending === controller) {
          pending = undefined;
          detail.removeAttribute("aria-busy");
        }
      }
    }
    links.forEach((row) => row === link ? row.setAttribute("aria-current", "true") : row.removeAttribute("aria-current"));
    if (navigate && location.pathname !== link.pathname) history.pushState(null, "", link.href);
    if (reveal) {
      workspace.dataset.view = "detail";
      if (mobile.matches) window.scrollTo(0, 0);
      panel.querySelector(".assignment-detail-title")?.focus({preventScroll: true});
      if (!mobile.matches && matchMedia("(max-width: 1000px)").matches) detail.scrollIntoView({block: "start"});
    }
  }

  function applyFilter({selectFirst = true} = {}) {
    const query = normalize(search.value.trim());
    const visible = [];
    groups.forEach((group) => {
      const enabled = filter === "all" || filter === group.dataset.assignmentGroup;
      const rows = [...group.querySelectorAll("[data-assignment-row]")];
      const matching = rows.filter((row) => {
        row.hidden = !enabled || !normalize(row.dataset.search).includes(query);
        return !row.hidden;
      });
      group.hidden = !matching.length;
      group.querySelector("[data-assignment-count]").textContent = matching.length;
      visible.push(...matching);
    });
    if (empty) empty.hidden = Boolean(visible.length);
    if (!selectFirst) return;
    if (panel.querySelector("[data-student-submit]:disabled")) return;
    pending?.abort();
    if (!visible.length && links.length) {
      links.forEach((link) => link.removeAttribute("aria-current"));
      showMessage("Выбери задание из списка.");
      if (location.pathname !== back.pathname) history.replaceState(null, "", back.href);
    } else if (visible.length && !visible.some((row) => row.dataset.assignmentRow === selectedId())) {
      select(visible[0].querySelector("a"), {navigate: true});
    }
  }

  workspace.addEventListener("click", (event) => {
    const control = event.target.closest("[data-assignment-filter], .assignment-row, [data-assignment-back]");
    if (!control || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
    event.preventDefault();
    if (control.dataset.assignmentFilter) {
      filter = control.dataset.assignmentFilter;
      filters.forEach((button) => button.setAttribute("aria-pressed", String(button === control)));
      applyFilter();
    } else if (!panel.querySelector("[data-student-submit]:disabled")) {
      if (control === back) showList();
      else select(control, {navigate: true, reveal: true});
    }
  });
  workspace.addEventListener("input", (event) => {
    if (event.target === search) applyFilter();
  });
  window.addEventListener("popstate", () => {
    // URL задаёт восстановленный экран; фильтрация не должна менять историю.
    search.value = "";
    filter = "all";
    filters.forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.assignmentFilter === "all")));
    applyFilter({selectFirst: false});
    if (location.pathname === back.pathname) {
      showList({navigate: false});
      return;
    }
    const link = links.find((row) => row.pathname === location.pathname);
    if (link) select(link, {reveal: true});
  });
  workspace.querySelector("[data-assignment-toolbar]").hidden = false;
})();
