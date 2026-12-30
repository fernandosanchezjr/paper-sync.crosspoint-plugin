// Settings card for Paper Sync. Saves config.json next to device.json, which the firmware reads at sleep.
CrossPoint.registerPlugin(async (container, api) => {
  const CONFIG = api.dir + '/config.json';

  container.innerHTML =
    '<h2>Paper Sync</h2><p data-id="status">Loading…</p>' +
    '<div class="setting-row"><span class="setting-name">OPDS address</span>' +
    '<span class="setting-control"><input type="text" data-id="opds" placeholder="https://your-server/opds"></span></div>' +
    '<div class="setting-row"><span class="setting-name">Sync username</span>' +
    '<span class="setting-control"><input type="text" data-id="user" autocomplete="username"></span></div>' +
    '<div class="setting-row"><span class="setting-name">Sync password</span>' +
    '<span class="setting-control"><input type="password" data-id="pass" autocomplete="current-password"></span></div>' +
    '<div class="setting-row"><button type="button" class="btn-small btn-add" data-id="save">Save</button></div>' +
    '<p style="color:#666">The full OPDS address of your CrossPoint Sync server, with the same login as KOReader Sync. The login is stored in plain text on the SD card.</p>';
  const el = (id) => container.querySelector('[data-id="' + id + '"]');
  const status = (text) => { el('status').textContent = text; };
  const b64 = (text) => btoa(String.fromCharCode(...new TextEncoder().encode(text)));

  // The paper-sync service can sit under the OPDS address or at any level above it, depending on how the
  // server is set up. Try each, on that host only, and keep the one that answers.
  async function findService(opds, auth) {
    const [, origin, path] = opds.match(/^(https?:\/\/[^/?#]+)([^?#]*)/);
    const parts = path.split('/').filter(Boolean);
    let refused = false;
    for (let n = parts.length; n >= 0; n--) {
      const base = [origin, ...parts.slice(0, n)].join('/');
      const r = await api.relay('GET', base + '/paper/check', { Authorization: 'Basic ' + auth }, '');
      if (r.status === 401) refused = true;
      if (r.status !== 200) continue;
      let answer = null;
      try { answer = JSON.parse(r.body); } catch (e) { /* some other page */ }
      if (answer && answer.ok === true) return { base, answer };
    }
    throw new Error(refused ? 'wrong username or password' : 'no Paper Sync service found on that server');
  }

  el('save').onclick = async () => {
    const opds = el('opds').value.trim().replace(/\/+$/, '');
    const user = el('user').value.trim();
    const pass = el('pass').value;
    if (!/^https?:\/\/[^/]/.test(opds) || !user || !pass) {
      status('Fill in the OPDS address, username and password.');
      return;
    }
    const auth = b64(user + ':' + pass);
    el('save').disabled = true;
    status('Checking the login…');
    try {
      const { base, answer } = await findService(opds, auth);
      // Writing a file creates its folder; the firmware's own download at sleep doesn't.
      await api.writeFile('/CrossPaper/.paper-sync', b64('Paper Sync saves papers here.\n'));
      await api.writeFile(CONFIG, b64(JSON.stringify({ opds, base, user, auth })));
      el('pass').value = '';
      status('Saved. ' + (answer.waiting
        ? 'A new paper is waiting: it comes the next time the reader sleeps.'
        : 'Nothing new right now.'));
    } catch (e) {
      status('Not saved: ' + e.message);
    } finally {
      el('save').disabled = false;
    }
  };

  let saved = null;
  try {
    const r = await fetch('/download?path=' + encodeURIComponent(CONFIG));
    if (r.ok) saved = await r.json();
  } catch (e) { /* not set up yet */ }
  if (saved && saved.auth && saved.opds) {
    el('opds').value = saved.opds;
    el('user').value = saved.user;
    status('Set up. To change it, enter the password again.');
  } else {
    status('Not set up yet.');
  }
});
