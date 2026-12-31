"""NEWEST_ARTICLES: a made-up sync server with the real one's rules (40 places a day, oldest first, 200 listed)."""
import base64, importlib.util, io, json, os, re, sys, tempfile, threading, urllib.error, urllib.request, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TODAY = "2026-12-31"                       # on purpose not this computer's date: the server decides
articles, briefing, guard = [], [1], threading.Lock()


def add(n, section, issue=None):
    for _ in range(n):
        i = len(articles) + 1
        articles.append({"id": i, "section": section, "title": f"{section} {i}", "issue": issue, "created_at": i, "gone": False})


class Sync(BaseHTTPRequestHandler):
    def do_GET(self):
        code, body = 200, b"{}"
        with guard:
            live = [a for a in articles if not a["gone"]]
            if self.path == "/feed":
                body = f"<rss><channel><title>B</title><item><title>B{briefing[0]}</title><guid>{briefing[0]}</guid></item></channel></rss>".encode()
            elif self.command == "DELETE":
                articles[int(self.path.rsplit("/", 1)[1]) - 1]["gone"] = True
            elif self.path.endswith("today.epub"):
                have = [a for a in live if a["issue"] == TODAY]
                waiting = sorted((a for a in live if a["issue"] is None), key=lambda a: (a["section"] != "Saved", a["id"]))
                for a in waiting[:max(0, 40 - len(have))]:
                    a["issue"] = TODAY
                out = io.BytesIO()
                with zipfile.ZipFile(out, "w") as z:
                    z.writestr("OEBPS/content.opf", f"<dc:title>CrossPaper</dc:title><dc:date>{TODAY}</dc:date>")
                    z.writestr("ids", " ".join(str(a["id"]) for a in live if a["issue"] == TODAY))
                code, body = (200, out.getvalue()) if any(a["issue"] == TODAY for a in live) else (404, b"")
            elif self.command == "GET":
                kagi = [{"id": "kagi-1", "issue": None, "section": "Kagi", "title": "k"}]
                body = json.dumps({"feeds": [], "articles": live[::-1][:200] + kagi}).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    do_POST = do_DELETE = do_GET

    def log_message(self, *a):
        pass


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}"


def service(**env):
    fake = serve(Sync)
    os.environ.update(SYNC_URL=fake, LEAD_FEED=fake + "/feed", STATE_FILE=tempfile.mkdtemp() + "/state.json", **env)
    spec = importlib.util.spec_from_file_location("app", root + "/service/app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    app.log = lambda *a: None
    return serve(app.Handler)


failed = False


def ok(name, passed, detail=""):
    global failed
    failed |= not passed
    print("PASS" if passed else "FAIL", name, detail)


def sleep(event, reader="r1"):
    """The ids of the articles in the paper this reader gets, or None."""
    headers = {"Authorization": "Basic " + base64.b64encode(b"u:pw").decode(), "X-Paper-Reader": reader}
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{base}/paper/next.epub?id={event}", headers=headers)) as r:
            return {int(i) for i in zipfile.ZipFile(io.BytesIO(r.read())).read("ids").split()}
    except urllib.error.HTTPError:
        return None


def section(ids, name):
    return sum(articles[i - 1]["section"] == name for i in ids)


base = service(NEWEST_ARTICLES="")
add(30, "Old", "2026-12-30")
add(45, "News")
first = sleep("off-1")
briefing[0] += 1
ok("off: the same articles again, and nothing is removed", first == sleep("off-2") and len(first) == 40 and not any(a["gone"] for a in articles))

base = service(NEWEST_ARTICLES="1")
add(150, "News")
add(1, "Saved")
saved = len(articles)
add(150, "News")
add(5, "Quiet")
one = sleep("a-1")
newest = {a["id"] for a in articles[-5:]} | {i for i in range(len(articles) - 5 - 34, len(articles) - 4)}
ok("40 of the newest, however long the backlog", len(one) == 40 and one - {saved} <= newest, (min(one - {saved}), max(one)))
ok("a small feed isn't crowded out", section(one, "Quiet") == 5)
ok("a page saved by hand is in it", saved in one)
ok("another reader gets the same", sleep("b-1", "r2") == one)
ok("so does a resend", sleep("b-1", "r2") == one)
ok("nothing new after that", sleep("a-2") is None)

add(3, "News")
fresh = {a["id"] for a in articles[-3:]}
briefing[0] += 1
two = sleep("a-3")
ok("the next paper has the new ones and no repeats", fresh <= two and not two & one and len(two) <= 4, two)
briefing[0] += 1
ok("nothing new: a new briefing still comes, with the last articles", sleep("a-4") == two)
add(2, "News")
briefing[0] += 1
three = sleep("a-5")
ok("then only new ones again", three == {a["id"] for a in articles[-2:]}, three)
add(1, "News")
briefing[0] += 1
ok("a paper that never arrived: its articles come again with the newer ones", sleep("a-5") == three | {len(articles)})
ok("papers from earlier days are untouched", sum(a["issue"] == "2026-12-30" and not a["gone"] for a in articles) == 30)
sys.exit(failed)
