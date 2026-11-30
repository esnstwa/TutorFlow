(() => {
  'use strict';
  if (!document.querySelector('[data-student-dashboard]')) return;
  const error = document.querySelector('[data-student-refresh-error]');
  const refreshInterval = 60_000;
  let renderedMarkup = document.querySelector('[data-study-content]')?.innerHTML;
  let loading = false;

  function highlightLesson() {
    const id = window.location.hash.slice(1);
    document.querySelectorAll('.study-next, .study-lesson').forEach(lesson => {
      lesson.classList.toggle('is-selected', lesson.id === id);
    });
  }

  async function refresh() {
    if (loading || document.visibilityState !== 'visible') return;
    const content = document.querySelector('[data-study-content]');
    if (!content) return;
    loading = true;
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 10000);
    try {
      // Reuse server rendering instead of maintaining a second JS renderer.
      const response = await fetch('/student', { cache: 'no-store', redirect: 'error', signal: controller.signal });
      if (!response.ok) throw new Error('Dashboard unavailable');
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      const replacement = page.querySelector('[data-study-content]');
      if (!replacement) throw new Error('Dashboard markup missing');
      if (replacement.innerHTML !== renderedMarkup) {
        // Compare the server markup, not the locally added selection class.
        renderedMarkup = replacement.innerHTML;
        const focused = document.activeElement;
        const href = content.contains(focused) ? focused.getAttribute('href') : null;
        const focusId = content.contains(focused) ? focused.id : null;
        content.replaceWith(replacement);
        highlightLesson();
        const focusTarget = focusId ? document.getElementById(focusId) : href
          ? Array.from(replacement.querySelectorAll('a[href]')).find(item => item.getAttribute('href') === href) : null;
        focusTarget?.focus({ preventScroll: true });
      }
      error.hidden = true;
    } catch (_) {
      error.hidden = false;
    } finally {
      window.clearTimeout(timer);
      loading = false;
    }
  }

  document.addEventListener('visibilitychange', refresh);
  window.addEventListener('hashchange', highlightLesson);
  window.addEventListener('pageshow', event => { if (event.persisted) refresh(); });
  window.setInterval(refresh, refreshInterval);
  highlightLesson();
  refresh();
})();
