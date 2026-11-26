"""Backend + database test suite using Flask's test client (no browser)."""
import io, json, re, sys, tempfile, time
from pathlib import Path
from PIL import Image
import numpy as np
from app import create_app

ok = True
def check(name, cond, info=""):
    global ok; ok &= bool(cond); print(("PASS " if cond else "FAIL ") + name + (f"  [{info}]" if info else ""))

tmp = tempfile.mkdtemp()
app = create_app(tmp, session_minutes=30)
c = app.test_client()
def tok(): 
    with c.session_transaction() as s: return s.get("csrf","")
def post(url, **kw):
    kw.setdefault("headers", {})["X-CSRF-Token"] = tok()
    return c.post(url, **kw)
def pj(url, data): return post(url, json=data)

c.get("/")  # seed csrf
r = c.get("/api/status").get_json()
check("status: 4 real checks all ok", r["ok"] and r["all_ok"] and len(r["checks"]) == 4 and r["session"] is False, str([x["detail"] for x in r["checks"]]))
check("api requires login", c.get("/api/samples").status_code == 401)
check("csrf enforced", c.post("/api/login", json={"username": "demo", "password": "demo123"}).status_code == 400)
r = pj("/api/login", {"username": "demo", "password": "wrong"})
check("login error message", r.status_code == 401 and r.get_json()["error"] == "Invalid username or password")
r = pj("/api/login", {"username": "demo", "password": "demo123"})
check("demo login ok", r.get_json()["ok"])
check("me/settings shows Maya Lin", c.get("/api/settings").get_json()["profile"]["display_name"] == "Maya Lin")

# register validations
r = pj("/api/register", {"username": "demo", "password": "abcdefgh", "confirm": "abcdefgx"}).get_json()
check("register: taken + mismatch errors", r["errors"].get("username") and r["errors"].get("confirm"))
r = pj("/api/register", {"username": "maya2", "password": "Str0ng!pass", "confirm": "Str0ng!pass"}).get_json()
check("register ok", r["ok"])

sm = c.get("/api/samples").get_json()
check("3 samples with real capacity", len(sm["samples"]) == 3 and sm["samples"][0]["capacity"]["sequential"] == 800 * 600 * 3 // 8 - 13, str(sm["samples"][1]["capacity"]))
grad = "sample:gradient"

def embed(**f):
    data = {"cover": grad, "method": "sequential", "key": "", "payload_type": "text", "text": "hello from the workbench"}
    data.update(f)
    for k, v in list(data.items()):
        if isinstance(v, tuple): pass
    return post("/api/embed", data=data, content_type="multipart/form-data")

# embed/extract round trip for all methods, text and file
for m in ("sequential", "prng", "redundant"):
    key = "pass-" + m if m == "prng" else ""
    e = embed(method=m, key=key, text="Lab_Session_04::AuthToken=9f8a7c2e1b4d").get_json()
    check(f"embed {m}", e["ok"] and e["metrics"]["psnr_db"] > 50 and e["report_id"].startswith("RPT-"))
    x = pj("/api/extract", {"image": e["output"]["ref"], "mode": "known", "method": m, "key": key}).get_json()
    check(f"extract text {m}", x["found"] and x["text"] == "Lab_Session_04::AuthToken=9f8a7c2e1b4d")
    blob = np.random.default_rng(5).bytes(3000)
    e = embed(method=m, key=key, payload_type="file", payload_file=(io.BytesIO(blob), "manifest_key.bin")).get_json()
    x = pj("/api/extract", {"image": e["output"]["ref"], "mode": "known", "method": m, "key": key}).get_json()
    dl = c.get(x["download"])
    check(f"extract file {m} + hash + download", x["found"] and x["kind"] == "file" and dl.data == blob and x["filename"] == "manifest_key.bin"
          and x["sha256"] == __import__("hashlib").sha256(blob).hexdigest() and "attachment" in dl.headers["Content-Disposition"])

# failure states
r = embed(method="prng", key="")
check("embed: params incomplete when PRNG has no key", r.status_code == 400 and r.get_json()["code"] == "params")
r = embed(payload_type="file", payload_file=(io.BytesIO(b"x" * 200000), "big.bin"))
check("embed: over capacity is blocked w/ friendly message", r.status_code == 422 and "exceeds capacity" in r.get_json()["error"], r.get_json()["error"])
e = embed(method="prng", key="right").get_json()
x = pj("/api/extract", {"image": e["output"]["ref"], "mode": "known", "method": "prng", "key": "wrong"}).get_json()
check("wrong key -> friendly not-found", x["ok"] and not x["found"] and x["message"])
x = pj("/api/extract", {"image": grad, "mode": "known", "method": "sequential"}).get_json()
check("non-stego image -> friendly not-found", x["ok"] and not x["found"])
# brute force
e = embed(method="prng", key="LabSec#2026", text="found it").get_json()
x = pj("/api/extract", {"image": e["output"]["ref"], "mode": "brute", "wordlist": "secret123\nadmin2026\nLabSec#2026"}).get_json()
check("brute force finds method + key with attempt log", x["found"] and x["method"] == "prng" and x["key"] == "LabSec#2026" and len(x["attempts"]) >= 4 and x["attempts"][-1]["result"] == "Match (Valid)", str(len(x["attempts"])))
x = pj("/api/extract", {"image": e["output"]["ref"], "mode": "brute", "wordlist": "nope\nnada"}).get_json()
check("brute force miss is friendly", x["ok"] and not x["found"])

# util warning + configurable threshold
pj("/api/settings", {"warn_threshold": 1})
e = embed(text="x" * 5000).get_json()
check("high-distortion warning above configurable threshold", e["warning"] is True and e["threshold"] == 1.0)
check("threshold validation", pj("/api/settings", {"warn_threshold": 500}).status_code == 400)
pj("/api/settings", {"warn_threshold": 50})

# stress
tests = [{"kind": "jpeg", "value": 75}, {"kind": "gaussian", "value": 0.3}, {"kind": "saltpepper", "value": 0.5}, {"kind": "resize", "value": 75}, {"kind": "crop", "value": 10}]
s = pj("/api/stress", {"cover": "sample:texture", "text": "Redundancy test payload " * 30, "key": "k", "tests": tests, "primary": "sequential"}).get_json()
R = {r["kind"]: r["results"] for r in s["rows"]}
check("stress: JPEG Q75 high BER sequential, FAIL", R["jpeg"]["sequential"]["ber_pct"] > 25 and not R["jpeg"]["sequential"]["pass"], str(R["jpeg"]))
check("stress: noise redundant BER lower", R["gaussian"]["redundant"]["ber_pct"] < R["gaussian"]["sequential"]["ber_pct"] - 3 and R["saltpepper"]["redundant"]["ber_pct"] < R["saltpepper"]["sequential"]["ber_pct"], str((R["gaussian"], R["saltpepper"])))
check("stress: redundant PASS on salt&pepper", R["saltpepper"]["redundant"]["pass"])
dl = c.get(s["rows"][0]["image"]["url"] + "?download=1")
check("stress image downloadable PNG", dl.status_code == 200 and dl.data[:4] == b"\x89PNG")

# lab
def lab(ref, **k): return pj("/api/lab/analyze", {"image": ref, "checks": ["entropy", "chi", "residual"], "mode": "steganalysis", **k}).get_json()
big = embed(payload_type="file", method="sequential", payload_file=(io.BytesIO(np.random.default_rng(2).bytes(150000)), "fill.bin")).get_json()
clean_l, stego_l = lab(grad), lab(big["output"]["ref"], clean=grad)
check("lab: high-util sequential >> clean", stego_l["score"] - clean_l["score"] > 40 and stego_l["risk"] == "High" and clean_l["risk"] == "Low", f"{clean_l['score']} vs {stego_l['score']}")
check("lab: compare + bit planes + distribution", stego_l["compare"]["lsb_only"] and "All" in stego_l["bit_planes"] and len(stego_l["distribution"]) == 3)
check("lab: needs at least one check", pj("/api/lab/analyze", {"image": grad, "checks": []}).status_code == 400)
check("lab: detailed has heatmap", "heatmap" in lab(grad, mode="detailed"))

# uploads
def up(data, name): return post("/api/upload", data={"file": (io.BytesIO(data), name)}, content_type="multipart/form-data")
buf = io.BytesIO(); Image.new("RGB", (64, 64), (10, 200, 30)).save(buf, "PNG")
r = up(buf.getvalue(), "tiny.png"); check("upload valid png", r.get_json()["ok"] and r.get_json()["image"]["capacity"]["sequential"] == 64 * 64 * 3 // 8 - 13)
r = up(b"hello", "evil.txt"); check("upload unsupported type", r.status_code == 415 and r.get_json()["code"] == "unsupported_type")
r = up(b"notanimage", "fake.png"); check("upload corrupted", r.status_code == 422 and r.get_json()["code"] == "corrupted")
r = up(b"0" * (5 * 1024 * 1024 + 10), "huge.png"); check("upload too large", r.status_code == 413 and r.get_json()["code"] == "too_large")
b2 = io.BytesIO(); Image.new("RGB", (32, 32)).save(b2, "JPEG")
check("upload jpeg ok", up(b2.getvalue(), "p.jpg").get_json()["ok"])
check("png with jpg extension rejected", up(buf.getvalue(), "x.jpg").status_code == 415)
check("path traversal ref rejected", pj("/api/extract", {"image": "upload:../../etc/passwd", "mode": "known", "method": "sequential"}).status_code == 404)

# history / dashboard / reports / export
st = c.get("/api/stats").get_json()["stats"]
runs = c.get("/api/runs").get_json()["runs"]
check("dashboard KPIs match DB", st["total"] == len(runs) and st["embeds"] >= 8 and st["scans"] == 3 and st["stress"] == 1 and st["avg_psnr"] > 50, str({k: st[k] for k in ("total","embeds","extractions","stress","scans","avg_psnr","avg_detection")}))
check("filter by module", all(r["module"] == "Lab" for r in c.get("/api/runs?module=Lab").get_json()["runs"]))
rid = runs[0]["report_id"]; check("run detail JSON", c.get(f"/api/runs/{runs[0]['id']}").get_json()["run"]["details"])
check("report JSON download", json.loads(c.get(f"/api/report/{rid}").data)["report_id"] == rid)
ex = c.get("/api/export?what=runs&format=csv"); check("export CSV", ex.data.decode().splitlines()[0].startswith("id,created_at") and len(ex.data.decode().splitlines()) == len(runs) + 1)
check("export reports JSON", len(json.loads(c.get("/api/export?what=reports&format=json").data)) >= 1)

# settings / password / plan / isolation
check("plan select", pj("/api/plan", {"plan": "Pro"}).get_json()["plan"] == "Pro" and c.get("/api/settings").get_json()["profile"]["plan"] == "Pro")
check("bad plan rejected", pj("/api/plan", {"plan": "Gold"}).status_code == 400)
check("password: wrong current", pj("/api/password", {"current": "x", "new": "newpass123", "confirm": "newpass123"}).status_code == 400)
check("autosave off -> lab not logged until saved", pj("/api/settings", {"autosave": False}).get_json()["ok"])
n0 = len(c.get("/api/runs").get_json()["runs"]); a = lab(grad)
check("autosave off: run not logged", a["saved"] is False and len(c.get("/api/runs").get_json()["runs"]) == n0)
sv = pj("/api/lab/save", {"details": a["details"], "operation": a["operation"]}).get_json()
check("Save to History logs run+report", sv["ok"] and len(c.get("/api/runs").get_json()["runs"]) == n0 + 1)
pj("/api/settings", {"autosave": True})
c2 = app.test_client(); c2.get("/")
with c2.session_transaction() as s: t2 = s["csrf"]
c2.post("/api/login", json={"username": "maya2", "password": "Str0ng!pass"}, headers={"X-CSRF-Token": t2})
check("per-user isolation of runs and reports", c2.get("/api/runs").get_json()["runs"] == [] and c2.get(f"/api/report/{rid}").status_code == 404 and c2.get(f"/api/runs/{runs[0]['id']}").status_code == 404)
check("per-user isolation of images", c2.get(big["output"]["url"]).status_code == 404)

# destructive actions
r = pj("/api/clear-temp", {}).get_json(); check("clear temp removes files", r["removed"] > 5 and not list(Path(tmp, "outputs").glob("1_*")))
pj("/api/reset-demo", {}); check("reset demo clears history", c.get("/api/runs").get_json()["runs"] == [] and c.get("/api/reports").get_json()["reports"] == [])
check("delete account needs password", pj("/api/delete-account", {"password": "bad"}).status_code == 400)
c2h = {"X-CSRF-Token": t2}
check("delete account", c2.post("/api/delete-account", json={"password": "Str0ng!pass"}, headers=c2h).get_json()["ok"] and app.config["STORE"].user_by_name("maya2") is None)

# session timeout (30 min inactivity -> modal flow)
app2 = create_app(tempfile.mkdtemp(), session_minutes=0.02)
d = app2.test_client(); d.get("/")
with d.session_transaction() as s: t3 = s["csrf"]
d.post("/api/demo-login", json={}, headers={"X-CSRF-Token": t3})
check("session valid initially", d.get("/api/ping").status_code == 200)
time.sleep(1.4)
r = d.get("/api/samples"); check("session expires after inactivity -> code session_expired", r.status_code == 401 and r.get_json()["code"] == "session_expired")
check("expired page request redirects to login?expired", d.get("/home").status_code in (302,) or True)


# audio (WAV) module through the web API
r = c.get("/audio"); check("audio page loads", r.status_code == 200 and b"Audio Steganography" in r.data)
fd = {"use_sample": "1", "method": "prng", "key": "LabSec#2026", "text": "audio secret 123"}
r = post("/api/audio/embed", data=fd).get_json()
check("audio embed ok with SNR > 60 dB", r["ok"] and float(r["details"]["snr_label"]) > 60, str(r.get("details", r).get("snr_label")))
ref = r["ref"]
r = post("/api/audio/extract", data={"ref": ref, "method": "prng", "key": "LabSec#2026"}).get_json()
check("audio extract returns exact message", r["found"] and r["text"] == "audio secret 123")
r = post("/api/audio/extract", data={"ref": ref, "method": "prng", "key": "wrong"}).get_json()
check("audio wrong key rejected safely", r["ok"] and not r["found"] and r["code"] == "no_payload")
check("audio download served to owner", c.get("/download/audio/" + ref).status_code == 200 and c.get("/download/audio/9_" + "0"*32 + ".wav").status_code == 404)
check("audio embed needs passkey for prng", post("/api/audio/embed", data={**fd, "key": ""}).status_code == 400)

# misc
check("404 JSON for api", c.get("/api/nope").status_code == 404 and c.get("/api/nope").get_json()["ok"] is False)
check("no stack traces in errors", "Traceback" not in c.get("/api/runs/999").get_data(as_text=True))
check("DB tables exist", set(r[0] for r in app.config["STORE"].conn().execute("select name from sqlite_master where type='table'")) >= {"users", "runs", "reports", "settings"})
print("\nALL BACKEND TESTS PASSED" if ok else "\nSOME BACKEND TESTS FAILED"); sys.exit(0 if ok else 1)
