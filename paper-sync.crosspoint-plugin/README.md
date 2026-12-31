# Paper Sync

Every time the reader goes to sleep, it joins Wi-Fi and asks your server for a new CrossPaper. If there is one, it is saved in /CrossPaper and "New CrossPaper saved" appears. If not, the reader just goes to sleep.

## What it needs

Your own CrossPoint Sync server with the paper-sync service next to it (see github.com/fernandosanchezjr/paper-sync.crosspoint-plugin), reachable at /paper/ under the OPDS address or any level above it on the same host. CrossPoint Sync alone is not enough.

## Set up, once

1. Turn on Settings > Connectivity > Plugins.
2. Open File Transfer and join your Wi-Fi.
3. In a browser, open the address the reader shows, then Plugins.
4. On the Paper Sync card, enter the full OPDS address of your CrossPoint Sync server (for example https://your-server/opds) and your sync username and password. If the reader already has that server under OPDS, the address and username are filled in. Press Save.

## Good to know

- It uses the last Wi-Fi network the reader joined, and the server must be reachable from there.
- It needs at least 20% battery.
- Each edition is a new file named after when it was fetched, like "CrossPaper Dec 30 2026 1002". Delete the old ones when you are done with them.
- Several readers can share one sync account: each gets every paper. After updating from a version before 1.3.0, enter the password and press Save once on each reader. The current paper may come a second time.
- Use a sync password you don't use anywhere else. An MD5 hash of it is stored on the SD card, and that hash can open your sync account.
