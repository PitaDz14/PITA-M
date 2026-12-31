#!/usr/bin/env python3
"""PITA Stream System: on-demand TS/HLS/MPD -> HLS rebroadcaster.
Stdlib only + ffmpeg. Channels registry in channels.json (private).
Public: /<slug>/index.m3u8  Admin: /admin (token via ADMIN_TOKEN env).
"""
import json, os, re, shutil, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE = os.path.dirname(os.path.abspath(__file__))
REG = os.path.join(BASE, "channels.json")
OUT = os.path.join(BASE, "hls")
PORT = int(os.environ.get("PORT", "8080"))
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
MAX_CONCURRENT = int(os.environ.get("MAX_CONCURRENT", "6"))
IDLE_STOP = int(os.environ.get("IDLE_STOP_SECONDS", "180"))
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

def tool(name):
    for cand in (os.path.join(BASE, "bin", name + ".exe"),
                 os.path.join(BASE, "bin", name),
                 os.path.join(BASE, name + ".exe")):
        if os.path.exists(cand):
            return cand
    return name

lock = threading.Lock()
reg_lock = threading.RLock()  # طلب إداري واحد في كل مرة: قراءة السجل وتعديله وحفظه
procs = {}      # slug -> subprocess.Popen
last_seen = {}  # slug -> timestamp of last playlist/segment request
health = {}     # slug -> {"ok": bool, "at": ts, "note": str}

def load():
    for path in (REG, REG + ".bak"):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
        except Exception:
            continue
    return []

def save(channels):
    # ملف مؤقت فريد لكل خيط: الاسم المشترك كان يخلط كتابتين متزامنتين
    # فيفسد channels.json، فتقرأ load قائمة فارغة وتختفي قنوات.
    tmp = f"{REG}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(channels, f, ensure_ascii=False, indent=2)
        f.flush(); os.fsync(f.fileno())
    if os.path.exists(REG):
        try:
            with open(REG, "rb") as a, open(REG + ".bak", "wb") as b:
                b.write(a.read())
        except Exception:
            pass
    os.replace(tmp, REG)

def find(slug):
    for c in load():
        if c.get("slug") == slug:
            return c
    return None

def start(slug):
    with lock:
        p = procs.get(slug)
        if p and p.poll() is None:
            last_seen[slug] = time.time()
            return True, "running"
        running = sum(1 for x in procs.values() if x.poll() is None)
        if running >= MAX_CONCURRENT:
            return False, f"max concurrent ({MAX_CONCURRENT}) reached"
        ch = find(slug)
        if not ch or not ch.get("source"):
            return False, "channel not found"
        outdir = os.path.join(OUT, slug)
        shutil.rmtree(outdir, ignore_errors=True)
        os.makedirs(outdir, exist_ok=True)
        cmd = [tool("ffmpeg"), "-nostdin", "-loglevel", "error",
               "-reconnect", "1", "-reconnect_streamed", "1",
               "-reconnect_delay_max", "5", "-reconnect_on_network_error", "1", "-reconnect_on_http_error", "4xx,5xx", "-rw_timeout", "15000000",
               "-fflags", "+genpts+discardcorrupt",
               "-i", ch["source"],
               "-c", "copy", "-avoid_negative_ts", "make_zero",
               "-f", "hls", "-hls_time", "6",
               "-hls_list_size", "10",
               "-hls_flags", "delete_segments+omit_endlist+independent_segments+temp_file+program_date_time",
               "-hls_segment_filename", os.path.join(outdir, f"index{int(time.time())}_%d.ts"),
               os.path.join(outdir, "index.m3u8")]
        log = open(os.path.join(outdir, "ffmpeg.log"), "ab")
        procs[slug] = subprocess.Popen(cmd, stdout=log, stderr=log)
        last_seen[slug] = time.time()
        return True, "started"

def stop(slug):
    with lock:
        p = procs.pop(slug, None)
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
        shutil.rmtree(os.path.join(OUT, slug), ignore_errors=True)

def reaper():
    while True:
        time.sleep(20)
        now = time.time()
        for slug in list(procs):
            p = procs.get(slug)
            if p and p.poll() is not None:
                procs.pop(slug, None)
            elif now - last_seen.get(slug, now) > IDLE_STOP:
                ch = find(slug)
                if not (ch and ch.get("warm")):
                    stop(slug)
        for ch in load():
            if ch.get("warm"):
                p = procs.get(ch["slug"])
                if not p or p.poll() is not None:
                    start(ch["slug"])

def check_source(ch):
    """Probe source with ffprobe (short). Returns (ok, note)."""
    try:
        r = subprocess.run(
            [tool("ffmpeg"), "-v", "error", "-i", ch["source"],
             "-t", "1", "-f", "null", "-"],
            capture_output=True, text=True, timeout=25)
        ok = r.returncode == 0
        return ok, ("ok" if ok else "no video stream / unreachable")
    except Exception as e:
        return False, type(e).__name__

def health_loop():
    while True:
        for ch in load():
            p = procs.get(ch["slug"])
            if p and p.poll() is None:
                # تعمل الآن فهي سليمة؛ فحصها يفتح اتصالًا ثانيًا بالمصدر
                # وبعض المصادر تحسب الاتصالات المتزامنة على الحساب.
                health[ch["slug"]] = {"ok": True, "at": int(time.time()),
                                      "note": "يعمل الآن"}
                continue
            ok, note = check_source(ch)
            health[ch["slug"]] = {"ok": ok, "at": int(time.time()), "note": note}
        time.sleep(900)

ADMIN_HTML = """<!doctype html><html lang=ar dir=rtl><meta charset=utf-8>
<title>إدارة القنوات</title>
<style>body{font-family:system-ui;background:#0b1220;color:#e8eef7;margin:24px}
input,button{padding:8px;border-radius:8px;border:1px solid #334;background:#131c2e;color:#fff}
table{width:100%;border-collapse:collapse}td,th{padding:8px;border-bottom:1px solid #223;text-align:right}
.ok{color:#4ade80}.bad{color:#f87171}</style>
<h2>إدارة قنوات البث</h2><p>نسخة اللوحة: 2026-12-31 (3)</p>
<p>رمز الإدارة: <input id=tok type=password> <button onclick=load()>عرض</button> <span id=msg></span></p>
<table><thead><tr><th>الاسم</th><th>المسار</th><th>الحالة</th><th>يعمل الآن</th><th></th></tr></thead>
<tbody id=rows></tbody></table>
<h3>إضافة / تعديل</h3>
<p><input id=name placeholder="اسم القناة"> <input id=slugEl placeholder="slug">
<input id=source placeholder="رابط المصدر TS/HLS/MPD" size=50>
<button onclick=save()>حفظ</button></p>
<h3>تصدير / استيراد القائمة</h3>
<p><button onclick=exportList()>تصدير نسخة من القائمة</button>
<input type=file id=impFile accept=.json>
<button onclick=importList()>استيراد القائمة</button></p>
<h3>استيراد جماعي</h3>
<p>سطر لكل قناة بصيغة: الاسم | slug | رابط المصدر</p>
<p><textarea id=bulk rows=8 cols=80 dir=ltr></textarea></p>
<p><button onclick=imp()>استيراد الكل</button></p>
<script>
const H=()=>({'X-Admin-Token':tok.value,'Content-Type':'application/json'});
function busy(t){msg.textContent=t;document.querySelectorAll('button').forEach(b=>b.disabled=true)}
function done(t){msg.textContent=t;document.querySelectorAll('button').forEach(b=>b.disabled=false)}
async function load(){busy('جارٍ التحميل…');try{const r=await fetch('api/channels',{headers:H()});
 const d=await r.json();if(!r.ok){done('الرمز غير صحيح أو مرفوض ('+r.status+')');return}done('عدد القنوات: '+d.length);cache=d;rows.innerHTML=d.map(c=>`<tr><td>${c.name}</td>
 <td>/${c.slug}/index.m3u8</td>
 <td class=${c.health&&c.health.ok?'ok':'bad'}>${c.health?c.health.note:'لم يُفحص'}</td>
 <td>${c.running?'نعم':'لا'}</td>
 <td><button onclick=\"copyLink(\'${c.slug}\')\">نسخ رابط البث</button> <button onclick=\"edit('${c.slug}')\">تعديل</button> <button onclick=\"warm('${c.slug}')\">${c.warm?'دافئة ✓':'إبقاء دافئة'}</button> <button onclick="del('${c.slug}')">حذف</button></td></tr>`).join('')}catch(e){done('تعذر الاتصال بالخادم: '+e)}}
let editing=null, cache=[];
async function edit(slug){const c=cache.find(x=>x.slug===slug);if(!c)return;
 editing=slug;name.value=c.name;slugEl.value=c.slug;source.value=c.source;
 msg.textContent='تعديل: '+slug+' — غيّر ثم اضغط حفظ';window.scrollTo(0,document.body.scrollHeight)}
async function save(){busy('جارٍ الحفظ…');const r=await fetch('api/channels',{method:'POST',headers:H(),
 body:JSON.stringify({name:name.value,slug:slugEl.value.trim().toLowerCase(),source:source.value.trim(),editing})});
 const d=await r.json();if(!r.ok){done('لم يُحفظ: '+(d.error||r.status));return}
 editing=null;done('حُفظت القناة: '+d.url);load()}
function copyLink(slug){const base=location.href.replace(/admin.*$/,'');
 const link=base+slug+'/index.m3u8';
 navigator.clipboard.writeText(link).then(()=>alert('نُسخ الرابط: '+link),
 ()=>prompt('انسخ الرابط يدويًا:',link))}
async function exportList(){busy('جارٍ التصدير…');const r=await fetch('api/channels',{headers:H()});
 if(!r.ok){done('أدخل الرمز أولًا');return}
 const d=await r.json();const clean=d.map(c=>({name:c.name,slug:c.slug,source:c.source,warm:!!c.warm}));
 const a=document.createElement('a');
 a.href=URL.createObjectURL(new Blob([JSON.stringify(clean,null,2)],{type:'application/json'}));
 a.download='channels-backup.json';a.click();done('نُزّلت نسخة القائمة')}
async function importList(){busy('جارٍ استيراد القائمة…');const f=impFile.files[0];
 if(!f){done('اختر ملف القائمة أولًا');return}
 const text=await f.text();let list;
 try{list=JSON.parse(text)}catch(e){done('الملف ليس JSON صحيحًا');return}
 const r=await fetch('api/import',{method:'POST',headers:H(),
  body:JSON.stringify({list})});const d=await r.json();
 done('استُوردت '+d.added+' قناة، وتُرك '+d.skipped);load()}
async function warm(slug){busy('جارٍ التنفيذ…');const r=await fetch('api/warm',{method:'POST',headers:H(),
 body:JSON.stringify({slug})});const d=await r.json();
 done(d.warm?'القناة دافئة الآن وتفتح فورًا':'أُلغي الإبقاء الدافئ');load()}
async function imp(){busy('جارٍ الاستيراد…');const r=await fetch('api/import',{method:'POST',headers:H(),
 body:JSON.stringify({text:bulk.value})});const d=await r.json();
 if(!r.ok){done('فشل الاستيراد: '+(d.error||r.status));return}
 done('استُوردت '+d.added+' قناة، وتُرك '+d.skipped);load()}
async function del(s){if(confirm('حذف '+s+'؟')){busy('جارٍ الحذف…');await fetch('api/channels/'+s,
 {method:'DELETE',headers:H()});done('حُذفت '+s);load()}}
</script></html>"""

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_bytes(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def admin_ok(self):
        return bool(ADMIN_TOKEN) and (self.headers.get("X-Admin-Token") or '').strip() == ADMIN_TOKEN.strip()

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            return self.send_bytes(200, {"service": "pita-stream-system",
                "channels": [c["slug"] for c in load()]})
        if path == "/admin":
            return self.send_bytes(200, ADMIN_HTML, "text/html; charset=utf-8")
        if path == "/api/channels":
            if not self.admin_ok():
                return self.send_bytes(401, {"error": "admin token required"})
            out = []
            for c in load():
                p = procs.get(c["slug"])
                out.append({**c, "running": bool(p and p.poll() is None),
                            "health": health.get(c["slug"])})
            return self.send_bytes(200, out)
        m = re.match(r"^/([a-z0-9_-]+)/(index\.m3u8|index[\d_]+\.ts)$", path)
        if m:
            slug, fname = m.groups()
            if not find(slug):
                return self.send_bytes(404, {"error": "channel not found"})
            ok, note = start(slug)
            if not ok:
                return self.send_bytes(503, {"error": note})
            last_seen[slug] = time.time()
            fpath = os.path.join(OUT, slug, fname)
            for _ in range(60):  # wait up to ~30s; playlist needs 2 segments
                if os.path.exists(fpath) and os.path.getsize(fpath) > 0:
                    if fname.endswith(".ts"):
                        break
                    with open(fpath, "rb") as pf:
                        if pf.read().count(b".ts") >= 2:
                            break
                time.sleep(0.5)
            if not os.path.exists(fpath):
                return self.send_bytes(502, {"error": "source not producing segments"})
            with open(fpath, "rb") as f:
                data = f.read()
            ctype = ("application/vnd.apple.mpegurl" if fname.endswith(".m3u8")
                     else "video/mp2t")
            return self.send_bytes(200, data, ctype)
        return self.send_bytes(404, {"error": "not found"})

    def do_POST(self):
        with reg_lock:
            self._do_POST()

    def _do_POST(self):
        if urlparse(self.path).path == "/api/warm":
            if not self.admin_ok():
                return self.send_bytes(401, {"error": "admin token required"})
            n = int(self.headers.get("Content-Length", 0))
            try:
                slug = json.loads(self.rfile.read(n)).get("slug", "")
            except Exception:
                return self.send_bytes(400, {"error": "bad json"})
            chans = load(); found = None
            for c in chans:
                if c["slug"] == slug:
                    c["warm"] = not c.get("warm"); found = c
            if not found:
                return self.send_bytes(404, {"error": "channel not found"})
            save(chans)
            if found["warm"]:
                start(slug)
            return self.send_bytes(200, {"slug": slug, "warm": found["warm"]})
        if urlparse(self.path).path == "/api/import":
            if not self.admin_ok():
                return self.send_bytes(401, {"error": "admin token required"})
            n = int(self.headers.get("Content-Length", 0))
            try:
                body = json.loads(self.rfile.read(n))
            except Exception:
                return self.send_bytes(400, {"error": "bad json"})
            chans = load(); added = skipped = 0; changed = []
            items = []
            if isinstance(body.get("list"), list):
                for c in body["list"]:
                    if isinstance(c, dict):
                        # نسخة قديمة بلا علامة «دافئة» أصلًا: لا نمسح الحالية
                        items.append((str(c.get("name") or ""), str(c.get("slug") or ""),
                                      str(c.get("source") or ""),
                                      bool(c["warm"]) if "warm" in c else None))
            else:
                for line in str(body.get("text", "")).splitlines():
                    parts = [p.strip() for p in line.split("|")]
                    if len(parts) != 3:
                        skipped += 1; continue
                    items.append((parts[0], parts[1], parts[2], None))
            for name, raw_slug, source, warm in items:
                slug = raw_slug.strip().lower()
                if not re.fullmatch(r"[a-z0-9_-]+", slug) \
                        or not source.startswith(("http://", "https://")):
                    skipped += 1; continue
                old = next((c for c in chans if c["slug"] == slug), None)
                if warm is None:  # no warm flag in the import: keep the existing one
                    warm = bool(old and old.get("warm"))
                entry = {"name": name or slug, "slug": slug,
                         "source": source, "warm": warm}
                if old:  # الاستيراد يبقي القناة في مكانها، لا ينقلها لآخر القائمة
                    if old.get("source") != source:
                        changed.append(slug)  # مصدر جديد: العملية القديمة تبقى على القديم ما لم تُعاد
                    chans[chans.index(old)] = entry
                else:
                    chans.append(entry)
                added += 1
            save(chans)
            for slug in changed:
                stop(slug)
            for c in chans:  # restored warm channels start at once, not on first view
                if c.get("warm"):
                    start(c["slug"])
            return self.send_bytes(200, {"added": added, "skipped": skipped})
        if urlparse(self.path).path != "/api/channels":
            return self.send_bytes(404, {"error": "not found"})
        if not self.admin_ok():
            return self.send_bytes(401, {"error": "admin token required"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        except Exception:
            return self.send_bytes(400, {"error": "bad json"})
        slug = (body.get("slug") or "").strip().lower()
        if not SLUG_RE.match(slug) or not body.get("source"):
            return self.send_bytes(400, {"error": "slug (a-z0-9_-) and source required"})
        # التعديل يبقي القناة في مكانها وعلامة «دافئة» عليها، حتى إن تغيّر مسارها
        editing = str(body.get("editing") or "").strip().lower()
        channels = load()
        idx = next((i for i, c in enumerate(channels)
                    if editing and c.get("slug") == editing), None)
        if idx is None:
            idx = next((i for i, c in enumerate(channels)
                        if c.get("slug") == slug), None)
        old = channels[idx] if idx is not None else None
        entry = {"name": body.get("name") or slug, "slug": slug,
                 "source": body["source"].strip(),
                 "warm": bool(old and old.get("warm"))}
        if idx is None:
            channels.append(entry)
        else:
            channels[idx] = entry
            # مسار قديم مختلف صار مكررًا إن وُجدت قناة أخرى بالمسار الجديد
            channels = [c for i, c in enumerate(channels)
                        if i == idx or c.get("slug") != slug]
        save(channels)
        if old and old.get("slug") != slug:
            stop(old["slug"])
        stop(slug)  # restart with new source on next request
        if entry["warm"]:
            start(slug)
        return self.send_bytes(200, {"saved": slug, "url": f"/{slug}/index.m3u8"})

    def do_DELETE(self):
        with reg_lock:
            self._do_DELETE()

    def _do_DELETE(self):
        m = re.match(r"^/api/channels/([a-z0-9_-]+)$", urlparse(self.path).path)
        if not m:
            return self.send_bytes(404, {"error": "not found"})
        if not self.admin_ok():
            return self.send_bytes(401, {"error": "admin token required"})
        slug = m.group(1)
        save([c for c in load() if c.get("slug") != slug])
        stop(slug)
        return self.send_bytes(200, {"deleted": slug})

if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    if not os.path.exists(REG):
        save([])
    threading.Thread(target=reaper, daemon=True).start()
    threading.Thread(target=health_loop, daemon=True).start()
    print(f"pita-stream-system on :{PORT} max={MAX_CONCURRENT} idle={IDLE_STOP}s")
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
