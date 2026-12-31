"""LEAD_FEED: every paper opens with that feed's newest post, and a new post makes a new edition."""
import base64, importlib.util, io, json, os, sys, tempfile, threading, urllib.error, urllib.request, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.etree import ElementTree
from xml.sax.saxutils import escape

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = {
    "mimetype": "application/epub+zip",
    "OEBPS/content.opf": '<package xmlns:dc="d"><metadata><dc:title>CrossPaper</dc:title></metadata><manifest><item id="nav" href="nav.xhtml"/>'
                         '<item id="a1" href="a1.xhtml"/></manifest><spine toc="ncx"><itemref idref="nav"/><itemref idref="a1"/></spine></package>',
    "OEBPS/nav.xhtml": '<html xmlns:epub="e"><nav epub:type="toc"><ol><li><span>News</span></li></ol></nav></html>',
    "OEBPS/toc.ncx": '<ncx><navMap><navPoint id="n1" playOrder="1"><content src="a1.xhtml"/></navPoint></navMap></ncx>',
    "OEBPS/a1.xhtml": "<p>News</p>"}
HOSTILE = ('<p onclick="x()">Tom & <b>Jerry<p>unclosed<br><img src="x.png"><script>alert("no")</script>&nbsp;&hearts;\x07'
           '<a href="javascript:x">bad</a> <a href="https://e.org/?a=1&b=2">good</a></div></p>')
post = {"guid": "g1", "title": "Morning <briefing> & a title that is quite a bit longer", "html": HOSTILE}
paper = {"files": FILES, "code": 200}
feed_up = [True]


class Fake(BaseHTTPRequestHandler):
    def do_GET(self):
        code = 200
        if self.path == "/feed":
            code = 200 if feed_up[0] else 500
            item = "" if not post else (f"<item><title>{escape(post['title'])}</title><guid>{post['guid']}</guid><dc:creator>me</dc:creator>"
                                        f"<content:encoded>{escape(post['html'].replace(chr(7), ''))}</content:encoded></item><item><title>older</title></item>")
            body = ('<rss xmlns:content="http://purl.org/rss/1.0/modules/content/" xmlns:dc="http://purl.org/dc/elements/1.1/">'
                    f"<channel><title>My feed</title>{item}</channel></rss>").encode()
        elif self.headers.get("x-auth-key") != "pw":
            code, body = 401, b""
        elif self.path.endswith("epub"):
            code, out = paper["code"], io.BytesIO()
            with zipfile.ZipFile(out, "w") as z:
                for name, text in paper["files"].items():
                    z.writestr(name, text)
            body = out.getvalue()
        else:
            body = json.dumps({"feeds": [], "articles": []}).encode()
        self.send_response(code)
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


fake = serve(Fake)
os.environ.update(SYNC_URL=fake, LEAD_FEED=fake + "/feed", STATE_FILE=tempfile.mkdtemp() + "/state.json")
spec = importlib.util.spec_from_file_location("app", root + "/service/app.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
logged = []
app.log = lambda *a: logged.append(" ".join(map(str, a)))
base = serve(app.Handler)
failed = False


def ok(name, passed, detail=""):
    global failed
    failed |= not passed
    print("PASS" if passed else "FAIL", name, detail)


def get(path, reader, name=None, password="pw"):
    headers = {"Authorization": "Basic " + base64.b64encode(f"u:{password}".encode()).decode(), "X-Paper-Reader": reader}
    if name:
        headers["X-Paper-Name"] = "name=" + name
    try:
        with urllib.request.urlopen(urllib.request.Request(base + path, headers=headers)) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def sleep(event, reader="r1"):
    code, body = get(f"/paper/next.epub?id={event}", reader, "old")
    if code == 401:
        name = json.loads(get(f"/paper/name?id={event}", reader)[1])["name"]
        code, body = get(f"/paper/next.epub?id={event}", reader, name)
    return code, zipfile.ZipFile(io.BytesIO(body)) if code == 200 else None


code, z = sleep("a-1")
names = z.namelist()
ok("the paper has the post", code == 200 and "OEBPS/lead.xhtml" in names and names[0] == "mimetype", names)
ok("every file is well-formed", all(ElementTree.fromstring(z.read(n)) is not None for n in names if n != "mimetype"))
opf, nav, ncx, lead = (z.read("OEBPS/" + n).decode() for n in ("content.opf", "nav.xhtml", "toc.ncx", "lead.xhtml"))
ok("first after the contents page", '<itemref idref="nav"/><itemref idref="lead"/><itemref idref="a1"/>' in opf)
ok("first in the contents", nav.index("lead.xhtml") < nav.index("News") and "My feed" in nav and "Morning &lt;briefing&gt; &amp;" in nav)
ok("contents order is renumbered", 'id="lead" playOrder="1"' in ncx and 'id="n1" playOrder="2"' in ncx)
ok("the title still has the time", ":" in opf.split("dc:title>")[1])
ok("text kept, the rest dropped", "Tom &amp; <b>Jerry" in lead and "♥" in lead and not any(x in lead for x in ("alert", "img", "onclick", "javascript")))
ok("web links kept", '<a href="https://e.org/?a=1&amp;b=2">good</a>' in lead)
ok("control characters are removed", app.printable("a\x07b\ud800c") == "abc")
ok("nothing new until the next post", sleep("a-2")[0] == 404)

post.update(guid="g2", title="Evening", html="<p>Second</p>")
code, z = sleep("b-1")
ok("a new post is there straight away", code == 200 and b"Second" in z.read("OEBPS/lead.xhtml"))
ok("another reader gets it too", sleep("c-1", "r2")[0] == 200)
ok("check says what is newest", json.loads(get("/paper/check", "r1")[1])["newest"] == "Evening")
ok("wrong password gets nothing", get("/paper/next.epub?id=z-1", "r1", password="no")[0] == 401)

post.update(guid="g3")
feed_up[0] = False
ok("feed down: an error, so the reader asks again", sleep("d-1")[0] == 502)
feed_up[0] = True
paper["code"] = 404
ok("no articles yet: nothing sent, nothing lost", sleep("d-1")[0] == 404)
paper["code"] = 200
ok("then it comes", sleep("d-1")[0] == 200)
post.update(guid="g4")
paper["files"] = {k: v for k, v in FILES.items() if "opf" not in k} | {"OEBPS/content.opf": "<package/>"}
code, z = sleep("e-1")
ok("unknown layout: the paper comes without it, and the log says so", code == 200 and "OEBPS/lead.xhtml" not in z.namelist()
   and any("LEFT OUT" in line for line in logged))
paper["files"] = FILES
post.clear()
ok("empty feed: nothing new", sleep("f-1")[0] == 404)
sys.exit(failed)
