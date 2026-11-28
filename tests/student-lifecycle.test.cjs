const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const code = fs.readFileSync(path.join(__dirname, '../app/web/static/js/student-lifecycle.js'), 'utf8');
function run(page, pending, search = '') {
  const redirects = [];
  const document = {querySelector: () => null, addEventListener: () => {}};
  const window = {location: {pathname: page, search, replace: url => redirects.push(url)}};
  const sessionStorage = {getItem: key => key === 'tutorflow.pendingInvitation' ? pending : null};
  vm.runInNewContext(code, {window, document, sessionStorage, URLSearchParams});
  return redirects;
}
const INVITE_KEY = 'tutorflow.pendingInvitation';
const TOKEN = 'a'.repeat(43);
async function invitePage({previewStatus = 200, acceptStatus = 200, authStatus = 200, role = 'student', networkFailure = false, acceptNetworkFailure = false, removeThrows = false, writeThrows = false, hash = ''} = {}) {
  const nodes = new Map();
  function node(hidden = false) {
    return {hidden, disabled: false, textContent: '', listeners: {}, addEventListener(type, fn) { this.listeners[type] = fn; }};
  }
  for (const name of ['error', 'description', 'accept', 'auth', 'discard']) nodes.set(`[data-invite-${name}]`, node(name !== 'description'));
  const invitation = {querySelector: selector => nodes.get(selector)};
  const csrf = {content: ''};
  const document = {addEventListener() {}, querySelector: selector => selector === '[data-invitation-page]' ? invitation : selector.startsWith('meta') ? csrf : null};
  const redirects = [];
  const requests = [];
  const stored = new Map([[INVITE_KEY, TOKEN]]);
  const sessionStorage = {
    getItem: key => stored.get(key) || null,
    setItem(key, value) { if (writeThrows) throw new Error('Storage blocked'); stored.set(key, value); },
    removeItem(key) { if (removeThrows) throw new Error('Storage blocked'); stored.delete(key); }
  };
  const window = {addEventListener(){}, location: {pathname: '/invite', search: '', hash, assign: url => redirects.push(url)}};
  const fetch = async (url, options) => {
    requests.push({url, options});
    if (url === '/api/auth/me') return {status: authStatus, ok: authStatus === 200, json: async () => ({user: {role}, csrf_token: 'csrf'})};
    if (networkFailure || (acceptNetworkFailure && url.endsWith('/accept'))) throw new Error('Network unavailable');
    const status = url.endsWith('/preview') ? previewStatus : acceptStatus;
    return {status, ok: status === 200, json: async () => status === 200 ? {invitation: {student_name: 'Student'}} : {detail: 'Invitation unavailable'}};
  };
  vm.runInNewContext(code, {window, document, sessionStorage, fetch, URLSearchParams, history: {replaceState() {}}});
  const flush = () => new Promise(resolve => setImmediate(resolve));
  await flush();
  return {nodes, stored, requests, redirects, async click(name) { const action = nodes.get(`[data-invite-${name}]`).listeners.click; assert.equal(typeof action, 'function'); await action(); await flush(); }};
}
test('fatal preview clears pending invitation and shows a discard escape', async () => {
  const page = await invitePage({previewStatus: 422});
  assert.equal(page.stored.has(INVITE_KEY), false);
  assert.equal(page.nodes.get('[data-invite-discard]').hidden, false);
  assert.equal(page.nodes.get('[data-invite-accept]').hidden, true);
  assert.match(page.nodes.get('[data-invite-error]').textContent, /Invitation unavailable/);
});
test('discard escapes a fatal preview even when storage cleanup throws', async () => {
  const page = await invitePage({previewStatus: 422, removeThrows: true});
  await page.click('discard');
  assert.deepEqual(page.redirects, ['/student/connect?skip_invitation=1']);
  assert.deepEqual(run('/student', TOKEN, '?skip_invitation=1'), []);
  assert.equal(page.requests.some(request => request.url.endsWith('/accept')), false);
});
test('discard returns a teacher to dashboard and an anonymous visitor to login', async () => {
  for (const [options, destination] of [[{role: 'teacher'}, '/dashboard'], [{authStatus: 401}, '/login']]) {
    const page = await invitePage(options);
    assert.equal(page.nodes.get('[data-invite-discard]').hidden, false);
    await page.click('discard');
    assert.deepEqual(page.redirects, [destination]);
    assert.equal(page.stored.has(INVITE_KEY), false);
  }
});
test('wrong-account preview offers discard without enabling accept', async () => {
  const page = await invitePage({previewStatus: 403});
  assert.equal(page.nodes.get('[data-invite-discard]').hidden, false);
  assert.equal(page.nodes.get('[data-invite-accept]').hidden, true);
  await page.click('discard');
  assert.deepEqual(page.redirects, ['/student/connect']);
  assert.equal(page.stored.has(INVITE_KEY), false);
});
test('accept success navigates once even when sessionStorage cleanup is unavailable', async () => {
  const page = await invitePage({removeThrows: true});
  await page.click('accept');
  assert.deepEqual(page.redirects, ['/student?skip_invitation=1']);
  assert.equal(page.nodes.get('[data-invite-error]').hidden, true);
  assert.equal(page.nodes.get('[data-invite-accept]').disabled, true);
  await page.click('accept');
  assert.equal(page.requests.filter(request => request.url.endsWith('/accept')).length, 1);
  assert.deepEqual(run('/student', TOKEN, '?skip_invitation=1'), []);
});
for (const status of [400, 404, 410, 422, 403]) {
  test(`preview ${status} cannot leave a fatal pending invitation`, async () => {
    const page = await invitePage({previewStatus: status});
    assert.equal(page.stored.has(INVITE_KEY), false);
    assert.equal(page.nodes.get('[data-invite-discard]').hidden, false);
    assert.equal(page.nodes.get('[data-invite-accept]').hidden, true);
  });
  test(`accept ${status} clears pending state instead of retrying an invalid invitation`, async () => {
    const page = await invitePage({acceptStatus: status});
    await page.click('accept');
    assert.equal(page.stored.has(INVITE_KEY), false);
    assert.equal(page.nodes.get('[data-invite-accept]').disabled, true);
    assert.equal(page.nodes.get('[data-invite-discard]').hidden, false);
    assert.deepEqual(page.redirects, []);
  });
}
for (const [label, options] of [
  ['anonymous auth', {authStatus: 401}],
  ['preview unauthorized', {previewStatus: 401}],
  ['preview network failure', {networkFailure: true}],
  ['preview server failure', {previewStatus: 503}]
]) {
  test(`${label} preserves pending invitation for retry`, async () => {
    const page = await invitePage(options);
    assert.equal(page.stored.get(INVITE_KEY), TOKEN);
    assert.equal(page.nodes.get('[data-invite-accept]').hidden, true);
    assert.deepEqual(page.redirects, []);
    if (options.authStatus === 401) assert.equal(page.nodes.get('[data-invite-auth]').hidden, false);
  });
}
for (const [label, options] of [['unauthorized', {acceptStatus: 401}], ['network failure', {acceptNetworkFailure: true}]]) {
  test(`accept ${label} preserves pending invitation and permits retry`, async () => {
    const page = await invitePage(options);
    await page.click('accept');
    assert.equal(page.stored.get(INVITE_KEY), TOKEN);
    assert.equal(page.nodes.get('[data-invite-accept]').disabled, false);
    assert.deepEqual(page.redirects, []);
    await page.click('accept');
    assert.equal(page.requests.filter(request => request.url.endsWith('/accept')).length, 2);
  });
}
test('accept success clears pending and uses the normal student destination', async () => {
  const page = await invitePage();
  await page.click('accept');
  assert.equal(page.stored.has(INVITE_KEY), false);
  assert.deepEqual(page.redirects, ['/student']);
  assert.equal(page.nodes.get('[data-invite-error]').hidden, true);
});
test('a student can accept the original invitation link when storage writes fail', async () => {
  const page = await invitePage({hash: `#${TOKEN}`, writeThrows: true, removeThrows: true});
  assert.equal(page.nodes.get('[data-invite-error]').hidden, true);
  assert.equal(page.nodes.get('[data-invite-accept]').hidden, false);
  await page.click('accept');
  assert.equal(page.requests.filter(request => request.url.endsWith('/accept')).length, 1);
  assert.deepEqual(page.redirects, ['/student?skip_invitation=1']);
});
test('a guest with blocked storage can sign in and is told to reopen the original link', async () => {
  const page = await invitePage({hash: `#${TOKEN}`, writeThrows: true, authStatus: 401});
  assert.equal(page.nodes.get('[data-invite-auth]').hidden, false);
  assert.match(page.nodes.get('[data-invite-description]').textContent, /исходную ссылку/);
  assert.equal(page.nodes.get('[data-invite-error]').hidden, true);
});
test('invite template exposes discard using the existing dashboard button style', () => {
  const template = fs.readFileSync(path.join(__dirname, '../app/web/templates/pages/invite.html'), 'utf8');
  assert.match(template, /<button[^>]*class="dashboard-secondary"[^>]*data-invite-discard/);
});
test('student landing and homework never redirect automatically to a pending invitation', () => {
  assert.deepEqual(run('/student', TOKEN), []);
  assert.deepEqual(run('/student/homework', TOKEN), []);
});

function connectPage({stored = null, search = '', response = 200} = {}) {
  const handlers = {}, calls = [], redirects = [];
  const input = {value: '', addEventListener(){}, setAttribute(){}, removeAttribute(){}, focus(){}};
  const error = {hidden: true}, entry = {}, pending = {}, button = {disabled:false}, action = {};
  const nodes = {'#connect-link': input, '#connect-error': error, '[data-connect-entry]': entry,
    '[data-connect-pending]': pending, 'button[type="submit"]': button, '[data-connect-action]': action};
  const form = {querySelector: key => nodes[key], setAttribute(){}, removeAttribute(){}, addEventListener: (key, handler) => { handlers[key] = handler; }};
  const origin = 'https://tutorflow.example';
  const window = {location: {origin, search, assign: value => redirects.push(value)}};
  const document = {addEventListener(){}, querySelector: key => key === '[data-student-connect]' ? form : null};
  const sessionStorage = {getItem: () => stored, removeItem: () => { stored = null; }};
  const fetch = async (url, options) => {
    calls.push([url, JSON.parse(options.body)]);
    if (response === 'network') throw new TypeError('offline');
    return {ok: response === 200, status: response, json: async () => response === 200
      ? {ok: true, teacher: {name:'Анна'}} : {detail:'Приглашение отозвано'} };
  };
  vm.runInNewContext(code, {window, document, sessionStorage, fetch, URL, URLSearchParams});
  return {origin, input, error, entry, pending, button, calls, redirects, submit: () => handlers.submit({preventDefault(){}})};
}

test('connect rejects empty, malformed and foreign links without an API request', async () => {
  const p = connectPage();
  for (const value of ['', 'not a link', `https://other.example/invite#${TOKEN}`, `${p.origin}/wrong#${TOKEN}`, `${p.origin}/invite?next=1#${TOKEN}`]) {
    p.input.value = value;
    await p.submit();
    assert.equal(p.error.hidden, false);
  }
  assert.deepEqual(p.calls, []);
  assert.deepEqual(p.redirects, []);
});

test('connect previews pasted or saved tokens, then opens local confirmation without accepting', async () => {
  for (const stored of [null, TOKEN]) {
    const p = connectPage({stored});
    assert.equal(p.pending.hidden, !stored);
    p.input.value = `${p.origin}/invite#${TOKEN}`;
    await p.submit();
    assert.deepEqual(p.calls, [['/api/student/invitations/preview', {token: TOKEN}]]);
    assert.deepEqual(p.redirects, [`/invite#${TOKEN}`]);
  }
});

test('connect clears invalid saved tokens, but permits retries on service failures', async () => {
  for (const response of [422, 503, 'network']) {
    const p = connectPage({stored: TOKEN, response});
    await p.submit();
    assert.equal(p.entry.hidden, response !== 422);
    assert.equal(p.button.disabled, false);
    assert.match(p.error.textContent, response === 422 ? /отозвано/ : /Попробуй|попробуй/);
    assert.deepEqual(p.redirects, []);
  }
  assert.equal(connectPage({stored: TOKEN, search:'?skip_invitation=1'}).pending.hidden, true);
});
test('invalid pending state cannot redirect and teacher cabinet stays independent', () => {
  assert.deepEqual(run('/student/homework', 'malformed'), []);
  assert.deepEqual(run('/student/homework', null), []);
  assert.deepEqual(run('/dashboard', 'a'.repeat(43)), []);
});
