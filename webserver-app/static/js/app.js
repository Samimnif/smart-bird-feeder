const byId = id => document.getElementById(id);

// ---- Display settings ----
const dialog = byId('preferences');
function showPreferences() {
  for (const [key, value] of Object.entries(preferences.current)) {
    const option = dialog.querySelector(`input[name="${key}"][value="${value}"]`);
    if (option) option.checked = true;
  }
}
byId('open-preferences').addEventListener('click', () => { showPreferences(); dialog.showModal(); });
dialog.addEventListener('change', e => preferences.set({ [e.target.name]: e.target.value }));
dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
byId('reset-preferences').addEventListener('click', () => { preferences.reset(); showPreferences(); });

document.addEventListener('change', e => {
  const form = e.target.closest('form[data-autosubmit]');
  if (!form) return;
  for (const select of form.querySelectorAll('select')) select.disabled = !select.value; // keep the URL short
  form.submit();
});
// The browser may restore the page with those selects still disabled
addEventListener('pageshow', () => {
  for (const select of document.querySelectorAll('form[data-autosubmit] select')) select.disabled = false;
});

// ---- Messages ----
const toast = byId('toast');
let toastTimer;
function showToast(text, undoNames) {
  toast.hidden = false;
  byId('toast-text').textContent = text;
  byId('toast-undo').hidden = !undoNames;
  byId('toast-undo').onclick = () => restore(undoNames);
  startToastTimer();
}
function startToastTimer() {
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.hidden = true; }, 15000);
}
// Don't take the message away while someone is using it
for (const type of ['pointerenter', 'focusin']) toast.addEventListener(type, () => clearTimeout(toastTimer));
for (const type of ['pointerleave', 'focusout']) toast.addEventListener(type, startToastTimer);
byId('toast-close').addEventListener('click', () => { toast.hidden = true; });

// ---- Delete and undo ----
const plural = n => `${n} photo${n === 1 ? '' : 's'}`;
const deletedText = names => names.length === 1 ? 'Photo deleted' : `${plural(names.length)} deleted`;

// Returns the photos that were really deleted or restored
async function send(action, names, extra = {}) {
  const response = await fetch(`/${action}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ names, ...extra }),
  });
  if (!response.ok) throw new Error('the server refused the request');
  const { done } = await response.json();
  if (!done.length) throw new Error(`no photos could be ${action}d`);
  return done;
}

// Offer Undo on the page that is shown next
function rememberDeleted(names) {
  try { sessionStorage.setItem('deleted', JSON.stringify(names)); } catch { /* too many or private mode */ }
}

async function remove(button) {
  const name = button.dataset.delete;
  const item = button.closest('[data-photo]');
  button.disabled = true;
  try {
    await send('delete', [name]);
  } catch (error) {
    button.disabled = false;
    showToast(`Not deleted: ${error.message}`);
    return;
  }
  const next = item.dataset.afterDelete;
  if (next) { // single photo: go on to the next one
    rememberDeleted([name]);
    if (next === 'reload') location.reload(); else location.replace(next);
    return;
  }
  const neighbour = item.nextElementSibling || item.previousElementSibling;
  item.remove();
  for (const count of document.querySelectorAll('[data-photo-count]')) count.textContent -= 1;
  if (item.querySelector('[data-favourite]')?.ariaPressed !== 'true') changeDeletable(-1);
  (neighbour?.querySelector('[data-delete]') || byId('content')).focus();
  showToast('Photo deleted', [name]);
}

async function restore(names) {
  try {
    await send('restore', names);
    if (names.length === 1 && location.pathname.startsWith('/photo/')) location.href = `/photo/${encodeURIComponent(names[0])}`;
    else location.reload();
  } catch (error) {
    showToast(`Not restored: ${error.message}`);
  }
}

document.addEventListener('click', e => {
  const button = e.target.closest('[data-delete]');
  if (button) remove(button);
});

// ---- Favourites ----
function changeDeletable(by) {
  const count = document.querySelector('[data-deletable-count]');
  if (count) count.textContent = Number(count.textContent) + by;
}
document.addEventListener('click', async e => {
  const button = e.target.closest('[data-favourite]');
  if (!button || button.disabled) return;
  const on = button.getAttribute('aria-pressed') !== 'true';
  button.disabled = true;
  try {
    await send('favourite', [button.dataset.favourite], { on });
    button.setAttribute('aria-pressed', on);
    const box = button.closest('[data-photo]')?.querySelector('.pick input');
    if (box) box.disabled = on;
    changeDeletable(on ? -1 : 1);
  } catch (error) {
    showToast(`Favourite not saved: ${error.message}`);
  }
  button.disabled = false;
  button.focus({ preventScroll: true });
});

const justDeleted = JSON.parse(sessionStorage.getItem('deleted'));
if (justDeleted) {
  sessionStorage.removeItem('deleted');
  showToast(deletedText(justDeleted), justDeleted);
}

// ---- Select several photos ----
if (byId('select-bar')) {
  const gallery = byId('gallery');
  const selected = new Set(); // may include photos on other pages
  const boxes = () => [...gallery.querySelectorAll('.pick input:enabled')]; // favourites are protected
  let lastBox;

  const update = () => {
    for (const box of boxes()) box.checked = selected.has(box.value);
    byId('selected-count').textContent = selected.size ? `${plural(selected.size)} selected` : 'None selected';
    byId('delete-selected').disabled = !selected.size;
  };
  const selecting = on => {
    gallery.classList.toggle('selecting', on);
    byId('select-bar').hidden = !on;
    byId('start-selecting').hidden = on;
    selected.clear();
    lastBox = null;
    update();
    (on ? boxes()[0] : byId('start-selecting'))?.focus({ preventScroll: true });
  };
  const toggle = (box, range) => {
    const add = !selected.has(box.value);
    const all = boxes();
    const [from, to] = [all.indexOf(range && lastBox ? lastBox : box), all.indexOf(box)].sort((a, b) => a - b);
    for (const { value } of all.slice(from, to + 1)) selected[add ? 'add' : 'delete'](value);
    lastBox = box;
    update();
  };

  byId('start-selecting').addEventListener('click', () => selecting(true));
  byId('stop-selecting').addEventListener('click', () => selecting(false));
  gallery.addEventListener('click', e => {
    if (!gallery.classList.contains('selecting')) return;
    const box = e.target.closest('.photo-card')?.querySelector('.pick input');
    if (!box) return;
    if (box.disabled) {
      e.preventDefault();
      showToast('Favourites are protected. Remove the star first to select this photo.');
      return;
    }
    if (e.target === box) { // let the browser tick it first
      setTimeout(() => toggle(box, e.shiftKey));
      return;
    }
    e.preventDefault(); // don't open the photo
    toggle(box, e.shiftKey);
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !dialog.open && gallery.classList.contains('selecting')) selecting(false);
  });
  byId('select-page').addEventListener('click', () => { boxes().forEach(box => selected.add(box.value)); update(); });
  byId('select-all')?.addEventListener('click', async () => {
    try {
      const params = new URLSearchParams(location.search);
      params.delete('page');
      const names = await (await fetch(`/photo-names?${params}`)).json();
      names.forEach(name => selected.add(name));
      update();
    } catch {
      showToast('Could not select all photos. Is the server reachable?');
    }
  });
  byId('delete-selected').addEventListener('click', async () => {
    const names = [...selected];
    const visible = new Set(boxes().map(box => box.value));
    const elsewhere = names.filter(name => !visible.has(name)).length;
    if (elsewhere && !confirm(`Delete ${plural(names.length)}? ${elsewhere} of them ${elsewhere === 1 ? 'is' : 'are'} on other pages.`)) return;
    byId('delete-selected').disabled = true;
    try {
      rememberDeleted(await send('delete', names));
      location.reload();
    } catch (error) {
      update();
      showToast(`Not deleted: ${error.message}`);
    }
  });
}

// ---- Keyboard on the photo page ----
document.addEventListener('keydown', e => {
  if (!byId('delete-photo') || dialog.open || e.target.matches('input, select, textarea') || e.repeat || e.ctrlKey || e.metaKey || e.altKey) return;
  const target = { ArrowLeft: 'newer', ArrowRight: 'older', Delete: 'delete-photo' }[e.key];
  if (target) byId(target)?.click();
});

// ---- "5 minutes ago" ----
const relative = new Intl.RelativeTimeFormat('en', { numeric: 'auto' });
function updateTimes() {
  for (const element of document.querySelectorAll('[data-ago]')) {
    const seconds = Math.max(0, Date.now() / 1000 - element.dataset.ago);
    const [unit, size] = seconds < 3600 ? ['minute', 60] : seconds < 86400 ? ['hour', 3600] : ['day', 86400];
    element.textContent = seconds < 60 ? 'just now' : relative.format(-Math.floor(seconds / size), unit);
  }
}
updateTimes();
setInterval(updateTimes, 30000);

// ---- Live page: show new photos without reloading ----
if (byId('live')) {
  setInterval(async () => {
    const live = byId('live');
    if (document.hidden || dialog.open) return;
    try {
      const html = await (await fetch('/')).text();
      const fresh = new DOMParser().parseFromString(html, 'text/html').getElementById('live');
      if (!fresh || fresh.dataset.key === live.dataset.key) return;
      const hadFocus = live.contains(document.activeElement);
      live.replaceWith(fresh);
      if (hadFocus) byId('content').focus({ preventScroll: true });
      updateTimes();
      showToast(`New at the feeder: ${fresh.querySelector('h1').textContent}`);
    } catch { /* server unreachable, try again later */ }
  }, 15000);
}
