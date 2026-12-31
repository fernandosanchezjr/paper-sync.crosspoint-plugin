"""Several accounts and readers at once, against a made-up sync server where every account has its own paper."""
import base64, importlib.util, io, json, os, re, sys, tempfile, threading, time, urllib.error, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
state_file = tempfile.mkdtemp() + "/state.json"
passwords = {"ann": "a", "bob": "b", **{f"u{i}": f"p{i}" for i in range(20)}}
edition = {u: i * 100 + 1 for i, u in enumerate(passwords)}
refreshed, slow = [], {}


def epub(user):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("c.opf", "<dc:title>CrossPaper</dc:title>")
        z.writestr("a.xhtml", f"paper of {user}")
    return out.getvalue()


class Sync(BaseHTTPRequestHandler):
    def do_GET(self):
        user = self.headers.get("x-auth-user")
        good = passwords.get(user) == self.headers.get("x-auth-key")
        if good:
            time.sleep(slow.get(user, 0))
        if self.path.endswith("refresh"):
            refreshed.append((user, good))
        body = epub(user) if self.path.endswith("epub") else json.dumps({
            "feeds": [{"title": "K", "url": "x?latest=1"}],
            "articles": [{"id": edition.get(user, 0), "section": "K", "title": f"news of {user}"}]}).encode()
        body = body if good else b""
        self.send_response(200 if good else 401)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    do_POST = do_GET

    def log_message(self, *a):
        pass


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}"


os.environ.update(SYNC_URL=serve(Sync), STATE_FILE=state_file)
spec = importlib.util.spec_from_file_location("app", root + "/service/app.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
app.log = lambda *a: None
base = serve(app.Handler)
failed = False


def ok(name, passed, detail=""):
    global failed
    failed |= not passed
    print("PASS" if passed else "FAIL", name, detail)


def get(path, user, reader=None, name=None, password=None):
    headers = {"Authorization": "Basic " + base64.b64encode(f"{user}:{password or passwords[user]}".encode()).decode()}
    if reader is not None:
        headers["X-Paper-Reader"] = reader
    if name is not None:
        headers["X-Paper-Name"] = "name=" + name
    try:
        with urllib.request.urlopen(urllib.request.Request(base + path, headers=headers)) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def sleep(user, event, reader=None):
    """What the firmware does: ask, log in for the name on a 401, ask again. Returns (status, whose paper)."""
    code, body = get(f"/paper/next.epub?id={event}", user, reader, "old")
    if code == 401:
        code, body = get(f"/paper/name?id={event}", user, reader)
        if code == 200:
            code, body = get(f"/paper/next.epub?id={event}", user, reader, json.loads(body)["name"])
    return code, zipfile.ZipFile(io.BytesIO(body)).read("a.xhtml").decode()[9:] if code == 200 else None


# The state file from before accounts were kept apart goes to the first account that logs in, and only to it.
json.dump({"id": "old-1", "key": edition["ann"], "title": "t", "sent": 5}, open(state_file, "w"))
ok("wrong password claims nothing", get("/paper/next.epub?id=x-0", "bob", password="no")[0] == 401
   and "accounts" not in json.load(open(state_file)))
ok("upgrade: the paper she has isn't sent again", sleep("ann", "ann-1") == (404, None))
ok("upgrade: a reader with an id is a new one and gets it", sleep("ann", "ann-0", "cccc") == (200, "ann"))
ok("and the old record is kept for the reader without one", sleep("ann", "ann-1")[0] == 404)
edition["ann"] += 1
ok("upgrade: the next one is", sleep("ann", "ann-2") == (200, "ann"))
ok("a second account gets its own paper", sleep("bob", "bob-1") == (200, "bob"))
ok("each has nothing new after that", sleep("ann", "ann-3")[0] == sleep("bob", "bob-2")[0] == 404)

edition["bob"] += 1
ok("same event id, other account: not a resend", sleep("ann", "bob-9")[0] == 404 and sleep("bob", "bob-9") == (200, "bob"))
ok("one account can't see another's file name", get("/paper/name?id=bob-9", "ann")[0] == 404)
check = json.loads(get("/paper/check", "ann")[1])
ok("check shows only your own news", check["newest"] == "news of ann" and not check["waiting"], check)
ok("wrong password gets nothing", all(get(p, "bob", password="a")[0] == 401
   for p in ("/paper/check", "/paper/name?id=bob-9", "/paper/next.epub?id=bob-9")))

edition["ann"] += 1
ok("two readers on one account both get it", sleep("ann", "r1-1", "aaaa") == sleep("ann", "r2-1", "bbbb") == (200, "ann"))
ok("and only once each", sleep("ann", "r1-2", "aaaa")[0] == sleep("ann", "r2-2", "bbbb")[0] == 404)
edition["bob"] += 1
ok("unfilled or bad reader ids count as none", sleep("bob", "b-1", "{cfg.reader}")[0] == 200 and sleep("bob", "b-2", "../x")[0] == 404
   and sleep("bob", "b-3")[0] == 404)

crowd = [u for u in passwords if u.startswith("u")]
with ThreadPoolExecutor(40) as pool:
    got = list(pool.map(lambda j: (j[0], sleep(j[0], f"{j[0]}{j[1]}-1", j[1])), [(u, r) for u in crowd for r in ("one", "two")]))
ok("40 readers at once each get their own account's paper", all(result == (200, u) for u, result in got))
state = json.load(open(state_file))["accounts"]
ok("nothing lost in the state file", all(set(state[u]) == {"one", "two"} and all(r["key"] == edition[u] for r in state[u].values()) for u in crowd))

edition["ann"] += 1
edition["bob"] += 1
slow["ann"] = 1
with ThreadPoolExecutor(2) as pool:
    waiting = pool.submit(sleep, "ann", "slow-1")
    time.sleep(0.2)
    start = time.time()
    quick = sleep("bob", "quick-1")
    took = time.time() - start
    ok("a slow account doesn't hold up another", quick == (200, "bob") and took < 0.8 and waiting.result() == (200, "ann"), f"{took:.2f}s")
slow.clear()

passwords["ann"] = "changed"
refreshed.clear()
app.refresh_all()
ok("one expired login doesn't stop the others' refresh", ("ann", False) in refreshed and ("bob", True) in refreshed
   and "ann" not in app.logins and "bob" in app.logins)
edition["ann"] += 1
ok("the new password works", sleep("ann", "new-1") == (200, "ann"))
sys.exit(failed)
