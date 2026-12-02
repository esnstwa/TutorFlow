const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function assignmentWorkspace(initialPath = '/student/homework/1') {
  const handlers = {}, windowHandlers = {};
  const articles = [];
  function article(id) {
    const node = {dataset: {recipientId: id}};
    const form = {answer: {value: ''}, files: {files: []}, fileNames: {textContent: ''}};
    form.querySelector = selector => ({"textarea[name='comment']": form.answer, '[data-student-files]': form.files, '[data-student-file-list]': form.fileNames})[selector];
    form.replaceWith = replacement => {node.form = replacement;};
    node.form = form;
    node.querySelector = selector => selector === '[data-student-submission-form]' ? node.form : selector === '.assignment-detail-title' ? {focus() {}} : node.form.querySelector(selector);
    articles.push(node);
    return node;
  }
  const panel = {
    current: article('1'),
    querySelector(selector) {
      if (selector === '[data-recipient-id]') return this.current.dataset ? this.current : null;
      if (selector === '[data-student-submit]:disabled') return null;
      return this.current.querySelector?.(selector) || null;
    },
    replaceChildren(node) {this.current = node;},
  };
  const location = {pathname: initialPath};
  const entries = [initialPath];
  const historyWrites = [];
  let historyIndex = 0;
  const history = {
    pushState(_state, _title, url) {
      historyWrites.push('push');
      location.pathname = new URL(url, 'https://test.local').pathname;
      entries.splice(historyIndex + 1);
      entries.push(location.pathname);
      historyIndex++;
    },
    replaceState(_state, _title, url) {
      historyWrites.push('replace');
      location.pathname = new URL(url, 'https://test.local').pathname;
      entries[historyIndex] = location.pathname;
    },
  };
  const back = {pathname: '/student/homework', href: '/student/homework'};
  const search = {value: '', focus() {}}, empty = {hidden: true};
  const links = ['1', '2'].map(id => {
    const attributes = new Map(id === '1' ? [['aria-current', 'true']] : []);
    const row = {dataset: {assignmentRow: id, search: id === '1' ? 'Алгебра' : 'Геометрия'}, hidden: false};
    const link = {href: `/student/homework/${id}`, pathname: `/student/homework/${id}`, parentElement: row, dataset: {},
      getAttribute: name => attributes.get(name), setAttribute: (name, value) => attributes.set(name, value),
      removeAttribute: name => attributes.delete(name), focus() {}};
    row.querySelector = () => link;
    return link;
  });
  const group = {dataset: {assignmentGroup: 'active'}, querySelectorAll: () => links.map(link => link.parentElement), querySelector: () => ({textContent: ''})};
  const nodes = {'[data-assignment-detail]': {setAttribute() {}, removeAttribute() {}}, '[data-assignment-panel]': panel,
    '[data-assignment-back]': back, '[data-assignment-search]': search, '[data-assignment-empty]': empty,
    '[data-assignment-toolbar]': {hidden: true}};
  const workspace = {dataset: {view: initialPath === back.pathname ? 'list' : 'detail'}, querySelector: selector => nodes[selector],
    querySelectorAll: selector => ({'[data-assignment-group]': [group], '[data-assignment-filter]': [], '.assignment-row': links})[selector],
    addEventListener: (name, handler) => {handlers[name] = handler;}};
  const document = {querySelector: () => workspace, createElement: () => ({setAttribute() {}})};
  const window = {addEventListener: (name, handler) => {windowHandlers[name] = handler;}, scrollTo() {}};
  const DOMParser = class {parseFromString(id) {return {querySelector: () => article(id)};}};
  const fetch = async url => ({ok: true, text: async () => url.split('/').pop()});
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../app/web/static/js/student-assignments.js'), 'utf8'),
    {document, window, location, history, DOMParser, fetch, AbortController, matchMedia: () => ({matches: false})});
  const flush = () => new Promise(resolve => setImmediate(resolve));
  return {
    panel, location, links, search, windowHandlers, workspace, entries, historyWrites,
    async goBack() {
      if (historyIndex > 0) {
        location.pathname = entries[--historyIndex];
        windowHandlers.popstate();
        await flush();
      }
    },
    async goForward() {
      if (historyIndex < entries.length - 1) {
        location.pathname = entries[++historyIndex];
        windowHandlers.popstate();
        await flush();
      }
    },
    async select(id) {
      handlers.click({target: {closest: () => links.find(link => link.parentElement.dataset.assignmentRow === id)}, button: 0, preventDefault() {}});
      await flush();
    },
    async searchFor(value) {search.value = value; handlers.input({target: search}); await flush();},
  };
}

test('assignment switching keeps the file selection and text in each draft', async () => {
  const page = assignmentWorkspace();
  const firstForm = page.panel.current.form;
  const firstFile = {name: 'algebra.pdf'};
  firstForm.answer.value = 'Ответ по алгебре';
  firstForm.files.files = [firstFile];
  firstForm.fileNames.textContent = firstFile.name;
  await page.select('2');
  const secondForm = page.panel.current.form;
  const secondFile = {name: 'geometry.png'};
  secondForm.answer.value = 'Ответ по геометрии';
  secondForm.files.files = [secondFile];
  await page.select('1');
  assert.equal(page.panel.current.form.files.files[0], firstFile);
  assert.equal(page.panel.current.form.answer.value, 'Ответ по алгебре');
  assert.equal(page.panel.current.form.fileNames.textContent, 'algebra.pdf');
  await page.select('2');
  assert.equal(page.panel.current.form.files.files[0], secondFile);
  assert.equal(page.panel.current.form.answer.value, 'Ответ по геометрии');
});

test('assignment search keeps attachments through another task and an empty result', async () => {
  const page = assignmentWorkspace();
  const form = page.panel.current.form;
  const file = {name: 'solution.pdf'};
  form.answer.value = 'Черновик';
  form.files.files = [file];
  await page.searchFor('Геометрия');
  assert.equal(page.panel.current.dataset.recipientId, '2');
  await page.searchFor('Нет такого задания');
  assert.equal(page.panel.current.dataset, undefined);
  assert.equal(page.location.pathname, '/student/homework');
  await page.searchFor('Алгебра');
  assert.equal(page.panel.current.form.files.files[0], file);
  assert.equal(page.panel.current.form.answer.value, 'Черновик');
});

test('assignment search synchronizes the URL with the selected card', async () => {
  const page = assignmentWorkspace();
  await page.searchFor('Геометрия');
  assert.equal(page.panel.current.dataset.recipientId, '2');
  assert.equal(page.location.pathname, '/student/homework/2');
  assert.equal(page.links[1].getAttribute('aria-current'), 'true');
  await page.searchFor('Алгебра');
  assert.equal(page.panel.current.dataset.recipientId, '1');
  assert.equal(page.location.pathname, '/student/homework/1');
});

test('assignment back and forward restore the URL without rewriting history', async () => {
  const page = assignmentWorkspace('/student/homework');
  await page.select('1');
  await page.searchFor('Геометрия');
  const expectedHistory = ['/student/homework', '/student/homework/1', '/student/homework/2'];
  assert.deepEqual(page.entries, expectedHistory);
  await page.goBack();
  assert.equal(page.location.pathname, '/student/homework/1');
  assert.equal(page.panel.current.dataset.recipientId, '1');
  await page.goBack();
  assert.equal(page.location.pathname, '/student/homework');
  assert.equal(page.workspace.dataset.view, 'list');
  assert.deepEqual(page.entries, expectedHistory);
  await page.goForward();
  assert.equal(page.location.pathname, '/student/homework/1');
  assert.equal(page.panel.current.dataset.recipientId, '1');
  assert.equal(page.links[0].parentElement.hidden, false);
  await page.goForward();
  assert.equal(page.location.pathname, '/student/homework/2');
  assert.equal(page.panel.current.dataset.recipientId, '2');
  assert.deepEqual(page.entries, expectedHistory);
  assert.deepEqual(page.historyWrites, ['push', 'push']);
});

test('dashboard requests current data on open and rechecks only while visible', async () => {
  const handlers = {};
  const error = {hidden: true};
  let pending, reject, calls = 0, replacements = 0, tick, restoredFocus;
  const link = {getAttribute: () => '#student-lesson-1', focus: options => {restoredFocus = options.preventScroll;}};
  const fragment = {innerHTML: 'original', contains: node => node === link, replaceWith() { replacements++; }};
  const nodes = {'[data-student-dashboard]': {}, '[data-study-content]': fragment, '[data-student-refresh-error]': error};
  const selected = {id: 'student-lesson-1', classList: {toggle(name, value) { this[name] = value; }}};
  const document = {activeElement: link, querySelectorAll: () => [selected], visibilityState: 'visible', querySelector: key => nodes[key], addEventListener: (key, fn) => {handlers[key] = fn;}};
  const window = {location: {hash: '#student-lesson-1'}, addEventListener() {}, setTimeout() {}, clearTimeout() {}, setInterval(fn) {tick = fn;}};
  const fetch = () => {calls++; return new Promise((resolve, fail) => {pending = resolve; reject = fail;});};
  const DOMParser = class {parseFromString(html) {return {querySelector: () => html === 'invalid' ? null : {innerHTML: html, querySelectorAll: () => [link]}};}};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../app/web/static/js/student-dashboard.js'), 'utf8'), {document, window, fetch, AbortController, DOMParser});
  assert.equal(calls, 1);
  tick(); handlers.visibilitychange();
  assert.equal(calls, 1);
  pending({ok: true, text: async () => 'original'});
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(replacements, 0);
  document.visibilityState = 'hidden'; tick();
  assert.equal(calls, 1);
  document.visibilityState = 'visible'; handlers.visibilitychange();
  assert.equal(calls, 2);
  pending({ok: false}); await new Promise(resolve => setImmediate(resolve));
  assert.equal(error.hidden, false);
  tick(); reject(new Error('Offline')); await new Promise(resolve => setImmediate(resolve));
  assert.equal(error.hidden, false);
  tick(); pending({ok: true, text: async () => 'invalid'}); await new Promise(resolve => setImmediate(resolve));
  assert.equal(error.hidden, false);
  assert.equal(replacements, 0);
  tick(); pending({ok: true, text: async () => 'updated'});
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(calls, 5);
  assert.equal(replacements, 1);
  assert.equal(error.hidden, true);
  assert.equal(restoredFocus, true);
  assert.equal(window.location.hash, '#student-lesson-1');
  assert.equal(selected.classList['is-selected'], true);
});
