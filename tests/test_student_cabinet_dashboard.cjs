const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function fixture(fetch, pending = null, search = '') {
  const file = path.join(__dirname, '../app/web/static/js/student-dashboard.js');
  assert.ok(fs.existsSync(file), 'student dashboard refresh enhancement is missing');
  const status = { textContent: '' }, error = { hidden: true }, notice = { hidden: true };
  const button = { disabled: false, focused: false, focus() { this.focused = true; } };
  const root = { busy: false, replaced: false, setAttribute() { this.busy = true; }, removeAttribute() { this.busy = false; }, replaceWith() { this.replaced = true; } };
  const nodes = { '[data-student-dashboard]': root, '[data-student-refresh]': button, '[data-student-refresh-status]': status, '[data-student-refresh-error]': error, '[data-student-pending-invite]': notice };
  let click;
  const document = { querySelector: key => nodes[key] || null, addEventListener: (name, handler) => { if (name === 'click') click = handler; } };
  const context = { document, fetch, AbortController, URLSearchParams, DOMParser: class { parseFromString() { return { querySelector: () => ({ replacement: true }) }; } }, window: { location: { search }, setTimeout: () => 1, clearTimeout() {}, sessionStorage: { getItem() { if (pending instanceof Error) throw pending; return pending; } } } };
  vm.runInNewContext(fs.readFileSync(file, 'utf8'), context);
  return { root, button, status, error, notice, refresh: () => click({ target: { closest: () => button }, preventDefault() {} }) };
}

test('refresh announces loading, blocks duplicates and restores focus after success', async () => {
  let resolve, calls = 0;
  const state = fixture(() => { calls++; return new Promise(done => { resolve = done; }); });
  const first = state.refresh();
  assert.equal(state.button.disabled, true);
  assert.equal(state.root.busy, true);
  assert.match(state.status.textContent, /Обновляем/);
  await state.refresh();
  assert.equal(calls, 1);
  resolve({ ok: true, text: async () => '<div></div>' });
  await first;
  assert.equal(state.root.replaced, true);
  assert.equal(state.button.focused, true);
  assert.equal(state.button.disabled, false);
  assert.equal(state.root.busy, false);
  assert.equal(state.status.textContent, 'Данные обновлены.');
});

for (const failure of ['network', 'server', 'markup']) {
  test(`refresh ${failure} failure keeps old data and permits retry`, async () => {
    const state = fixture(async () => {
      if (failure === 'network') throw new Error('offline');
      if (failure === 'server') return { ok: false, status: 503 };
      return { ok: true, text: async () => { throw new Error('invalid HTML'); } };
    });
    await state.refresh();
    assert.equal(state.root.replaced, false);
    assert.equal(state.error.hidden, false);
    assert.equal(state.button.disabled, false);
    assert.equal(state.root.busy, false);
  });
}
