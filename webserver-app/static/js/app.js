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
function showToast(text, undoName) {
  toast.hidden = false;
  byId('toast-text').textContent = text;
  byId('toast-undo').hidden = !undoName;
  byId('toast-undo').onclick = () => restore(undoName);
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
async function send(method, action, name) {
  const response = await fetch(`/${action}/${encodeURIComponent(name)}`, { method });
  const result = await response.json();
  if (!result.success) throw new Error(result.error);
}

async function remove(button) {
  const name = button.dataset.delete;
  const item = button.closest('[data-photo]');
  button.disabled = true;
  try {
    await send('DELETE', 'delete', name);
  } catch (error) {
    button.disabled = false;
    showToast(`Could not delete the photo: ${error.message}`);
    return;
  }
  const next = item.dataset.afterDelete;
  if (next) { // single photo: go on to the next one, and offer Undo there
    sessionStorage.setItem('deleted', name);
    if (next === 'reload') location.reload(); else location.replace(next);
    return;
  }
  const neighbour = item.nextElementSibling || item.previousElementSibling;
  item.remove();
  const count = document.querySelector('[data-photo-count]');
  if (count) count.textContent -= 1;
  (neighbour?.querySelector('[data-delete]') || byId('content')).focus();
  showToast('Photo deleted', name);
}

async function restore(name) {
  try {
    await send('POST', 'restore', name);
    if (location.pathname.startsWith('/photo/')) location.href = `/photo/${encodeURIComponent(name)}`;
    else location.reload();
  } catch (error) {
    showToast(`Could not restore the photo: ${error.message}`);
  }
}

document.addEventListener('click', e => {
  const button = e.target.closest('[data-delete]');
  if (button) remove(button);
});

const justDeleted = sessionStorage.getItem('deleted');
if (justDeleted) {
  sessionStorage.removeItem('deleted');
  showToast('Photo deleted', justDeleted);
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
