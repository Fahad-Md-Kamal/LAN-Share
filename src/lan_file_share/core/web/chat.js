'use strict';
// Messenger page. All text from other people goes through textContent, never innerHTML.

const $ = (id) => document.getElementById(id);
const IMAGE = /\.(png|jpe?g|gif|webp)$/i; // the types the server agrees to show inline

let state = null;       // last answer of /api/state
let current = null;     // id of the open chat
let messages = [];      // loaded messages of the open chat, oldest first
let hasOlder = false;
let source = null;      // EventSource with live updates
let reconnectTimer = 0;
const drafts = new Map();

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function size(bytes) {
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (bytes >= 1024 && i < units.length - 1) { bytes /= 1024; i++; }
  return `${i ? bytes.toFixed(1) : bytes} ${units[i]}`;
}

let toastTimer = 0;
function toast(text) {
  $('toast').textContent = text;
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 5000);
}

// ---- server ----
class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

async function api(path, body) {
  let response;
  try {
    response = await fetch(path, body === undefined ? {} : {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-LAN-Share': '1' },
      body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, 'The host PC can’t be reached');
  }
  if (response.status === 401) location.reload(); // the password changed: show the login page
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(response.status, data.error || `Request failed (${response.status})`);
  return data;
}

/** Run an action; show its error as a toast. Returns whether it worked. */
async function attempt(action) {
  try { await action(); return true; } catch (e) { toast(e.message); return false; }
}

// ---- live updates ----
async function start() {
  clearTimeout(reconnectTimer);
  try {
    state = await api('/api/state');
  } catch (e) {
    if (e.status === 403) return showJoin();
    if (e.status !== 401) retryLater();
    return;
  }
  $('join').hidden = true;
  $('app').hidden = false;
  render();
  connect();
}

function retryLater() {
  $('offline').hidden = false;
  clearTimeout(reconnectTimer);
  reconnectTimer = setTimeout(start, 3000);
}

function connect() {
  if (source) source.close();
  source = new EventSource('/api/events');
  source.onopen = () => {
    $('offline').hidden = true;
    // Catch up on whatever happened before the stream was open.
    attempt(async () => { await refresh(); if (current !== null) await loadLatest(); });
  };
  source.onerror = () => { source.close(); retryLater(); };
  source.onmessage = (e) => handle(JSON.parse(e.data));
}

async function refresh() {
  state = await api('/api/state');
  if (current !== null && !chatById(current)) closeChat(); // left or removed
  render();
}

function handle(event) {
  if (event.type === 'message') return received(event.message);
  if (event.type === 'presence') {
    const online = new Set(event.online);
    for (const user of state.users) user.online = online.has(user.id);
    return render();
  }
  attempt(refresh); // "changed" and "read"
}

function received(message) {
  const chat = chatById(message.chat);
  if (!chat) return attempt(refresh); // first message of a new one-to-one chat
  // A reload of the state may already have counted this one.
  const isNew = !chat.last || chat.last.id < message.id;
  if (isNew) chat.last = message;
  if (message.chat === current) {
    addMessages([message]);
    markRead();
  }
  const seen = message.chat === current && document.visibilityState === 'visible';
  if (isNew && message.sender !== state.me.id && !seen) chat.unread++;
  render();
}

// ---- lookups ----
const chatById = (id) => state.chats.find((c) => c.id === id);
const userById = (id) => state.users.find((u) => u.id === id);
const nameOf = (id) => (id === state.me.id ? 'You' : userById(id)?.name ?? 'Someone');
const partnerOf = (chat) => userById(chat.members.find((id) => id !== state.me.id));

// ---- side bar ----
function row(name, detail, unread, isCurrent, onClick, online) {
  const item = el('li');
  const button = el('button', isCurrent ? 'row current' : 'row');
  if (online !== undefined) {
    const dot = el('span', online ? 'dot online' : 'dot');
    dot.setAttribute('role', 'img');
    dot.setAttribute('aria-label', online ? 'Online' : 'Offline');
    button.append(dot);
  }
  const words = el('span', 'words');
  words.append(el('span', '', name));
  if (detail) words.append(el('span', 'hint', detail));
  button.append(words);
  if (unread) button.append(el('span', 'badge', unread > 99 ? '99+' : String(unread)));
  button.addEventListener('click', onClick);
  item.append(button);
  return item;
}

function preview(chat) {
  if (!chat.last) return chat.kind === 'everyone' ? 'Everybody who joined' : 'No messages yet';
  const content = chat.last.file ? chat.last.file.name : chat.last.text;
  return `${nameOf(chat.last.sender)}: ${content}`;
}

function render() {
  $('me').textContent = state.me.name;
  $('folder').hidden = !state.folder;

  const shown = state.chats
    .filter((c) => c.kind !== 'direct' || c.last || c.id === current)
    .sort((a, b) => (b.last?.id ?? 0) - (a.last?.id ?? 0));
  $('chats').replaceChildren(...shown.map((c) => row(
    c.name, preview(c), c.unread, c.id === current, () => openChat(c.id),
    c.kind === 'direct' ? Boolean(partnerOf(c)?.online) : undefined,
  )));

  const others = state.users.filter((u) => u.id !== state.me.id).sort((a, b) => b.online - a.online);
  $('people').replaceChildren(...others.map((u) => row(u.name, '', 0, false, () => openPerson(u.id), u.online)));
  $('nobody').hidden = others.length > 0;
  $('new-group').disabled = others.length === 0;

  const unread = state.chats.reduce((sum, c) => sum + c.unread, 0);
  document.title = unread ? `(${unread}) LAN Share` : 'LAN Share';
  renderHeader();
}

function renderHeader() {
  const chat = current === null ? null : chatById(current);
  $('app').classList.toggle('open', Boolean(chat));
  $('thread').hidden = !chat;
  $('empty').hidden = Boolean(chat);
  if (!chat) return;
  $('title').textContent = chat.name;
  if (chat.kind === 'direct') $('subtitle').textContent = partnerOf(chat)?.online ? 'Online' : 'Offline';
  else if (chat.kind === 'everyone') $('subtitle').textContent = `Everybody who joined (${chat.members.length})`;
  else $('subtitle').textContent = chat.members.map(nameOf).join(', ');
  $('add-people').hidden = $('leave').hidden = chat.kind !== 'group';
}

// ---- conversation ----
async function openPerson(id) {
  await attempt(async () => {
    const { chat } = await api('/api/direct', { user: id });
    if (!chatById(chat)) state = await api('/api/state');
    await openChat(chat);
  });
}

async function openChat(id) {
  if (current !== null) drafts.set(current, $('text').value);
  current = id;
  messages = [];
  hasOlder = false;
  $('text').value = drafts.get(id) ?? '';
  stick = true;
  renderMessages();
  render();
  growComposer(); // only after render(): a hidden box measures as 0 pixels high
  await attempt(loadLatest);
  if (matchMedia('(min-width: 721px)').matches) $('text').focus();
}

function closeChat() {
  if (current !== null) drafts.set(current, $('text').value);
  current = null;
  messages = [];
  render();
}

async function loadLatest() {
  const id = current;
  const page = (await api(`/api/chats/${id}/messages`)).messages;
  if (id !== current) return; // another chat was opened meanwhile
  // After a long disconnect the new page may not connect to the old ones: start over then.
  const overlaps = messages.length && page.length && page[0].id <= messages[messages.length - 1].id;
  if (!overlaps) {
    const newest = page.length ? page[page.length - 1].id : 0;
    messages = messages.filter((m) => m.id > newest);
    hasOlder = page.length >= 50;
  }
  addMessages(page, true);
  markRead();
}

function addMessages(added, jump = false) {
  const known = new Set(messages.map((m) => m.id));
  messages = messages.concat(added.filter((m) => !known.has(m.id))).sort((a, b) => a.id - b.id);
  renderMessages();
  if (jump || added.some((m) => m.sender === state.me.id)) stick = true;
  if (stick) scrollToEnd();
}

function scrollToEnd() { $('messages').scrollTop = $('messages').scrollHeight; }

// While the reader is at the newest message, stay there when the space changes: the text box
// grows, the phone keyboard opens, or a picture finishes loading.
let stick = true;
$('messages').addEventListener('scroll', () => {
  const box = $('messages');
  stick = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
});
const spaceObserver = new ResizeObserver(() => { if (stick) scrollToEnd(); });
spaceObserver.observe($('messages'));
spaceObserver.observe($('log'));

// iPhones lay the keyboard over the page instead of shrinking it, which would cover the text box.
if (window.visualViewport) {
  visualViewport.addEventListener('resize', () => {
    if (visualViewport.scale !== 1) return; // zoomed in, not the keyboard
    document.body.style.height = `${visualViewport.height}px`;
    window.scrollTo(0, 0);
  });
}

function renderMessages() {
  const chat = current === null ? null : chatById(current);
  $('older').hidden = !hasOlder;
  const nodes = [];
  let day = '';
  let lastSender = null;
  for (const message of messages) {
    const time = new Date(message.time * 1000);
    const messageDay = time.toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
    if (messageDay !== day) {
      day = messageDay;
      lastSender = null;
      nodes.push(el('li', 'day', day));
    }
    const mine = message.sender === state.me.id;
    const item = el('li', mine ? 'message mine' : 'message');
    if (!mine && chat?.kind !== 'direct' && message.sender !== lastSender) {
      item.append(el('p', 'who', nameOf(message.sender)));
    }
    lastSender = message.sender;
    if (message.file) item.append(...fileNodes(message));
    else item.append(el('p', 'body', message.text));
    item.append(el('time', '', time.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })));
    nodes.push(item);
  }
  $('log').replaceChildren(...nodes);
}

// Reuse image elements across renders so they don't flicker or download again.
const images = new Map();
function fileNodes(message) {
  const url = `/api/files/${message.id}`;
  const nodes = [];
  if (IMAGE.test(message.file.name) && message.file.size < 15 * 1024 * 1024) {
    let image = images.get(message.id);
    if (!image) {
      image = el('img');
      image.alt = message.file.name;
      image.src = url;
      images.set(message.id, image);
    }
    nodes.push(image);
  }
  const about = el('div', 'about');
  about.append(el('p', 'body', message.file.name), el('p', 'size', size(message.file.size)));
  const download = el('a', 'download', 'Download');
  download.href = url;
  download.download = message.file.name; // saves pictures too, instead of opening them
  download.setAttribute('aria-label', `Download ${message.file.name}`);
  const line = el('div', 'file');
  line.append(about, download);
  nodes.push(line);
  return nodes;
}

function markRead() {
  const chat = current === null ? null : chatById(current);
  const last = messages[messages.length - 1];
  if (!chat || !last || document.visibilityState !== 'visible') return;
  if (chat.unread || last.sender !== state.me.id) {
    chat.unread = 0;
    api(`/api/chats/${chat.id}/read`, { message: last.id }).catch(() => {});
    render();
  }
}

$('older').addEventListener('click', () => attempt(async () => {
  const id = current;
  const page = (await api(`/api/chats/${id}/messages?before=${messages[0].id}`)).messages;
  if (id !== current) return;
  hasOlder = page.length >= 50;
  stick = false;
  const box = $('messages');
  const fromEnd = box.scrollHeight - box.scrollTop;
  messages = page.concat(messages);
  renderMessages();
  box.scrollTop = box.scrollHeight - fromEnd; // keep the reader's place
}));
$('back').addEventListener('click', closeChat);
document.addEventListener('visibilitychange', () => { if (state) markRead(); });

// ---- sending ----
window.addEventListener('resize', growComposer); // the text may wrap differently now
function growComposer() {
  const text = $('text');
  text.style.height = 'auto';
  if (text.scrollHeight) text.style.height = `${Math.min(text.scrollHeight + 2, 140)}px`;
}

let sending = false;
async function sendText() {
  const chat = current;
  const text = $('text').value.trim();
  if (!text || sending) return;
  sending = true;
  const sent = await attempt(async () => {
    const { message } = await api(`/api/chats/${chat}/messages`, { text });
    if (chat === current) addMessages([message]);
  });
  sending = false;
  if (!sent) return; // keep the text so it can be sent again
  if (chat === current) {
    if ($('text').value.trim() === text) $('text').value = '';
    growComposer();
  } else {
    drafts.delete(chat);
  }
}

$('composer').addEventListener('submit', (e) => { e.preventDefault(); $('text').focus(); sendText(); });
$('text').addEventListener('input', growComposer);
$('text').addEventListener('keydown', (e) => {
  // On phones Enter makes a new line; there is a Send button.
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && matchMedia('(hover: hover)').matches) {
    e.preventDefault();
    sendText();
  }
});

// Files go one after another, to the chat that was open when they were chosen.
let uploadQueue = Promise.resolve();
function sendFiles(files) {
  const chat = current;
  if (chat === null) return;
  for (const file of files) {
    if (state.max_upload && file.size > state.max_upload - 4096) {
      toast(`${file.name} is larger than the limit of ${size(state.max_upload)}`);
      continue;
    }
    const item = el('li');
    const progress = el('progress');
    progress.max = 1;
    progress.value = 0;
    const cancel = el('button', '', 'Cancel');
    cancel.type = 'button';
    item.append(el('span', '', `${file.name} to ${chatById(chat)?.name ?? 'chat'}`), progress, cancel);
    $('uploads').append(item);
    const job = { cancelled: false, xhr: null };
    cancel.addEventListener('click', () => { job.cancelled = true; job.xhr?.abort(); item.remove(); });
    uploadQueue = uploadQueue.then(() => (job.cancelled ? undefined : upload(chat, file, progress, job))).then(() => item.remove());
  }
}

function upload(chat, file, progress, job) {
  return new Promise((resolve) => {
    const xhr = job.xhr = new XMLHttpRequest();
    xhr.open('POST', `/api/chats/${chat}/files`);
    xhr.setRequestHeader('X-LAN-Share', '1');
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) progress.value = e.loaded / e.total; };
    xhr.onload = () => {
      if (xhr.status === 401) location.reload();
      if (xhr.status >= 400) {
        let reason = `error ${xhr.status}`;
        try { reason = JSON.parse(xhr.responseText).error; } catch { /* keep the status */ }
        toast(`${file.name} was not sent: ${reason}`);
      }
      resolve();
    };
    xhr.onerror = () => { toast(`${file.name} was not sent: connection lost`); resolve(); };
    xhr.onabort = resolve;
    const form = new FormData();
    form.append('file', file);
    xhr.send(form);
  });
}

$('attach').addEventListener('click', () => $('file').click());
$('file').addEventListener('change', () => { sendFiles([...$('file').files]); $('file').value = ''; });
$('text').addEventListener('paste', (e) => {
  if (e.clipboardData.files.length) { e.preventDefault(); sendFiles([...e.clipboardData.files]); }
});
// Prevent the browser from navigating away when a file is dropped next to the chat.
document.addEventListener('dragover', (e) => {
  e.preventDefault();
  $('thread').classList.toggle('dropping', e.dataTransfer.types.includes('Files'));
});
document.addEventListener('dragleave', (e) => { if (!e.relatedTarget) $('thread').classList.remove('dropping'); });
document.addEventListener('drop', (e) => {
  e.preventDefault();
  $('thread').classList.remove('dropping');
  sendFiles([...e.dataTransfer.files]);
});

// ---- dialogs ----
for (const button of document.querySelectorAll('dialog .close')) {
  button.addEventListener('click', () => button.closest('dialog').close());
}

$('me').addEventListener('click', () => {
  $('profile-name').textContent = state.me.name;
  $('profile-code').textContent = state.me.code;
  $('profile').showModal();
});

let confirmPeople = null;
function choosePeople(title, action, withName, candidates, onConfirm) {
  $('people-title').textContent = title;
  $('people-ok').textContent = action;
  $('group-name-row').hidden = !withName;
  $('group-name').value = '';
  $('people-error').textContent = '';
  $('choices').replaceChildren(...candidates.map((user) => {
    const item = el('li');
    const label = el('label');
    const box = el('input');
    box.type = 'checkbox';
    box.value = user.id;
    label.append(box, user.name);
    item.append(label);
    return item;
  }));
  confirmPeople = onConfirm;
  $('people-dialog').showModal();
}

async function submitPeople() {
  const chosen = [...$('choices').querySelectorAll('input:checked')].map((box) => Number(box.value));
  if (!chosen.length) { $('people-error').textContent = 'Choose at least one person'; return; }
  $('people-ok').disabled = true;
  try {
    await confirmPeople(chosen);
    $('people-dialog').close();
  } catch (e) {
    $('people-error').textContent = e.message;
  } finally {
    $('people-ok').disabled = false;
  }
}
$('people-ok').addEventListener('click', submitPeople);
$('people-dialog').querySelector('form').addEventListener('submit', (e) => { e.preventDefault(); submitPeople(); });

$('new-group').addEventListener('click', () => {
  const others = state.users.filter((u) => u.id !== state.me.id);
  choosePeople('New group', 'Create group', true, others, async (members) => {
    const { chat } = await api('/api/groups', { name: $('group-name').value, members });
    await refresh();
    openChat(chat);
  });
});

$('add-people').addEventListener('click', () => {
  const chat = chatById(current);
  const others = state.users.filter((u) => !chat.members.includes(u.id));
  if (!others.length) return toast('Everyone is already in this group');
  choosePeople(`Add people to ${chat.name}`, 'Add', false, others, async (members) => {
    await api(`/api/chats/${chat.id}/members`, { members });
    await refresh();
  });
});

$('leave').addEventListener('click', () => {
  const chat = chatById(current);
  if (!confirm(`Leave ${chat.name}? Someone in the group has to add you again to get back in.`)) return;
  attempt(async () => { await api(`/api/chats/${chat.id}/leave`, {}); await refresh(); });
});

// ---- joining ----
function showJoin() {
  $('offline').hidden = true;
  $('app').hidden = true;
  $('join').hidden = false;
  $('join-name').focus();
}

$('join-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  $('join-error').textContent = '';
  try {
    await api('/api/join', { name: $('join-name').value, code: $('join-code').value });
    start();
  } catch (error) {
    $('join-error').textContent = error.message;
    if (error.status === 409) {
      $('join-code-row').hidden = false;
      $('join-code').focus();
    }
  }
});

start();
