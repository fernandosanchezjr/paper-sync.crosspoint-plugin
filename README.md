# Paper Sync

A plugin for e-readers running [CrossPoint](https://github.com/crosspoint-reader/crosspoint-reader) or CrossPlay. Each time the reader goes to sleep, it asks your server for a new CrossPaper, the daily paper made by [CrossPoint Sync](https://github.com/crosspoint-reader/crosspoint-sync). If there is one, it is saved in `/CrossPaper` with a readable name:

```
CrossPaper Dec 30 2026 1002.epub
CrossPaper Dec 30 2026 2035.epub
```

If there is nothing new, the reader just goes to sleep.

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

There is one new paper per day. If a feed's address contains `latest=1`, each new article in that feed also makes a new paper.

## Good to know

- Tested on a Seeed reTerminal Sticky with CrossPlay. Plain CrossPoint has the same plugin events, but this hasn't been tested there.
- The reader joins the last Wi-Fi network it used, and needs at least 20% battery.
- One server state means one reader: with two, each paper goes to whichever asks first.
- Plugins can download at most 1 MB at sleep. The service compresses papers that are over it.
- The service also sets the title inside the paper to that name, because the reader's Library lists titles and every paper of a day would look the same. CrossPoint Sync recognises its papers by exact title and contents, so these papers don't get their CrossPaper cover or highlight sources there, and finished ones may count as books.
- Use a sync password you don't use anywhere else. An MD5 hash of it is stored on the SD card, and that hash can open your sync account. Anyone with the card can read it, and so can anyone on the same Wi-Fi while File Transfer is open. Versions before 1.2.1 stored the password itself: after updating, enter it again and press Save.
- Use HTTPS outside your home network.

## Test

```
python3 -I tests/test_service.py
```

## Releasing a new version

Change the version in `manifest.json`, `device.json` and `catalog.json` (also in its `base` address), commit, and push a matching tag such as `v1.2.3`. The catalog installs from the tag, so it must exist.

The service image is separate: every change to `service/` on `main` is tested and published as `latest`.

## License

[MIT](LICENSE)
