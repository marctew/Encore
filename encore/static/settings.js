// Encore's Settings page: connections, folders and the password. Saved keys never come back to the page;
// a blank key field keeps the saved one (Design Uniformity 7.2).
import { $, api, busy, el, plural, refreshHealth, showNeeds, toast, whileVisible } from './shell.js';

let rows = [], inputs = {};

function field(label, attrs, hint) {
  const input = el('input', { class: 'input', autocomplete: 'off', ...attrs });
  const box = el('label', { class: 'field' }, el('span', { class: 'label' }, label), input, hint ? el('span', { class: 'hint', style: 'display:block' }, hint) : null);
  return [box, input];
}

const keyField = (label, hasKey) => field(label, { type: 'password', placeholder: hasKey ? 'Saved – leave blank to keep' : 'Paste the API key' });

function indexerRow(indexer) {
  const [nameBox, name] = field('Name', { value: indexer.name });
  const [urlBox, url] = field('Address', { value: indexer.url, placeholder: 'https://' });
  const [keyBox, key] = keyField('API key', indexer.has_key);
  const row = { name, url, key };
  rows.push(row);
  const remove = el('button', { type: 'button', class: 'btn btn-ghost btn-sm', onclick: () => { rows.splice(rows.indexOf(row), 1); node.remove(); } }, 'Remove');
  const node = el('div', { class: 'well indexer' }, nameBox, urlBox, keyBox, el('div', { class: 'row', style: 'margin-top:12px' }, remove));
  return node;
}

function report(results) {
  $('report').replaceChildren(...results.map(r => el('li', { class: r.ok ? 'fine' : 'bad' }, r.text)));
}

async function save() {
  await api('/api/settings', { method: 'POST', body: JSON.stringify({
    indexers: rows.map(r => ({ name: r.name.value, url: r.url.value, key: r.key.value })),
    sab: { url: inputs.sabUrl.value, key: inputs.sabKey.value }, plex: { url: inputs.plexUrl.value },
    vinyl: { url: inputs.vinylUrl.value, token: inputs.vinylToken.value },
    screen: { url: inputs.screenUrl.value, token: inputs.screenToken.value, display: inputs.display.value },
    folders: { music: inputs.music.value, imports: inputs.imports.value, downloads: inputs.downloads.value },
    album_artist: $('albumArtist').checked,
    nightly: { wanted: $('nightWanted').checked, releases: $('nightReleases').checked, get: document.querySelector('[name=get]:checked').value === 'get' },
    alerts: { url: inputs.ntfyUrl.value, topic: inputs.topic.value, token: inputs.ntfyToken.value, address: inputs.address.value } }) });
  refreshHealth();
}

function screenProblem(text) {
  $('screenState').hidden = !text;
  $('screenState').textContent = text ? `${text}.` : '';
}

async function loadScreens(select, chosen) {
  const { displays, problem } = await api('/api/settings/screens');
  if (problem) return screenProblem(problem);
  const picked = select.value;                              // picked while the list was on its way
  if (chosen && !displays.some(d => d.ref === chosen)) displays.push({ ref: chosen, name: `${chosen} (not there now)` });
  select.replaceChildren(el('option', { value: '' }, 'None'), ...displays.map(d => el('option', { value: d.ref }, d.name)));
  select.value = picked;
}

async function load() {
  const current = await api('/api/settings');
  rows = [];
  $('indexers').replaceChildren(...current.indexers.map(indexerRow));
  const [sabUrlBox, sabUrl] = field('Address', { value: current.sab.url, placeholder: 'http://sabnzbd:8080' });
  const [sabKeyBox, sabKey] = keyField('API key', current.sab.has_key);
  const [plexBox, plexUrl] = field('Address', { value: current.plex.url, placeholder: 'http://plex:32400' });
  const [musicBox, music] = field('Music library', { value: current.folders.music, placeholder: '/mnt/media/Music' }, 'Albums Encore can file cleanly go here, as Artist/Album (Year).');
  const [importBox, imports] = field('Import folder', { value: current.folders.imports, placeholder: '/mnt/media/MusicImport' }, 'For albums that need you to file them: overlaps with what you own, or tags that need a look.');
  const [downloadBox, downloads] = field('Downloads', { value: current.folders.downloads, placeholder: '/mnt/media/Downloads/Encore' }, 'SABnzbd must see this same path.');
  const [ntfyBox, ntfyUrl] = field('ntfy server', { value: current.alerts.url, placeholder: 'https://ntfy.example.com' });
  const [topicBox, topic] = field('Topic', { value: current.alerts.topic, placeholder: 'encore' });
  const [tokenBox, ntfyToken] = field('Access token', { type: 'password', placeholder: current.alerts.has_token ? 'Saved – leave blank to keep' : 'Only if the topic needs one' });
  const [addressBox, address] = field("Encore's own address", { value: current.alerts.address, placeholder: location.origin }, 'So the alert can open Encore. Use the one that works away from home.');
  const [vinylBox, vinylUrl] = field('Address', { value: current.vinyl.url, placeholder: 'http://groovebox:8080' }, "The one on your own network is best: Encore reads it from here every 15 minutes.");
  const [vinylTokenBox, vinylToken] = field('Read token', { type: 'password', placeholder: current.vinyl.has_token ? 'Saved – leave blank to keep' : 'Paste the token' });
  const [screenBox, screenUrl] = field('Address', { value: current.screen.url, placeholder: 'http://vitalsigns:8080' }, "The one on your own network.");
  const [screenTokenBox, screenToken] = field('Control token', { type: 'password', placeholder: current.screen.has_token ? 'Saved – leave blank to keep' : "Vital Signs' own control token" }, 'It can change what every screen shows. Encore only puts new albums up.');
  const display = el('select', { class: 'input' }, el('option', { value: current.screen.display }, current.screen.display || 'None'));
  const displayBox = el('label', { class: 'field' }, el('span', { class: 'label' }, 'Screen'), display);
  displayBox.hidden = !current.screen.has_token;
  inputs = { screenUrl, screenToken, display, vinylUrl, vinylToken, sabUrl, sabKey, plexUrl, music, imports, downloads, ntfyUrl, topic, ntfyToken, address };
  $('alerts').replaceChildren(ntfyBox, topicBox, tokenBox, addressBox);
  $('albumArtist').checked = current.album_artist;
  $('nightWanted').checked = current.nightly.wanted;
  $('nightReleases').checked = current.nightly.releases;
  document.querySelector(`[name=get][value=${current.nightly.get ? 'get' : 'tell'}]`).checked = true;
  $('nightChoice').disabled = !current.nightly.wanted;
  $('sab').replaceChildren(sabUrlBox, sabKeyBox);
  $('plex').replaceChildren(plexBox);
  $('vinyl').replaceChildren(vinylBox, vinylTokenBox);
  const { problem, records, read_at: readAt } = current.vinyl;
  $('vinylState').hidden = !(problem || readAt);
  $('vinylState').classList.toggle('text-warning', !!problem);
  $('vinylState').textContent = problem ? `${problem}.` : `${plural(records, 'record')}, last read ${new Date(readAt * 1000).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}.`;
  $('screen').replaceChildren(screenBox, screenTokenBox, displayBox);
  $('testScreen').hidden = !current.screen.has_token;
  screenProblem(current.screen.problem);
  if (current.screen.has_token) loadScreens(display, current.screen.display).catch(() => {});
  $('folders').replaceChildren(musicBox, importBox, downloadBox);
  renderPassword(current.password);
}

$('nightWanted').onchange = () => { $('nightChoice').disabled = !$('nightWanted').checked; };

$('testScreen').onclick = event => busy(event.currentTarget, async () => {
  await save();
  await load();
  await api('/api/settings/screen', { method: 'POST' });
  toast('Sent. It should be on the screen now.');
});

$('testAlert').onclick = event => busy(event.currentTarget, async () => {
  await save();
  await load();
  await api('/api/settings/alert', { method: 'POST' });
  toast('Sent. It should be on your phone now.');
});

$('addIndexer').onclick = () => $('indexers').append(indexerRow({ name: '', url: 'https://', has_key: false }));

$('connections').onsubmit = event => {
  event.preventDefault();
  busy($('save'), async () => {
    await save();
    $('report').replaceChildren();
    toast('Saved.');
    await load();
  });
};

$('saveTest').onclick = event => busy(event.currentTarget, async () => {
  await save();
  $('report').replaceChildren(el('li', { class: 'muted' }, 'Testing…'));
  const { results } = await api('/api/settings/test', { method: 'POST' });
  report(results.map(r => ({ ok: r.ok, text: `${r.name}: ${r.text}` })));
  await load();
});

function renderPassword(on) {
  const [currentBox, current] = field('Current password', { type: 'password', autocomplete: 'current-password' });
  const [newBox, fresh] = field(on ? 'New password' : 'Password', { type: 'password', autocomplete: 'new-password' }, 'At least 8 characters.');
  const send = (button, next, done) => busy(button, async () => {
    await api('/api/password', { method: 'POST', body: JSON.stringify({ current: current.value, new: next }) });
    toast(done);
    if (!next) location.reload();
    else await load();
  });
  if (!on) {
    $('passwordBody').replaceChildren(
      el('p', { class: 'hint card-intro' }, 'Encore is open to anyone who can reach it. Set a password to show a sign-in screen first.'),
      newBox,
      el('div', { class: 'row', style: 'margin-top:16px' },
        el('button', { type: 'button', class: 'btn btn-primary btn-sm', onclick: event => send(event.currentTarget, fresh.value, 'Password is on.') }, 'Turn on password')));
    return;
  }
  const remove = el('button', { type: 'button', class: 'btn btn-danger btn-sm' }, 'Remove password');
  remove.onclick = async () => {
    if (!(await window.duConfirm(remove, 'Remove the password? Anyone who can reach Encore, including from outside your network, could use it.', 'Remove password'))) return;
    send(remove, '', 'Password is off.');
  };
  $('passwordBody').replaceChildren(
    el('p', { class: 'hint card-intro' }, 'A password is on. Signing in lasts 90 days on each device. Changing or removing it needs the current one.'),
    currentBox, newBox,
    el('div', { class: 'row', style: 'margin-top:16px' },
      el('button', { type: 'button', class: 'btn btn-ghost btn-sm', onclick: event => { if (fresh.value) send(event.currentTarget, fresh.value, 'Password changed.'); else toast('Type the new password first.', 'error'); } }, 'Change password'),
      remove));
}

async function loadYoutube() {
  const { version } = await api('/api/youtube');
  const update = el('button', { type: 'button', class: 'btn btn-ghost btn-sm' }, 'Update yt-dlp');
  update.onclick = () => busy(update, async () => {
    update.textContent = 'Updating…';
    try {
      const result = await api('/api/youtube/update', { method: 'POST' });
      toast(result.version === version ? 'yt-dlp is already up to date.' : `yt-dlp updated to ${result.version}.`);
      await loadYoutube();
    } finally { update.textContent = 'Update yt-dlp'; }
  });
  $('youtubeBody').replaceChildren(
    el('span', { class: 'small muted tabular' }, version ? `yt-dlp ${version}` : "yt-dlp isn't installed. Run scripts/update.sh, or update it here."), update);
}

load().catch(error => toast(error.message, 'error'));
loadYoutube().catch(error => toast(error.message, 'error'));
refreshHealth();
const refreshNeeds = () => api('/api/queue').then(({ jobs }) => showNeeds(jobs)).catch(() => {});
refreshNeeds();
whileVisible(refreshNeeds, 15000);
