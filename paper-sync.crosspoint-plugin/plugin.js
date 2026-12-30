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
    '<p style="color:#666">The full OPDS address of your CrossPoint Sync server, with the same login as KOReader Sync. Use a password you don\'t use anywhere else: a hash of it is stored on the SD card, and that hash can open your sync account.</p>';
  const el = (id) => container.querySelector('[data-id="' + id + '"]');
  const status = (text) => { el('status').textContent = text; };
  const utf8 = (text) => new TextEncoder().encode(text);
  const b64 = (text) => btoa(String.fromCharCode(...utf8(text)));

  // CrossPoint Sync takes MD5(password) in place of the password, so the real one never reaches the SD card.
  // Browsers have no MD5 of their own.
  function md5(text) {
    const data = utf8(text);
    const words = new Uint32Array((((data.length + 8) >> 6) + 1) * 16);
    data.forEach((byte, i) => { words[i >> 2] |= byte << (8 * (i % 4)); });
    words[data.length >> 2] |= 0x80 << (8 * (data.length % 4));
    words[words.length - 2] = data.length * 8;
    const shifts = [[7, 12, 17, 22], [5, 9, 14, 20], [4, 11, 16, 23], [6, 10, 15, 21]];
    const sum = [0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476];
    for (let block = 0; block < words.length; block += 16) {
      let [a, b, c, d] = sum;
      for (let i = 0; i < 64; i++) {
        const round = i >> 4;
        const mix = [(b & c) | (~b & d), (d & b) | (~d & c), b ^ c ^ d, c ^ (b | ~d)][round];
        const at = [i, 5 * i + 1, 3 * i + 5, 7 * i][round] % 16;
        const x = (a + mix + Math.floor(Math.abs(Math.sin(i + 1)) * 2 ** 32) + words[block + at]) | 0;
        const s = shifts[round][i % 4];
        [a, d, c, b] = [d, c, b, (b + ((x << s) | (x >>> (32 - s)))) | 0];
      }
      [a, b, c, d].forEach((v, i) => { sum[i] = (sum[i] + v) | 0; });
    }
    return sum.map((v) => [0, 8, 16, 24].map((s) => ((v >>> s) & 255).toString(16).padStart(2, '0')).join('')).join('');
  }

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
    const auth = b64(user + ':' + md5(pass));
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
