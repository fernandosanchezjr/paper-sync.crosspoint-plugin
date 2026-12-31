# Paper Sync

A plugin for e-readers running [CrossPoint](https://github.com/crosspoint-reader/crosspoint-reader) or CrossPlay. Each time the reader goes to sleep, it asks your server for a new CrossPaper, the daily paper made by [CrossPoint Sync](https://github.com/crosspoint-reader/crosspoint-sync). If there is one, it is saved in `/CrossPaper` with a readable name:

```
CrossPaper Dec 30 2026 1002.epub
CrossPaper Dec 30 2026 2035.epub
```

The Library shows them as "CrossPaper Dec 30 2026 10:02". If there is nothing new, the reader just goes to sleep.

**You need your own CrossPoint Sync server** and the small service in [`service/`](service) running next to it. Plugins can't read a feed or compare dates, so the service decides whether there is something new.

## Install

**From Plugin Hub:** look for Paper Sync in Community Plugins, on the reader or in its web page.

**From this repository, with Plugin Hub's web page**

1. On the reader, turn on Settings > Connectivity > Plugins, and install Plugin Hub from Home > Plugins.
2. Open File Transfer on the reader, then open the address it shows in a browser and go to Plugins.
3. On the Plugin Hub card, open **Custom catalogs** and add:

   ```
   https://raw.githubusercontent.com/fernandosanchezjr/paper-sync.crosspoint-plugin/main/catalog.json
   ```

4. Install Paper Sync from that catalog. Updates show up in the same place.

**By hand**

[Download this repository](https://github.com/fernandosanchezjr/paper-sync.crosspoint-plugin/archive/refs/heads/main.zip) and copy the *contents* of `paper-sync.crosspoint-plugin/` to `/plugins/paper-sync/` on the SD card. Then restart the reader.

## Run the service

Add this to the Docker Compose file that runs CrossPoint Sync, then run `docker compose up -d`:

```yaml
services:
  paper-sync:
    image: ghcr.io/fernandosanchezjr/paper-sync:latest
    restart: unless-stopped
    environment:
      TZ: America/New_York                    # used in the paper names
      SYNC_URL: http://crosspoint-sync:8080   # add your BASE_PATH if you set one
    volumes:
      - paper-sync-state:/state

volumes:
  paper-sync-state:
```

The image is for amd64 and arm64 (a Raspberry Pi with a 64-bit system, for example). To update, run `docker compose pull paper-sync` and `docker compose up -d paper-sync`.

Without Docker, `service/app.py` is one Python file with no dependencies. Set `SYNC_URL`, and `STATE_FILE` to a file it can write.

It listens on port 8000. Make `/paper/*` reach it on the same host as your OPDS address. With Caddy:

```
handle /paper/* {
    reverse_proxy paper-sync:8000
}
```

Then enter your full OPDS address (for example `https://your-server/opds`) and sync login on the plugin's card, and press Save. If the reader already has that server under OPDS, the card fills in the address and username. The card looks for the service under that address and at each level above it on the same host.

**Several people and readers can share one service.** Everyone on the same CrossPoint Sync server uses their own sync login, gets their own papers, and never sees anyone else's. Two readers on one account each get every paper (this needs plugin 1.3.0 or later: press Save once on each reader's card). There is one time zone for everybody, and one CrossPoint Sync server per service.

There is one new paper per day. If a feed's address contains `latest=1`, each new article in that feed also makes a new paper.

**Optional: open every paper with the newest post of one feed.** Set `LEAD_FEED` to the address of an RSS feed that carries its full text, such as a news digest you publish yourself. Each paper then starts with that feed's newest post, and a new post makes a new paper the next time a reader sleeps. The service reads the feed itself, so there is no waiting for CrossPoint Sync, but the post isn't in the papers you open there. Don't follow the same feed in CrossPaper too, or the post appears twice. Everyone who shares the service gets the same lead post.

**Optional: fill every new paper with the newest articles.** CrossPoint Sync makes one paper a day with 40 places, oldest articles first. If you get several papers a day (with `LEAD_FEED` or `latest=1`), they repeat the same articles once it is full. With `NEWEST_ARTICLES: "1"`, each new paper has up to 40 of the newest articles, spread across your feeds, and none that the last paper had. To make room, the service removes sent and outdated articles from CrossPaper with CrossPoint Sync's own "remove article". They are gone from there too, so today's paper in CrossPoint Sync shows only the latest set. Pages you saved yourself stay until they have been sent, and papers from earlier days aren't touched. If nothing new has come in, the articles stay as they were.

## Good to know

- Tested on a Seeed reTerminal Sticky with CrossPlay. Plain CrossPoint has the same plugin events, but this hasn't been tested there.
- The reader joins the last Wi-Fi network it used, and needs at least 20% battery.
- Older plugins don't tell readers apart: with two on one account, each paper goes to whichever asks first.
- After updating to 1.3.0 and pressing Save, the reader may get the current paper a second time.
- The service keeps sync logins in memory while it runs, to refresh feeds in the background. It never writes them to disk or to its log. The log does show usernames and headlines.
- Plugins can download at most 1 MB at sleep. The service compresses papers that are over it.
- The service also sets the title inside the paper to that name, with the time as 10:02 (SD cards don't allow a colon in file names), because the reader's Library lists titles and every paper of a day would look the same. CrossPoint Sync recognises its papers by exact title and contents, so these papers don't get their CrossPaper cover or highlight sources there, and finished ones may count as books.
- Use a sync password you don't use anywhere else. An MD5 hash of it is stored on the SD card, and that hash can open your sync account. Anyone with the card can read it, and so can anyone on the same Wi-Fi while File Transfer is open. Versions before 1.2.1 stored the password itself: after updating, enter it again and press Save.
- Use HTTPS outside your home network.

## How it works

For anyone changing the code, people and agents alike. `service/app.py` starts with the reasons behind the design.

| Path | What it is |
| --- | --- |
| `paper-sync.crosspoint-plugin/` | The plugin, exactly as it goes on the SD card. `device.json` is what the firmware runs at sleep; `plugin.js` is only the settings card in the browser. |
| `service/app.py` | The service. Python standard library only. |
| `service/Dockerfile`, `.github/workflows/service-image.yml` | The Docker image: tested, then published from `main`. |
| `catalog.json` | Lets Plugin Hub install from this repository. |
| `tests/` | They run the real service against a made-up sync server. |

At sleep, the firmware makes these requests, with the sync login as HTTP Basic:

1. `GET /paper/next.epub?id=<event id>` with `X-Paper-Name` and `X-Paper-Reader`. The answer is 404 when there is nothing new.
2. When there is a new paper, that name is out of date, so the answer is 401. The firmware takes that as "log in again" and calls `GET /paper/name?id=<event id>`, which returns `{"name": "CrossPaper Dec 30 2026 1002"}`.
3. It repeats the first request with the new name, gets 200 and the EPUB, and saves it as `/CrossPaper/<name>.epub`.

`GET /paper/check` tests a login and changes nothing. The settings card uses it to find the service.

| Setting | Default | |
| --- | --- | --- |
| `SYNC_URL` | `http://crosspoint-sync:8080` | CrossPoint Sync, including its `BASE_PATH` |
| `LEAD_FEED` | none | An RSS feed whose newest post opens every paper |
| `NEWEST_ARTICLES` | off | `1` fills every new paper with the newest articles, and removes older ones from CrossPaper |
| `STATE_FILE` | `/state/state.json` | What each reader was last sent: `{"accounts": {account: {reader id: record}}}`, and with `NEWEST_ARTICLES` the last paper's articles in `"papers"` |
| `TZ` | UTC | Used in the paper names |

Keep these true:

- **CrossPoint Sync checks the login before the service reads or stores anything for that account.**
- **The same event id again means the download failed**, so the same paper is sent again under the same name. A new id means the last one arrived.
- **A file name is never reused.** The reader keeps a book's cached pages when a plugin replaces the file, so it would show the old paper.
- **Names must be valid on an SD card** (no `: ? * " < > | / \`), and papers must be 1 MB or less.
- **Older plugins must keep working.** Without `X-Paper-Name` the paper is sent straight away. Without a valid `X-Paper-Reader`, all readers on an account count as one.

## Test

No dependencies, a few seconds each:

```
python3 -I tests/test_service.py
python3 -I tests/test_accounts.py
python3 -I tests/test_lead.py
python3 -I tests/test_newest.py
```

## Releasing a new version

Change the version in `manifest.json`, `device.json` and `catalog.json` (also in its `base` address), commit, push a matching tag such as `v1.2.3`, then push `main`. The catalog installs from the tag, so the tag must exist first. Then make a GitHub Release from the tag: Plugin Hub's Community Plugins list only picks up Releases.

The service image is separate: every change to `service/` on `main` is tested and published as `latest`.

## Support

If this is useful to you, you can [buy me a coffee](https://buymeacoffee.com/fernandosanchezjr).

## License

[MIT](LICENSE)
