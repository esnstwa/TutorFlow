(() => {
  'use strict';
  document.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-student-refresh]');
    if (!button || button.disabled) return;
    const root = document.querySelector('[data-student-dashboard]');
    if (!root) return;
    event.preventDefault();
    const status = document.querySelector('[data-student-refresh-status]');
    const error = document.querySelector('[data-student-refresh-error]');
    button.disabled = true;
    root.setAttribute('aria-busy', 'true');
    status.textContent = 'Обновляем данные…';
    error.hidden = true;
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 10000);
    try {
      // Reuse server rendering instead of maintaining a second JS renderer.
      const response = await fetch('/student', { cache: 'no-store', redirect: 'error', signal: controller.signal });
      if (!response.ok) throw new Error('Dashboard unavailable');
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      const replacement = page.querySelector('[data-student-dashboard]');
      if (!replacement) throw new Error('Dashboard markup missing');
      root.replaceWith(replacement);
      const freshStatus = document.querySelector('[data-student-refresh-status]');
      if (freshStatus) freshStatus.textContent = 'Данные обновлены.';
      const freshButton = document.querySelector('[data-student-refresh]');
      if (freshButton) freshButton.focus();
    } catch (_) {
      status.textContent = '';
      error.hidden = false;
    } finally {
      window.clearTimeout(timer);
      button.disabled = false;
      root.removeAttribute('aria-busy');
    }
  });
})();
