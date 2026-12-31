"""paper-sync: hands an e-reader (CrossPoint or CrossPlay) each new CrossPaper exactly once.

The reader's plugin (paper-sync.crosspoint-plugin) makes one request every time it goes to sleep. CrossPlay plugins
can't read an OPDS feed or compare dates, so this service decides whether there is something new:
there is one edition per day, or, with a feed whose URL has latest=1, one for each new article in that feed.

Routes, all with the CrossPoint Sync login as HTTP Basic:
  GET /paper/next.epub?id=<event id>   200 + the EPUB when there is a new edition, else 404
  GET /paper/name?id=<event id>        200 + {"name": ...}, the file name for the paper on offer to that event
  GET /paper/check                     200 + JSON; tests the login and changes nothing

Why the id: CrossPlay keeps an event queued until it gets a 2xx and the file is safely on the card, and resends
it with the same id. So the same id again means that download failed: send the paper again. Another id
means the last one arrived.

Why the name: plugins get no readable date, but CrossPlay lets a plugin log in again after a 401 and use the
token it gets in the file name. So the "token" is the name: a request that doesn't carry the right
X-Paper-Name gets a 401, the reader fetches /paper/name and asks again. Without that header (plugin 1.1.1 and
older) the paper is sent straight away.

The name, with the time as 14:59, also becomes the title inside the EPUB, because that is what the reader's Library shows; otherwise
every paper of a day looks the same there. The cost: crosspoint-sync knows its papers by exact title and
contents, so a titled one gets no CrossPaper cover, highlight sources or "don't count as a book" there.

Who is who: crosspoint-sync checks every login before anything else happens here, and everything remembered is
filed under that account and the reader's own id (X-Paper-Reader, made up by the plugin when its settings are
saved). So accounts never see each other's papers, and two readers on one account each get every paper.
Plugins older than 1.3.0 send no reader id; those on one account count as one reader.

Logins are only kept in memory, to refresh feeds in the background so a sleeping reader isn't kept
waiting. After a restart, the reader's next request brings it back. Building the paper is left to the
request on purpose: it fills the day's 40 places, which should happen when a reader takes the paper.
"""

import base64
import binascii
import io
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UPSTREAM = os.environ.get("SYNC_URL", "http://crosspoint-sync:8080").rstrip("/")
STATE_FILE = os.environ.get("STATE_FILE", "/state/state.json")
REFRESH_SECONDS = 300          # crosspoint-sync itself refetches a feed at most every 30 minutes
MAX_EPUB = 1024 * 1024         # CrossPlay's MAX_EVENT_DOWNLOAD
ID = re.compile(r"^[\w-]{1,64}$")

guard = threading.Lock()       # for the state file and the two dicts below; never held during a request upstream
logins = {}                    # account -> its last accepted Authorization header
building = {}                  # account -> lock: one paper at a time per account, so accounts don't wait on each other


def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, file=sys.stderr, flush=True)


class Denied(Exception):
    pass


class NeedsName(Exception):
    pass


def credentials(auth):
    try:
        user, _, password = base64.b64decode(auth.split(None, 1)[1], validate=True).decode().partition(":")
    except (IndexError, binascii.Error, UnicodeDecodeError):
        raise Denied
    if not user or not password or not (user + password).isprintable():
        raise Denied
    return user, password


def call(auth, path, method="GET"):
    """crosspoint-sync's API takes its own headers; its OPDS routes take Basic. Send both."""
    user, password = credentials(auth)
    req = urllib.request.Request(UPSTREAM + path, method=method, headers={
        "Authorization": auth, "x-auth-user": user.encode().decode("latin-1"),
        "x-auth-key": password.encode().decode("latin-1"), "X-Forwarded-Proto": "https"})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        e.close()
        if e.code in (401, 403):
            raise Denied
        raise


def newest(auth):
    """(edition key, title) of the newest edition there is; key 0 when there is none yet."""
    paper = json.loads(call(auth, "/api/v1/newspaper"))
    sections = {f["title"] for f in paper["feeds"] if "latest=1" in f["url"]}
    if not sections:
        return int(time.strftime("%Y%m%d")), "Today's CrossPaper"
    briefings = [a for a in paper["articles"] if a.get("section") in sections and isinstance(a["id"], int)]
    top = max(briefings, key=lambda a: a["id"], default=None)
    return (top["id"], top["title"]) if top else (0, "")


def refresh(auth):
    call(auth, "/api/v1/newspaper/refresh", "POST")


def fit(epub):
    """crosspoint-sync stores EPUBs uncompressed, and full papers come close to the reader's limit. Compress
    one only when it is over."""
    if len(epub) <= MAX_EPUB:
        return epub
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(epub)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for name in src.namelist():        # same order; the mimetype entry must stay first and uncompressed
            stored = name == "mimetype"
            dst.writestr(name, src.read(name), zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED)
    small = out.getvalue()
    log(f"compressed the paper from {len(epub)} to {len(small)} bytes")
    if len(small) > MAX_EPUB:
        log(f"PAPER TOO BIG for the reader even so: its limit is {MAX_EPUB} bytes")
        raise ValueError("paper over 1 MB")
    return small


def title_for(name):
    """"... 2026 1459" is titled "... 2026 14:59"; SD cards don't allow a colon in the file name itself."""
    return re.sub(r"(\d\d)(\d\d)( \(2\))?$", r"\1:\2\3", name)


def retitle(epub, title):
    """The same EPUB with this title. One that isn't laid out as expected is sent as it is."""
    out = io.BytesIO()
    changed = 0
    try:
        with zipfile.ZipFile(io.BytesIO(epub)) as src, zipfile.ZipFile(out, "w") as dst:
            for item in src.infolist():    # keeps each entry's order, date and (no) compression
                data = src.read(item)
                if item.filename.endswith(".opf"):
                    data, changed = re.subn(rb"(<dc:title\b[^>]*>)[^<]*(</dc:title>)",
                                            lambda m: m[1] + escape(title).encode() + m[2], data, count=1)
                dst.writestr(item, data)
    except (zipfile.BadZipFile, KeyError) as e:
        log("could not open the paper to set its title:", e)
        return epub
    if not changed:
        log("no title found in the paper; sent as it is")
        return epub
    return out.getvalue()


def load_state():
    """{"accounts": {account: {reader id: record}}}. A record is
    {"id": last event answered with a paper, "key": its edition, "title", "sent", "offer": {"id", "name"}}."""
    try:
        with open(STATE_FILE) as f:
            state = json.load(f)
    except FileNotFoundError:
        return {"accounts": {}}
    except ValueError:
        log("state file is unreadable; starting over (current papers are sent again)")
        return {"accounts": {}}
    # Before accounts were kept apart, the file was one record. It goes to the first account that asks,
    # as its reader without an id: only plugins older than 1.3.0 can have made it.
    return state if "accounts" in state else {"accounts": {}, "before": state}


def record(user, reader):
    """What is remembered about this reader. Only call it once crosspoint-sync has accepted the login."""
    with guard:
        state = load_state()
    if not state["accounts"] and not reader:
        return state.get("before", {})
    return state["accounts"].get(user, {}).get(reader, {})


def remember(user, reader, **changes):
    with guard:
        state = load_state()
        readers = state["accounts"].setdefault(user, {})
        if "before" in state:
            readers[""] = state.pop("before")
        readers[reader] = {**readers.get(reader, {}), **changes}
        with open(STATE_FILE + ".tmp", "w") as f:
            json.dump(state, f)
        os.replace(STATE_FILE + ".tmp", STATE_FILE)


def file_name(user, reader, event_id):
    """The name for this event's paper; it stays the same when the paper is sent again."""
    offer = record(user, reader).get("offer", {})
    if offer.get("id") == event_id:
        return offer["name"]
    now = time.localtime()
    name = f"CrossPaper {time.strftime('%b', now)} {now.tm_mday} {now.tm_year} {time.strftime('%H%M', now)}"
    if offer.get("name") == name:          # never reuse a name: the reader would show the old paper's pages
        name += " (2)"
    remember(user, reader, offer={"id": event_id, "name": name})
    return name


def next_paper(auth, reader, event_id, has_name):
    """The EPUB to send, or None when the reader already has the newest edition.
    has_name is the file name the reader would use, or None for a plugin that doesn't ask for names."""
    newest(auth)                           # a wrong login stops here, before anything is read or kept
    user = credentials(auth)[0]
    with guard:
        one_at_a_time = building.setdefault(user, threading.Lock())
    with one_at_a_time:
        if logins.get(user) != auth:
            refresh(auth)                  # first request since a restart: nothing refreshed yet
            with guard:
                logins[user] = auth
        key, title = newest(auth)
        last = record(user, reader)
        retry = last.get("id") == event_id
        who = f"{user}/{reader or 'no reader id'}"
        if not key or (key == last.get("key") and not retry):
            log(f"{who}: nothing new")
            return None
        if has_name is not None and has_name != file_name(user, reader, event_id):
            raise NeedsName
        epub = call(auth, "/opds/crosspaper/today.epub")
        if has_name is not None:
            epub = retitle(epub, title_for(has_name))
        epub = fit(epub)
        key, title = newest(auth)          # building the paper may have pulled in a newer briefing
        remember(user, reader, id=event_id, key=key, title=title, sent=int(time.time()))
        log(f"{who}: {'resending' if retry else 'sending'} {len(epub)} bytes: {title}")
        return epub


def refresh_all():
    with guard:
        known = list(logins.items())
    for user, auth in known:
        try:
            refresh(auth)
        except Denied:
            log(f"{user}: login no longer accepted; waiting for the reader to send a new one")
            with guard:
                if logins.get(user) == auth:
                    del logins[user]
        except Exception as e:
            log(f"{user}: background refresh failed:", e)


def background():
    while True:
        time.sleep(REFRESH_SECONDS)
        refresh_all()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60                           # a stalled connection doesn't hold its thread forever

    def reply(self, code, body, ctype="text/plain; charset=utf-8", extra=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        auth = self.headers.get("Authorization", "")
        # Missing, or still the unfilled "{cfg.reader}" when the settings were saved by an older plugin: "".
        reader = self.headers.get("X-Paper-Reader", "")
        reader = reader if ID.match(reader) else ""
        try:
            if url.path == "/paper/check":
                key, title = newest(auth)
                user = credentials(auth)[0]
                sent = record(user, reader)
                log(f"{user}/{reader or 'no reader id'}: settings checked")
                body = {"ok": True, "newest": title, "waiting": bool(key) and key != sent.get("key"),
                        "last_sent": sent.get("sent")}
                return self.reply(200, json.dumps(body).encode(), "application/json")
            if url.path not in ("/paper/next.epub", "/paper/name"):
                return self.reply(404, b"Not found\n")
            event_id = urllib.parse.parse_qs(url.query).get("id", [""])[0]
            if not ID.match(event_id):
                return self.reply(400, b"Missing or bad id\n")
            if url.path == "/paper/name":
                newest(auth)                   # tests the login
                offer = record(credentials(auth)[0], reader).get("offer", {})
                if offer.get("id") != event_id:
                    return self.reply(404, b"No paper on offer\n")
                return self.reply(200, json.dumps({"name": offer["name"]}).encode(), "application/json")
            has_name = self.headers.get("X-Paper-Name")
            epub = next_paper(auth, reader, event_id, has_name and has_name.removeprefix("name="))
            if epub is None:
                return self.reply(404, b"Nothing new\n")
            return self.reply(200, epub, "application/epub+zip")
        except NeedsName:
            return self.reply(401, b"Ask /paper/name first\n")
        except Denied:
            log("login refused for", url.path)
            return self.reply(401, b"Wrong CrossPoint Sync username or password\n",
                              extra=[("WWW-Authenticate", 'Basic realm="CrossPoint Sync"')])
        except (BrokenPipeError, ConnectionResetError):
            log("reader hung up; it will ask again with the same id")
        except Exception as e:
            log("failed:", type(e).__name__, e)
            return self.reply(502, b"Could not get the paper\n")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    threading.Thread(target=background, daemon=True).start()
    log("paper-sync on :8000, upstream", UPSTREAM)
    ThreadingHTTPServer(("", 8000), Handler).serve_forever()
