'use strict';

const get = id => document.getElementById(id);
const editor = get('editor');
const form = get('plan-form');
const drawer = get('grilling-drawer');
const discardDraft = get('discard-draft');
const phaseInput = get('plan-phase');
const phases = ['Planned', 'Approved', 'Building', 'Blocked', 'Review', 'Done'].map(value => ({ value, label: value }));
const sessionPicker = FolioControls.picker(get('drawer-sessions'), get('session-options'), id => openDrawer(id));
const phasePicker = FolioControls.picker(get('phase-picker'), get('phase-options'), value => {
  phaseInput.value = value;
  phaseInput.dispatchEvent(new Event('input', { bubbles: true }));
  phaseInput.focus();
});
const sessionCalendar = FolioControls.calendar({
  trigger: get('calendar-trigger'), panel: get('session-calendar'), field: get('session-date'),
  grid: get('calendar-days'), heading: get('calendar-month'), previous: get('calendar-previous'), next: get('calendar-next'),
});
let plans = [];
let selected = null;
let sessionId = null;
let editSession = null;
let editRevision = null;
let draftStart = '';
let saving = false;
let writeEpoch = 0;
let diagramNumber = 0;
let channelEverywhere = false;
let replyTo = null;
let board = '';
const views = {
  tickets: { page: 'desk', heading: 'title' },
  build: { page: 'board', heading: 'board-title', title: 'Build' },
  pipeline: { page: 'pipeline-page', heading: 'pipeline-title', title: 'Pipeline' },
};
const decisions = {
  Planned: { action: 'approve', label: 'Approve plan', prompt: 'Add a condition, or say what to change' },
  Review: { action: 'accept', label: 'Accept work', prompt: 'Add a comment, or say what to change' },
  Approved: { action: 'reopen', label: 'Withdraw approval', prompt: 'Approved and ready to start. Say what to change' },
};

mermaid.initialize({
  startOnLoad: false,
  securityLevel: 'strict',
  suppressErrorRendering: true,
  htmlLabels: false,
  theme: 'base',
  themeVariables: {
    fontFamily: 'Figtree, system-ui, sans-serif',
    primaryColor: '#f6f3d8',
    primaryBorderColor: '#65989b',
    primaryTextColor: '#1a2f32',
    lineColor: '#3f6d71',
  },
});

function showMessage(text, error = false) {
  const message = get('message');
  message.textContent = text;
  message.hidden = !text;
  message.toggleAttribute('data-error', error);
}

async function request(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Folio could not complete the request.');
  return data;
}

function sortPlans(items) {
  const priority = phase => phase === 'Done' ? 2 : Number(phase === 'Planned');
  return items.sort((a, b) => priority(a.phase) - priority(b.phase) || a.id.localeCompare(b.id));
}

function openQuestions(plan) {
  return (plan.channel || []).filter(entry => entry.open && entry.to === 'Selwyn');
}

function needsYou(plan) {
  if (openQuestions(plan).length) return 'Answer a question';
  return { Planned: 'Approve the plan', Review: 'Check the work' }[plan.phase] || null;
}

function renderRail() {
  const nav = get('tickets');
  const query = get('search').value.toLowerCase().trim();
  const matches = plans.filter(plan => [plan.id, plan.title, plan.project].join(' ').toLowerCase().includes(query));
  const waiting = plans.filter(needsYou).length;
  get('summary').textContent = waiting ? `${waiting} ${waiting === 1 ? 'ticket needs' : 'tickets need'} you` : 'Nothing needs you right now';
  nav.replaceChildren();
  if (!matches.length) {
    const empty = document.createElement('p');
    empty.className = 'rail-empty';
    empty.textContent = query ? 'No matching tickets.' : 'No ticket plans yet.';
    nav.append(empty);
  }
  const groups = [
    ['Needs you', matches.filter(needsYou)],
    ['Under way', matches.filter(plan => !needsYou(plan) && plan.phase !== 'Done')],
    ['Done', matches.filter(plan => !needsYou(plan) && plan.phase === 'Done')],
  ];
  for (const [name, items] of groups) {
    if (!items.length) continue;
    const group = document.createElement('section');
    const heading = document.createElement('h2');
    heading.textContent = name;
    group.append(heading);
    for (const plan of items) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'ticket-link';
      if (plan.id === selected?.id) button.setAttribute('aria-current', 'page');
      const title = document.createElement('strong');
      title.textContent = plan.title;
      const label = document.createElement('small');
      label.textContent = `${plan.id} · ${needsYou(plan) || plan.phase}`;
      button.append(title, label);
      button.addEventListener('click', () => { location.hash = plan.id; });
      group.append(button);
    }
    nav.append(group);
  }
}

function taskLines(source) {
  const tasks = [];
  let fence = null;
  for (const [index, line] of source.split('\n').entries()) {
    const marker = line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
    if (marker && !fence) {
      fence = marker[1];
      continue;
    }
    if (fence) {
      if (marker && marker[1][0] === fence[0] && marker[1].length >= fence.length && !marker[2].trim()) fence = null;
      continue;
    }
    const match = line.match(/^(\s*(?:[-*+]|\d+[.)]) +\[)([ xX])\] +(.+)$/);
    if (match) tasks.push({ index, offset: match[1].length, checked: match[2] !== ' ', label: match[3] });
  }
  return tasks;
}

async function renderDiagrams(container) {
  for (const code of container.querySelectorAll('pre > code.language-mermaid')) {
    if (!code.isConnected) return;
    const frame = document.createElement('figure');
    frame.className = 'diagram';
    try {
      const { svg } = await mermaid.render(`folio-diagram-${++diagramNumber}`, code.textContent);
      frame.innerHTML = DOMPurify.sanitize(svg, { USE_PROFILES: { svg: true, svgFilters: true } });
      code.parentElement?.replaceWith(frame);
    } catch {
      frame.textContent = 'This Mermaid diagram could not render. Check its Markdown source.';
      code.parentElement?.before(frame);
    }
  }
}

function renderMarkdown(body, source) {
  body.innerHTML = DOMPurify.sanitize(marked.parse(source, { gfm: true }), {
    USE_PROFILES: { html: true },
    FORBID_TAGS: ['style', 'form', 'iframe', 'object', 'embed'],
  });
  for (const link of body.querySelectorAll('a[href]')) {
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
  }
  for (const table of body.querySelectorAll('table')) {
    const wrapper = document.createElement('div');
    wrapper.className = 'table-scroll';
    table.before(wrapper);
    wrapper.append(table);
  }
  void renderDiagrams(body);
}

function renderPlan(plan) {
  get('plan').hidden = !plan;
  get('empty').hidden = !!plan;
  if (!plan) return;
  get('location').textContent = plan.project;
  get('ticket-id').textContent = plan.id;
  get('phase').textContent = plan.phase;
  get('title').textContent = plan.title;
  get('next-action').textContent = `Next: ${plan.next}`;
  const body = get('body');
  renderMarkdown(body, plan.body);
  const tasks = taskLines(plan.body);
  const checks = [...body.querySelectorAll('li input[type=checkbox]')];
  const canEditChecks = tasks.length === checks.length && checks.every((check, i) => check.checked === tasks[i].checked);
  for (const [index, check] of checks.entries()) {
    const item = check.closest('li');
    item.classList.add('task');
    check.classList.add('task-check');
    if (!canEditChecks) continue;
    const task = tasks[index];
    check.disabled = saving;
    check.dataset.taskLine = task.index;
    check.setAttribute('aria-label', task.label);
    check.addEventListener('change', () => updateTask(plan, task, check));
  }
  const completed = checks.filter(check => check.checked).length;
  get('progress').hidden = !checks.length;
  FolioControls.progress(get('progress-bar'), completed, checks.length);
  get('progress-label').textContent = `${completed} of ${checks.length} complete`;
  renderSessionLinks(plan.sessions || []);
  const decision = decisions[plan.phase];
  get('decision-label').textContent = decision?.prompt || 'Ask Claude to change something';
  get('decide').hidden = !decision;
  get('decide').textContent = decision?.label || '';
  get('decide').classList.toggle('primary', plan.phase !== 'Approved');
}

function channelRef(ticket, id) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'channel-ref';
  button.textContent = `#${id}`;
  button.addEventListener('click', () => {
    const target = get(`channel-${ticket}-${id}`);
    if (!target) return;
    target.scrollIntoView({ block: 'center' });
    target.classList.add('flash');
    setTimeout(() => target.classList.remove('flash'), 1400);
  });
  return button;
}

function channelTag(text, className, kind) {
  const tag = document.createElement('span');
  tag.className = `channel-tag ${className}`.trim();
  if (kind) tag.dataset.kind = kind;
  tag.textContent = text;
  return tag;
}

function renderChannel() {
  const source = channelEverywhere ? plans : plans.filter(plan => plan.id === selected?.id);
  const shown = source.flatMap(plan => (plan.channel || []).map(entry => ({ ...entry, ticket: plan.id })))
    .sort((a, b) => b.at.localeCompare(a.at) || b.ticket.localeCompare(a.ticket) || b.id - a.id)
    .slice(0, channelEverywhere ? 40 : undefined);
  get('channel-ticket').setAttribute('aria-pressed', String(!channelEverywhere));
  get('channel-all').setAttribute('aria-pressed', String(channelEverywhere));
  const list = get('channel-list');
  list.replaceChildren();
  if (!shown.length) {
    const empty = document.createElement('li');
    empty.className = 'channel-empty';
    empty.textContent = 'Nothing posted yet.';
    list.append(empty);
    return;
  }
  for (const entry of shown) {
    const item = document.createElement('li');
    item.className = 'channel-entry';
    item.id = `channel-${entry.ticket}-${entry.id}`;
    const meta = document.createElement('div');
    meta.className = 'channel-meta';
    const number = document.createElement('span');
    number.className = 'ticket-code';
    number.textContent = channelEverywhere ? `${entry.ticket} #${entry.id}` : `#${entry.id}`;
    const who = document.createElement('span');
    who.className = 'channel-who';
    who.textContent = entry.to ? `${entry.who} → ${entry.to}` : entry.who;
    const at = document.createElement('time');
    at.textContent = entry.at;
    meta.append(number, who, channelTag(entry.kind, '', entry.kind), at);
    if (entry.open) meta.append(channelTag('Waiting', 'is-open'));
    if (entry.closedBy) {
      const closed = channelTag('Closed by ', 'is-closed');
      closed.append(channelRef(entry.ticket, entry.closedBy));
      meta.append(closed);
    }
    const text = document.createElement('p');
    text.className = 'channel-text';
    const reply = entry.text.match(/^re #(\d+) · /);
    if (reply) text.append('Re ', channelRef(entry.ticket, Number(reply[1])), ' · ');
    const span = document.createElement('span');
    const source = (reply ? entry.text.slice(reply[0].length) : entry.text)
      .split(/(`[^`]*`)/)
      .map(part => part.startsWith('`') ? part : part.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'))
      .join('');
    span.innerHTML = DOMPurify.sanitize(marked.parseInline(source), {
      ALLOWED_TAGS: ['code', 'em', 'strong', 'a'], ALLOWED_ATTR: ['href'],
    });
    for (const link of span.querySelectorAll('a[href]')) {
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
    }
    text.append(span);
    item.append(meta, text);
    if (entry.open && entry.to === 'Selwyn') {
      const answer = document.createElement('button');
      answer.type = 'button';
      answer.className = 'button';
      answer.textContent = 'Answer';
      answer.addEventListener('click', () => { setReply({ ticket: entry.ticket, id: entry.id }); get('reply').focus(); });
      item.append(answer);
    }
    list.append(item);
  }
}

function setReply(target) {
  replyTo = target;
  get('reply-target').hidden = !target;
  get('reply-target').querySelector('span').textContent = target ? `Answering ${target.ticket} #${target.id}` : '';
}

async function act(ticket, action, text, re) {
  if (saving) return false;
  saving = true;
  writeEpoch++;
  const buttons = document.querySelectorAll('.decision button, .reply button');
  for (const button of buttons) button.disabled = true;
  try {
    const plan = plans.find(item => item.id === ticket);
    const saved = await request(`/api/plans/${encodeURIComponent(ticket)}/actions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, text, re, revision: plan.revision }),
    });
    plans = sortPlans([...plans.filter(item => item.id !== saved.id), saved]);
    return true;
  } catch (error) {
    showMessage(error.message, true);
    get('message').scrollIntoView({ block: 'center' });
    return false;
  } finally {
    saving = false;
    for (const button of buttons) button.disabled = false;
  }
}

async function decide(action, done) {
  const note = get('decision-note');
  if (action === 'changes' && !note.value.trim()) {
    showMessage('');
    note.setAttribute('aria-invalid', 'true');
    note.placeholder = 'Say what should change first';
    return note.focus();
  }
  if (await act(selected.id, action, note.value)) {
    note.value = '';
    selectPlan();
    showMessage(done);
  }
}

function renderSessionLinks(sessions) {
  const nav = get('session-links');
  nav.replaceChildren();
  if (!sessions.length) {
    const empty = document.createElement('p');
    empty.textContent = 'No sessions yet.';
    nav.append(empty);
  }
  for (const session of sessions) {
    const link = document.createElement('button');
    link.type = 'button';
    link.className = 'session-link';
    link.textContent = session.title;
    const date = document.createElement('small');
    date.textContent = session.date;
    link.append(date);
    link.addEventListener('click', () => openDrawer(session.id));
    nav.append(link);
  }
}

function renderDrawer() {
  const sessions = selected?.sessions || [];
  const session = sessions.find(item => item.id === sessionId) || sessions[0];
  sessionId = session?.id || null;
  get('drawer-ticket').textContent = selected?.id || '';
  get('drawer-date').textContent = session?.date || '';
  get('edit-session').hidden = !session;
  get('session-picker').hidden = !sessions.length;
  get('session-selection').textContent = session?.title || '';
  sessionPicker.set(sessions.map(item => ({ value: item.id, label: item.title, detail: item.date })), sessionId);
  renderMarkdown(get('drawer-body'), session?.body || 'No sessions yet.');
}

function openDrawer(id) {
  sessionId = id;
  if (!drawer.open) drawer.showModal();
  renderDrawer();
  get('drawer-content').scrollTop = 0;
}

function openView() {
  const name = location.hash.slice(1);
  return Object.hasOwn(views, name) ? name : 'tickets';
}

function showView() {
  const open = openView();
  for (const [name, view] of Object.entries(views)) {
    get(view.page).hidden = name !== open;
    get(`view-${name}`).setAttribute('aria-current', name === open ? 'page' : 'false');
  }
  get('view-tickets').href = `#${selected?.id || ''}`;
  const title = views[open].title || selected?.id;
  document.title = title ? `${title} · Pipeline Folio` : 'Pipeline Folio';
}

function element(tag, className = '', ...children) {
  const node = document.createElement(tag);
  node.className = className;
  node.append(...children);
  return node;
}

function boardLink(item) {
  const link = element('a', '', item.title);
  link.href = `#${item.ticket}`;
  return link;
}

function boardMark(className = '') {
  const mark = element('i', className);
  mark.setAttribute('aria-hidden', 'true');
  return mark;
}

function boardList(heading, className, items, detail, empty) {
  const rows = items.map(item => element('li', '', boardMark(), boardLink(item), element('small', '', `${item.ticket}, ${detail(item)}`)));
  return element('section', '', element('h2', '', heading), rows.length ? element('ul', className, ...rows) : element('p', '', empty));
}

function renderBoard(view) {
  get('board-error').textContent = view.error || '';
  get('board-error').hidden = !view.error;
  get('lane-count').hidden = !!view.error;
  const content = get('board-content');
  if (view.error) {
    get('board-title').textContent = 'Build board';
    return content.replaceChildren();
  }
  get('lane-count').replaceChildren(String(view.lanes.length), element('span', 'visually-hidden', view.lanes.length === 1 ? ' lane working' : ' lanes working'));
  get('board-title').textContent = view.total ? `${view.merged.length} of ${view.total} tickets merged` : 'Build board';
  const states = { done: 'done', now: 'working now', todo: 'not started' };
  const lanes = view.lanes.map(item => element('section', 'lane',
    element('div', '', element('small', '', `Lane ${item.lane} · ${item.ticket}`), boardLink(item)),
    element('ol', 'track', ...item.steps.map(step => element('li', step.state, boardMark(), step.name, element('span', 'visually-hidden', `: ${states[step.state]}`)))),
    element('p', '', item.note)));
  const reviewing = view.reviewing.map(boardLink);
  const focused = content.contains(document.activeElement) ? document.activeElement.getAttribute('href') : null;
  const cells = element('div', 'cells',
    ...view.merged.map(() => element('i', 'on')), ...view.lanes.map(() => element('i', 'mid')), ...view.queue.map(() => element('i')));
  cells.setAttribute('aria-hidden', 'true');
  content.replaceChildren(
    cells,
    element('h2', '', 'Building now'),
    ...(lanes.length ? lanes : [element('p', '', 'Nothing is being built.')]),
    element('section', 'lane', element('div', '', element('small', '', 'Reviewer'), ...(reviewing.length ? reviewing : [element('span', '', 'Waiting for a pull request')]))),
    element('div', 'board-lists',
      boardList('Next in line', '', view.queue, item => `after ${item.note}`, 'No tickets waiting.'),
      boardList('Merged', 'merged', view.merged, item => `pull request ${item.pr}`, 'Nothing merged yet.')));
  if (focused) content.querySelector(`a[href="${focused}"]`)?.focus({ preventScroll: true });
}

async function refreshBoard() {
  const view = await request('/api/build').catch(error => ({ error: error.message }));
  const latest = JSON.stringify(view);
  if (latest === board) return;
  board = latest;
  renderBoard(view);
}

function selectPlan() {
  const find = id => plans.find(plan => plan.id === id);
  selected = find(location.hash.slice(1)) || (openView() !== 'tickets' && find(selected?.id)) || plans[0] || null;
  showView();
  renderRail();
  renderPlan(selected);
  if (drawer.open) renderDrawer();
  renderChannel();
}

async function refresh() {
  const epoch = writeEpoch;
  try {
    const items = sortPlans(await request('/api/plans'));
    if (editor.open || saving || writeEpoch !== epoch) return;
    const revisions = list => list.flatMap(plan => [plan.revision, plan.channelRevision, ...(plan.sessions || []).map(session => session.revision)]).join();
    if (selected && revisions(items) === revisions(plans)) return;
    plans = items;
    selectPlan();
  } catch (error) {
    showMessage(error.message, true);
  }
}

async function savePlan(plan, session = null) {
  saving = true;
  writeEpoch++;
  try {
    const resource = `/api/plans/${encodeURIComponent(plan.id)}`;
    const saved = await request(session ? `${resource}/grilling/${encodeURIComponent(session)}` : resource, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(plan),
    });
    plans = sortPlans([...plans.filter(item => item.id !== saved.id), saved]);
    return saved;
  } finally {
    saving = false;
  }
}

async function updateTask(plan, task, control) {
  if (saving) return;
  const restoreFocus = document.activeElement === control;
  const lines = plan.body.split('\n');
  const line = lines[task.index];
  lines[task.index] = line.slice(0, task.offset) + (control.checked ? 'x' : ' ') + line.slice(task.offset + 1);
  for (const check of get('body').querySelectorAll('input[type=checkbox]')) check.disabled = true;
  try {
    await savePlan({ ...plan, body: lines.join('\n') });
    showMessage('Checklist saved.');
  } catch (error) {
    showMessage(error.message, true);
  } finally {
    const focusUnchanged = document.activeElement === document.body || document.activeElement === control;
    selectPlan();
    if (restoreFocus && focusUnchanged && selected?.id === plan.id) {
      get('body').querySelector(`[data-task-line="${task.index}"]`)?.focus({ preventScroll: true });
    }
  }
}

function draftValues() {
  return Object.fromEntries(new FormData(form));
}

function openEditor(plan) {
  editSession = null;
  editRevision = plan?.revision || null;
  get('edit-title').textContent = plan ? `Edit ${plan.id}` : 'New ticket plan';
  const fields = plan || {
    id: '', title: '', project: '', phase: 'Planned', next: '',
    body: '## Checklist\n\n- [ ] Confirm scope.\n\n## Blockers\n\n## Decisions\n\n## Updates\n',
  };
  for (const key of ['id', 'title', 'project', 'phase', 'next', 'body']) form.elements[key].value = fields[key];
  form.elements.id.readOnly = !!plan;
  phasePicker.set(phases, fields.phase);
  showEditor('Plan in Markdown', 'Save plan');
}

function openSessionEditor(session) {
  if (!drawer.open) openDrawer(null);
  editSession = { ticket: selected.id, id: session?.id };
  editRevision = session?.revision || null;
  get('edit-title').textContent = session ? 'Edit grilling session' : 'New grilling session';
  form.elements['session-title'].value = session?.title || '';
  form.elements['session-date'].value = session?.date || FolioControls.today();
  form.elements.body.value = session?.body || '## Question 1\n\n### Question\n\n### Recommendation\n\n### Answer\n';
  showEditor('Session in Markdown', 'Save session');
}

function showEditor(label, action) {
  get('plan-fields').hidden = get('plan-fields').disabled = !!editSession;
  get('session-fields').hidden = get('session-fields').disabled = !editSession;
  get('source-label').textContent = label;
  form.querySelector('button[type=submit]').textContent = action;
  for (const field of form.querySelectorAll('[aria-invalid]')) field.removeAttribute('aria-invalid');
  get('edit-error').hidden = true;
  draftStart = JSON.stringify(draftValues());
  editor.showModal();
}

function finishEditing() {
  editor.close();
  void refresh();
}

function closeEditor() {
  if (saving) return;
  if (JSON.stringify(draftValues()) === draftStart) return finishEditing();
  discardDraft.returnValue = 'keep';
  discardDraft.showModal();
}

function showEditError(text, field = null) {
  get('edit-error').textContent = text;
  get('edit-error').hidden = false;
  if (field) {
    field.setAttribute('aria-invalid', 'true');
    field.focus();
  }
}

get('search').addEventListener('input', event => {
  get('clear-search').hidden = !event.target.value;
  renderRail();
});
get('clear-search').addEventListener('click', () => {
  const search = get('search');
  search.value = '';
  search.dispatchEvent(new Event('input'));
  search.focus();
});
get('new-plan').addEventListener('click', () => openEditor(null));
get('edit-plan').addEventListener('click', () => openEditor(selected));
get('close-grilling').addEventListener('click', () => drawer.close());
get('decide').addEventListener('click', () => {
  const { action } = decisions[selected.phase];
  decide(action, { approve: 'Plan approved. Claude will see it on the next message.', reopen: 'Approval withdrawn.', accept: 'Work accepted.' }[action]);
});
get('ask-changes').addEventListener('click', () => decide('changes', 'Sent to Claude.'));
get('ask-grill').addEventListener('click', () => decide('grill', 'Grilling session requested.'));
get('decision-note').addEventListener('input', event => event.target.removeAttribute('aria-invalid'));
get('channel-ticket').addEventListener('click', () => { channelEverywhere = false; renderChannel(); });
get('channel-all').addEventListener('click', () => { channelEverywhere = true; renderChannel(); });
get('cancel-reply').addEventListener('click', () => setReply(null));
get('reply-form').addEventListener('submit', async event => {
  event.preventDefault();
  const field = get('reply');
  if (!selected || !field.value.trim()) return field.focus();
  if (await act(replyTo?.ticket || selected.id, 'post', field.value, replyTo?.id)) {
    field.value = '';
    setReply(null);
    selectPlan();
  }
});
get('new-session').addEventListener('click', () => openSessionEditor(null));
get('add-session').addEventListener('click', () => openSessionEditor(null));
get('edit-session').addEventListener('click', () => openSessionEditor(selected.sessions.find(session => session.id === sessionId)));
drawer.addEventListener('close', () => sessionPicker.close());
editor.addEventListener('close', () => { phasePicker.close(); sessionCalendar.close(); });
discardDraft.addEventListener('close', () => {
  if (discardDraft.returnValue === 'discard') finishEditing();
});
phaseInput.addEventListener('input', () => phasePicker.set(phases, phaseInput.value));
form.addEventListener('input', event => event.target.removeAttribute('aria-invalid'));
get('close-editor').addEventListener('click', closeEditor);
get('cancel-editor').addEventListener('click', closeEditor);
editor.addEventListener('cancel', event => { event.preventDefault(); closeEditor(); });
window.addEventListener('hashchange', () => {
  if (drawer.open) drawer.close();
  showMessage('');
  if (openView() !== 'tickets') {
    showView();
  } else {
    if (location.hash.slice(1) !== selected?.id) {
      setReply(null);
      get('reply').value = '';
      get('decision-note').value = '';
      get('decision-note').removeAttribute('aria-invalid');
    }
    selectPlan();
  }
  window.scrollTo(0, 0);
  get(views[openView()].heading).focus({ preventScroll: true });
});
form.addEventListener('submit', async event => {
  event.preventDefault();
  if (saving) return;
  const fields = draftValues();
  const missing = [...form.elements].find(field => field.required && !field.matches(':disabled') && !field.value.trim());
  if (missing) return showEditError(`Enter ${missing.labels[0].textContent.trim().toLowerCase()}.`, missing);
  if (editSession && !FolioControls.parseDate(fields['session-date'])) {
    return showEditError('Enter a valid date in YYYY-MM-DD format.', get('session-date'));
  }
  const saveButton = form.querySelector('button[type=submit]');
  saveButton.disabled = true;
  try {
    if (editSession) {
      const date = fields['session-date'];
      const id = editSession.id || `${date}-${crypto.randomUUID().slice(0, 8)}`;
      await savePlan({ id: editSession.ticket, title: fields['session-title'], date, body: fields.body, revision: editRevision }, id);
      editor.close();
      selectPlan();
      openDrawer(id);
      return;
    }
    const saved = await savePlan({ ...fields, id: fields.id.trim().toUpperCase(), revision: editRevision });
    editor.close();
    history.replaceState(null, '', `#${saved.id}`);
    selectPlan();
    showMessage('Plan saved.');
  } catch (error) {
    showEditError(error.message);
  } finally {
    saveButton.disabled = false;
  }
});

showView();
void refresh();
void refreshBoard();
setInterval(() => {
  void refreshBoard();
  if (!editor.open && !saving) void refresh();
}, 3500);
