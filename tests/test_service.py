"""Runs the service against a made-up sync server and replays what the firmware does at sleep."""
import base64,copy,importlib.util,io,json,os,re,sys,tempfile,threading,time,urllib.request,urllib.error,zipfile
from http.server import BaseHTTPRequestHandler as B,ThreadingHTTPServer as T
root=os.path.dirname(os.path.dirname(os.path.abspath(__file__))); st=tempfile.mkdtemp()+"/state.json"; top=[5]
b=io.BytesIO(); z=zipfile.ZipFile(b,"w"); z.writestr("mimetype","application/epub+zip"); z.writestr("OEBPS/content.opf","<package><metadata><dc:title>CrossPaper Dec 30 2026</dc:title></metadata></package>"); z.writestr("OEBPS/a1.xhtml","<p>News</p>"); z.close(); EPUB=b.getvalue()
class Up(B):
    def go(s):
        if s.headers.get("x-auth-key")!="pw": s.send_response(401);s.send_header("Content-Length","0");s.end_headers();return
        d=EPUB if s.path.endswith("epub") else json.dumps({"feeds":[{"title":"K","url":"x?latest=1"}],"articles":[{"id":top[0],"section":"K","title":f"N{top[0]}"}]}).encode()
        s.send_response(200);s.send_header("Content-Length",str(len(d)));s.end_headers();s.wfile.write(d)
    do_GET=do_POST=go
    def log_message(s,*a):pass
up=T(("127.0.0.1",0),Up);threading.Thread(target=up.serve_forever,daemon=True).start()
os.environ.update(SYNC_URL=f"http://127.0.0.1:{up.server_port}",STATE_FILE=st)
sp=importlib.util.spec_from_file_location("app",root+"/service/app.py");app=importlib.util.module_from_spec(sp);sp.loader.exec_module(app);app.log=lambda *a:None
sv=T(("127.0.0.1",0),app.Handler);threading.Thread(target=sv.serve_forever,daemon=True).start()
card={};calls=[]
def http(url,h):
    calls.append(url)
    try:
        with urllib.request.urlopen(urllib.request.Request(url,headers=h)) as r:return r.status,r.read()
    except urllib.error.HTTPError as e:return e.code,e.read()
def sleep(mf,eid,pw="pw",lose=False):   # PluginEvents.cpp deliverLine
    cfg={"base":f"http://127.0.0.1:{sv.server_port}","auth":base64.b64encode(b"u:"+pw.encode()).decode()}
    tok=card.get("name.json","");dl=mf["events"]["sleep.enter"]["download"]
    def sub(t,k):
        for a,v in cfg.items():t=t.replace("{cfg.%s}"%a,v)
        return t.replace("{token}",k).replace("{event.id}",eid).replace("{event.ts}","1798653720")
    def run(k):
        s,body=http(sub(dl["url"],k),{a:sub(v,k) for a,v in dl["headers"].items()})
        if s==200 and not lose: card[sub(dl["dest"],k)]=body
        return s
    s=run(tok)
    if s in(401,403) and "auth" in mf:
        r=mf["auth"]["request"];q,body=http(sub(r["url"],tok),{a:sub(v,tok) for a,v in r["headers"].items()})
        if q==200: tok=card["name.json"]=json.loads(body)["name"];s=run(tok)
    return s
bad=0
def ok(n,c,x=""):
    global bad;bad|=not c;print("PASS" if c else "FAIL",n,x)
papers=lambda:[k for k in card if k.startswith("/")]
new=json.load(open(root+"/paper-sync.crosspoint-plugin/device.json"))
old=copy.deepcopy(new);del old["auth"];dl=old["events"]["sleep.enter"]["download"];del dl["headers"]["X-Paper-Name"],dl["headers"]["X-Paper-Reader"];dl["dest"]="/CrossPaper/paper-{event.ts}-{event.id}.epub"
at=[time.mktime((2026,12,30,10,2,0,0,0,-1))];real=time.localtime;app.time=type("t",(),dict(vars(time),localtime=staticmethod(lambda *a:real(at[0])),strftime=staticmethod(lambda f,*a:time.strftime(f,*(a or (real(at[0]),)))),time=staticmethod(lambda:at[0])))
ok("wrong login saves nothing",sleep(new,"a-0","no")==401 and not card)
ok("first paper",sleep(new,"a-1")==200 and papers()==["/CrossPaper/CrossPaper Dec 30 2026 1002.epub"],papers())
def titled(x):return re.search(r"<dc:title>(.*?)</dc:title>",zipfile.ZipFile(io.BytesIO(x)).read("OEBPS/content.opf").decode())[1]
def rest(x):
    z=zipfile.ZipFile(io.BytesIO(x));return [(n,n.endswith(".opf") or z.read(n)) for n in z.namelist()]
ok("title has the time",titled(card[papers()[0]])=="CrossPaper Dec 30 2026 10:02",titled(card[papers()[0]]))
ok("everything else unchanged",rest(card[papers()[0]])==rest(EPUB))
ok("title is escaped",titled(app.retitle(EPUB,"A & <b>"))=="A &amp; &lt;b&gt;")
ok("not an EPUB: untouched",app.retitle(b"junk","x")==b"junk")
ok("nothing new: 404, no file",sleep(new,"b-1")==404 and len(papers())==1)
top[0]=6;at[0]+=60*60*10+33*60
ok("evening paper, new name",sleep(new,"c-1",lose=True)==200 and len(papers())==1)
at[0]+=3600;ok("failed download comes again, same name",sleep(new,"c-1")==200 and papers()[-1].endswith("Dec 30 2026 2035.epub"),papers()[-1])
top[0]=7;sleep(new,"d-1");top[0]=8;ok("two in one minute never share a name",sleep(new,"e-1")==200 and len(set(papers()))==4 and titled(card[papers()[-1]]).endswith("21:35 (2)"),titled(card[papers()[-1]]))
top[0]=9;at[0]=time.mktime((2026,12,31,0,5,0,0,0,-1));sleep(new,"f-1");ok("just after midnight",papers()[-1].endswith("Dec 31 2026 0005.epub"),papers()[-1])
top[0]=10;ok("plugin 1.1.1 still works",sleep(old,"g-1")==200 and papers()[-1]=="/CrossPaper/paper-1798653720-g-1.epub" and card[papers()[-1]]==EPUB)
ok("name for an unknown event is 404",http(f"http://127.0.0.1:{sv.server_port}/paper/name?id=zz",{"Authorization":"Basic "+base64.b64encode(b"u:pw").decode()})[0]==404)
ok("no illegal SD characters",not any(re.search(r'[<>:"\\|?*]',k) for k in papers()))
sys.exit(bad)
