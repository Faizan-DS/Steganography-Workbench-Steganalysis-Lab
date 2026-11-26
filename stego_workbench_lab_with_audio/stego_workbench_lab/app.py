"""Steganography Workbench and Steganalysis Lab: Flask application (localhost only)."""
from __future__ import annotations

import csv
import io
import json
import os
import re
import secrets
import time
import uuid
from functools import wraps
from pathlib import Path

import numpy as np
from flask import (Flask, Response, abort, jsonify, redirect, render_template, request, send_file,
                   session, url_for)
from PIL import Image
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.exceptions import HTTPException
from werkzeug.utils import secure_filename

from core import audio as aud, distortions, metrics, steganalysis, steganography as sg
from core.storage import SAMPLES, Storage, clear_dir, ensure_samples

ALLOWED_EXT = {"png", "jpg", "jpeg"}
MAX_UPLOAD = 5 * 1024 * 1024
MAX_PIXELS = 4_000_000
FILE_RE = re.compile(r"^(\d+)_([0-9a-f]{32})\.(png|jpg|jpeg|bin)$")
WAV_RE = re.compile(r"^(\d+)_([0-9a-f]{32})\.wav$")
MAX_WAV = 10 * 1024 * 1024
PLANS = {
    "Free": {"price": "$0", "features": ["3 sample images", "Embed, Extract, Stress-Test", "Basic Lab scan"]},
    "Pro": {"price": "$9", "features": ["Unlimited uploads", "Detailed analysis reports", "JSON and CSV export"]},
    "Lab": {"price": "$29", "features": ["Classroom workspaces", "Batch analysis", "Priority support"]},
}


def create_app(base_dir: str | os.PathLike | None = None, session_minutes: float = 30) -> Flask:
    """Application factory. base_dir holds storage/, uploads/ and outputs/."""
    here = Path(__file__).resolve().parent
    base = Path(base_dir) if base_dir else here
    app = Flask(__name__, static_folder=str(here / "static"), template_folder=str(here / "templates"))
    dirs = {"storage": base / "storage", "uploads": base / "uploads", "outputs": base / "outputs",
            "samples": here / "static" / "samples"}
    app.config.update(BASE=base, DIRS=dirs, SESSION_SECONDS=session_minutes * 60,
                      MAX_CONTENT_LENGTH=16 * 1024 * 1024, SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE="Lax", JSON_SORT_KEYS=False)
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    key_file = dirs["storage"] / "secret.key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32))
    app.secret_key = key_file.read_text().strip()
    store = Storage(dirs["storage"] / "history.db")
    app.config["STORE"] = store
    store.init()
    ensure_samples(dirs["samples"])

    # ------------------------------------------------------------------ helpers
    def jok(**kw):
        return jsonify({"ok": True, **kw})

    def jerr(message: str, status: int = 400, **kw):
        return jsonify({"ok": False, "error": message, **kw}), status

    def is_api() -> bool:
        return request.path.startswith("/api/")

    def current_user():
        uid = session.get("uid")
        return store.user_by_id(uid) if uid else None

    def login_required(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if not session.get("uid"):
                if is_api():
                    return jerr("Please log in to continue.", 401, code="login_required")
                return redirect(url_for("login_page", next=request.path))
            return fn(*a, **kw)
        return wrapper

    @app.before_request
    def guard():
        if request.endpoint == "static":
            return None
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        if session.get("uid"):
            last = session.get("last", time.time())
            if time.time() - last > app.config["SESSION_SECONDS"]:
                csrf = session["csrf"]
                session.clear()
                session["csrf"] = csrf
                session["expired"] = True
                if is_api():
                    return jerr("Your session expired after 30 minutes of inactivity.", 401, code="session_expired")
                return redirect(url_for("login_page", expired=1))
            if request.path != "/api/status":
                session["last"] = time.time()
        if request.method in ("POST", "PUT", "DELETE"):
            tok = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
            if not tok or not secrets.compare_digest(tok, session["csrf"]):
                if is_api():
                    return jerr("Security token missing or invalid. Reload the page and try again.", 400, code="csrf")
                abort(400)
        return None

    @app.context_processor
    def inject():
        u = current_user()
        settings = store.get_settings(u["id"]) if u else {"theme": "light"}
        return {"user": u, "settings": settings, "csrf_token": session.get("csrf", ""),
                "initials": "".join(w[0] for w in (u["display_name"].split()[:2] if u else [])).upper(),
                "ENDPOINT": request.endpoint or ""}

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Cache-Control"] = "no-store" if request.path.startswith(("/api/", "/img/")) else resp.headers.get("Cache-Control", "no-cache")
        return resp

    # image reference handling -------------------------------------------------
    def ref_path(ref: str, uid: int) -> tuple[Path, str]:
        """Resolve 'sample:key' / 'upload:file' / 'output:file' to a safe path and display label."""
        kind, _, name = (ref or "").partition(":")
        if kind == "sample" and name in SAMPLES:
            return dirs["samples"] / SAMPLES[name]["file"], SAMPLES[name]["file"]
        m = FILE_RE.match(name)
        if kind in ("upload", "output") and m and int(m.group(1)) == uid:
            p = dirs["uploads" if kind == "upload" else "outputs"] / name
            if p.exists():
                meta = p.with_suffix(p.suffix + ".json")
                label = json.loads(meta.read_text())["name"] if meta.exists() else name
                return p, label
        raise FileNotFoundError("Image not found. It may have been cleared. Select it again.")

    def load_ref(ref: str, uid: int) -> tuple[Image.Image, str]:
        p, label = ref_path(ref, uid)
        with Image.open(p) as im:
            return im.convert("RGB"), label

    def ref_url(ref: str) -> str:
        kind, _, name = ref.partition(":")
        return url_for("serve_image", kind=kind, name=name if kind != "sample" else SAMPLES[name]["file"])

    def caps(w: int, h: int) -> dict:
        return {m: metrics.capacity_bytes(w, h, m) for m in sg.METHODS}

    def image_info(ref: str, uid: int) -> dict:
        p, label = ref_path(ref, uid)
        with Image.open(p) as im:
            w, h = im.size
        return {"ref": ref, "label": label, "url": ref_url(ref), "width": w, "height": h,
                "bytes": p.stat().st_size, "capacity": caps(w, h)}

    def save_output(img: Image.Image, uid: int, label: str) -> str:
        name = f"{uid}_{uuid.uuid4().hex}.png"
        img.save(dirs["outputs"] / name, "PNG")
        (dirs["outputs"] / (name + ".json")).write_text(json.dumps({"name": label}))
        return f"output:{name}"

    def log(uid: int, module: str, op: str, filename: str, label: str, value, details: dict, kind: str, title: str,
            make_report: bool = True) -> dict:
        run_id, rid = store.log_run(uid, module, op, filename, label, value, details, kind, title, make_report)
        return {"run_id": run_id, "report_id": rid}

    @app.errorhandler(FileNotFoundError)
    def _missing(e):
        return jerr(str(e), 404)

    @app.errorhandler(404)
    def _404(e):
        if is_api():
            return jerr("That endpoint does not exist.", 404)
        return render_template("error.html", code=404, title="Page not found",
                               message="The page you asked for does not exist or was moved."), 404

    @app.errorhandler(413)
    def _413(e):
        return jerr("File too large. Maximum upload size is 5 MB.", 413, code="too_large")

    @app.errorhandler(400)
    def _400(e):
        if is_api():
            return jerr("Bad request.", 400)
        return render_template("error.html", code=400, title="Request rejected",
                               message="The security token was missing or invalid. Go back and reload the page."), 400

    @app.errorhandler(Exception)
    def _500(e):
        if isinstance(e, HTTPException):
            if is_api():
                return jerr(e.description or "Request failed.", e.code or 400)
            return render_template("error.html", code=e.code, title=e.name, message=e.description or ""), e.code or 400
        app.logger.exception("Unhandled error")
        if is_api():
            return jerr("Something went wrong on the server. Please try again.", 500, code="server_error")
        return render_template("error.html", code=500, title="Something went wrong",
                               message="The server hit an unexpected problem. Your data is safe. Try again."), 500

    # ------------------------------------------------------------------ pages
    @app.get("/")
    @app.get("/splash")
    def splash():
        return render_template("splash.html")

    @app.get("/login")
    def login_page():
        expired = bool(request.args.get("expired")) or session.pop("expired", False)
        if session.get("uid") and not expired:
            return redirect(url_for("home"))
        return render_template("login.html", expired=expired, next=request.args.get("next", ""))

    @app.get("/register")
    def register_page():
        return render_template("register.html")

    @app.get("/logout")
    def logout():
        csrf = session.get("csrf")
        session.clear()
        session["csrf"] = csrf or secrets.token_hex(16)
        return redirect(url_for("logged_out"))

    @app.get("/logged-out")
    def logged_out():
        return render_template("loggedout.html")

    @app.get("/home")
    @login_required
    def home():
        st = store.stats(session["uid"])
        rng = np.random.default_rng(7)
        cells = []
        for y in range(16):
            for x in range(28):
                if x < 14:
                    on = bool(np.sin(x * 0.55 + 0.6) + np.cos(y * 0.5) > 0.2)
                    on = (not on) if rng.random() < 0.07 else on
                else:
                    on = bool(rng.random() < 0.5)
                cells.append(on)
        return render_template("home.html", stats=st, samples=len(SAMPLES), cells=cells)

    @app.get("/workbench")
    @login_required
    def workbench():
        return render_template("workbench.html", methods=sg.METHOD_LABELS, dist=distortions.DISTORTIONS)

    # ------------------------------------------------------------------ audio (WAV)
    @app.get("/audio")
    @login_required
    def audio_page():
        return render_template("audio.html")

    @app.get("/download/audio/<name>")
    @login_required
    def download_audio(name):
        m = WAV_RE.match(name)
        if not m or int(m.group(1)) != session["uid"]:
            abort(404)
        p = dirs["outputs"] / name
        if not p.exists():
            abort(404)
        return send_file(p, mimetype="audio/wav", as_attachment=bool(request.args.get("download")),
                         download_name="stego_audio.wav")

    def save_wav(data: bytes, uid: int) -> str:
        name = f"{uid}_{uuid.uuid4().hex}.wav"
        (dirs["outputs"] / name).write_bytes(data)
        return name

    def wav_from_request(uid: int) -> tuple[bytes, str]:
        """Uploaded WAV, or a generated synthetic test tone when 'use_sample' is set."""
        if request.form.get("use_sample") == "1":
            return aud.make_test_wav(3.0), "sample_tone.wav"
        f = request.files.get("wav")
        if not f or not f.filename:
            raise sg.StegoError("Choose a WAV file or use the sample tone.")
        data = f.read(MAX_WAV + 1)
        if len(data) > MAX_WAV:
            raise sg.StegoError("WAV file is too large (over 10 MB).")
        return data, secure_filename(f.filename) or "audio.wav"

    @app.post("/api/audio/embed")
    @login_required
    def api_audio_embed():
        uid = session["uid"]
        method, key = request.form.get("method", ""), request.form.get("key", "")
        text = request.form.get("text", "")
        if method not in aud.AUDIO_METHODS:
            return jerr("Choose a hiding scheme.", 400, code="params")
        if method == "prng" and not key:
            return jerr("A passkey is required for Key-Randomized PRNG LSB.", 400, code="params")
        if not text:
            return jerr("Enter a secret message to hide.", 400, code="params")
        try:
            cover, label = wav_from_request(uid)
            samples, params = aud.read_wav(cover)
            packet = sg.build_packet(sg.TYPE_TEXT, text.encode("utf-8"))
            cap = aud.capacity_bytes(samples.size)
            body = len(packet) - metrics.HEADER_BYTES
            if body > cap:
                return jerr(f"Payload exceeds capacity ({body:,} B > {cap:,} B).", 422, code="capacity")
            stego = aud.embed(cover, packet, method, key)
        except sg.StegoError as e:
            return jerr(str(e), 400, code="params")
        snr = aud.snr_db(cover, stego)
        mse_v = aud.mse(cover, stego)
        name = save_wav(stego, uid)
        details = {"cover": label, "method": method, "passkey_set": bool(key), "payload_bytes": body,
                   "capacity_bytes": cap, "mse": mse_v, "snr_db": snr, "cover_sha256": metrics.sha256(cover),
                   "stego_sha256": metrics.sha256(stego), "payload_sha256": metrics.sha256(text.encode("utf-8"))}
        log(uid, "Audio", "Embed", label, "SNR dB", snr, details, "embed", f"Audio Embed · {label}", make_report=False)
        return jok(url=url_for("download_audio", name=name), download=url_for("download_audio", name=name, download=1),
                   ref=name, details={**details, "seconds": round(params["frames"] / params["rate"], 2),
                                      "samples": int(samples.size), "utilization_pct": round(body / cap * 100, 3) if cap else 0,
                                      "snr_label": "inf (identical)" if snr is None else f"{snr:.2f}"})

    @app.post("/api/audio/extract")
    @login_required
    def api_audio_extract():
        uid = session["uid"]
        method, key = request.form.get("method", ""), request.form.get("key", "")
        if method not in aud.AUDIO_METHODS:
            return jerr("Choose a hiding scheme.", 400, code="params")
        ref = request.form.get("ref", "")
        try:
            if ref:
                m = WAV_RE.match(ref)
                if not m or int(m.group(1)) != uid or not (dirs["outputs"] / ref).exists():
                    return jerr("Audio not found. Embed again or upload the file.", 404, code="missing")
                data, label = (dirs["outputs"] / ref).read_bytes(), "stego_audio.wav"
            else:
                data, label = wav_from_request(uid)
        except sg.StegoError as e:
            return jerr(str(e), 400, code="params")
        res = aud.extract(data, method, key)
        log(uid, "Audio", "Extract", label, "Success", 1.0 if res.ok else 0.0,
            {"method": method, "ok": res.ok, "error": res.error, "stego_sha256": metrics.sha256(data)},
            "extract", f"Audio Extract · {label}", make_report=False)
        if not res.ok:
            return jsonify({"ok": True, "found": False, "code": res.error, "message": res.message})
        return jok(found=True, text=res.data.decode("utf-8", "replace"), sha256=metrics.sha256(res.data),
                   stego_sha256=metrics.sha256(data))

    @app.get("/lab")
    @login_required
    def lab():
        return render_template("lab.html", weights=steganalysis.WEIGHTS, thresholds=steganalysis.RISK_THRESHOLDS)

    @app.get("/guides")
    @login_required
    def guides():
        return render_template("guides.html", plans=PLANS, plan=current_user()["plan"],
                               weights=steganalysis.WEIGHTS, thresholds=steganalysis.RISK_THRESHOLDS)

    @app.get("/dashboard")
    @login_required
    def dashboard():
        return render_template("dashboard.html", methods=sg.METHOD_LABELS)

    @app.get("/report/<rid>")
    @login_required
    def report_page(rid):
        rep = store.get_report(session["uid"], rid)
        if not rep:
            return render_template("error.html", code=404, title="Report not found",
                                   message="That report does not exist or belongs to another account."), 404
        return render_template("report.html", rep=rep, p=rep["payload"], d=rep["payload"]["details"],
                               labels=sg.METHOD_LABELS)

    # ------------------------------------------------------------------ images
    @app.get("/img/<kind>/<name>")
    @login_required
    def serve_image(kind, name):
        uid = session["uid"]
        if kind == "sample":
            key = next((k for k, v in SAMPLES.items() if v["file"] == name), None)
            if not key:
                abort(404)
            path, label = ref_path(f"sample:{key}", uid)
        else:
            path, label = ref_path(f"{kind}:{name}", uid)
        return send_file(path, as_attachment=bool(request.args.get("download")),
                         download_name=request.args.get("as") or label if request.args.get("download") else None,
                         mimetype="image/jpeg" if path.suffix in (".jpg", ".jpeg") else "image/png")

    @app.get("/download/extracted/<name>")
    @login_required
    def download_extracted(name):
        m = FILE_RE.match(name)
        if not m or int(m.group(1)) != session["uid"] or m.group(3) != "bin":
            abort(404)
        p = dirs["outputs"] / name
        if not p.exists():
            abort(404)
        meta = json.loads((p.with_suffix(".bin.json")).read_text()) if p.with_suffix(".bin.json").exists() else {"name": "extracted.bin"}
        return send_file(p, as_attachment=True, download_name=meta["name"])

    @app.get("/api/bitplane")
    @login_required
    def bitplane():
        img, _ = load_ref(request.args.get("ref", ""), session["uid"])
        arr = np.asarray(img, dtype=np.uint8)
        ch = request.args.get("ch", "All")
        planes = steganalysis.bit_planes(arr)
        if ch not in planes:
            return jerr("Unknown channel")
        import base64
        return Response(base64.b64decode(planes[ch].split(",", 1)[1]), mimetype="image/png")

    # ------------------------------------------------------------------ system + auth API
    @app.get("/api/status")
    def api_status():
        checks = []
        try:
            for name in ("uploads", "outputs", "storage"):
                probe = dirs[name] / f".probe_{uuid.uuid4().hex}"
                probe.write_text("ok")
                probe.unlink()
            checks.append({"key": "folders", "ok": True, "title": "Local folders verified", "detail": "./uploads · ./outputs · ./storage"})
        except OSError as e:
            checks.append({"key": "folders", "ok": False, "title": "Local folders not writable", "detail": str(e)})
        try:
            t0 = time.perf_counter()
            with store.conn() as c:
                c.execute("SELECT COUNT(*) FROM users").fetchone()
                c.execute("CREATE TABLE IF NOT EXISTS _probe(x)")
                c.execute("INSERT INTO _probe VALUES (1)")
                c.execute("DELETE FROM _probe")
            ms = (time.perf_counter() - t0) * 1000
            checks.append({"key": "db", "ok": True, "title": "Database connected", "detail": f"sqlite3 · {ms:.0f}ms"})
        except Exception as e:  # noqa: BLE001
            checks.append({"key": "db", "ok": False, "title": "Database connection failed",
                           "detail": "Verify local SQLite write permissions in ./storage and retry."})
        try:
            ready = ensure_samples(dirs["samples"])
            checks.append({"key": "samples", "ok": ready, "title": "Sample images generated" if ready else "Sample images missing",
                           "detail": f"{len(SAMPLES)} presets ready" if ready else "Could not create presets"})
        except Exception:  # noqa: BLE001
            checks.append({"key": "samples", "ok": False, "title": "Sample images missing", "detail": "Could not create presets"})
        logged = bool(session.get("uid"))
        checks.append({"key": "session", "ok": True, "title": "Session checked",
                       "detail": "Active session found" if logged else "No active token"})
        return jok(checks=checks, all_ok=all(c["ok"] for c in checks), session=logged,
                   next=url_for("home") if logged else url_for("login_page"))

    @app.get("/api/ping")
    @login_required
    def ping():
        return jok(remaining=app.config["SESSION_SECONDS"])

    @app.post("/api/login")
    def api_login():
        d = request.get_json(silent=True) or {}
        u = store.user_by_name((d.get("username") or "").strip())
        if not u or not check_password_hash(u["password_hash"], d.get("password") or ""):
            return jerr("Invalid username or password", 401)
        csrf = session.get("csrf")
        session.clear()
        session.update(uid=u["id"], last=time.time(), csrf=csrf or secrets.token_hex(16))
        nxt = d.get("next") or ""
        return jok(next=nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("home"))

    @app.post("/api/demo-login")
    def api_demo():
        u = store.user_by_name("demo")
        if not u:
            store.seed_demo()
            u = store.user_by_name("demo")
        csrf = session.get("csrf")
        session.clear()
        session.update(uid=u["id"], last=time.time(), csrf=csrf or secrets.token_hex(16))
        return jok(next=url_for("home"))

    @app.post("/api/register")
    def api_register():
        d = request.get_json(silent=True) or {}
        username, pw, confirm = (d.get("username") or "").strip(), d.get("password") or "", d.get("confirm") or ""
        errors = {}
        if not re.fullmatch(r"[A-Za-z0-9_.-]{3,24}", username):
            errors["username"] = "Use 3 to 24 letters, numbers, dots, dashes or underscores"
        elif store.user_by_name(username):
            errors["username"] = "Username is already taken"
        if len(pw) < 8:
            errors["password"] = "Password must be at least 8 characters"
        if pw != confirm:
            errors["confirm"] = "Passwords do not match"
        if errors:
            return jsonify({"ok": False, "error": "Please fix the highlighted fields", "errors": errors}), 400
        store.create_user(username, pw, (d.get("display_name") or "").strip()[:60])
        return jok(message="Account Created")

    # ------------------------------------------------------------------ samples, upload, capacity
    @app.get("/api/samples")
    @login_required
    def api_samples():
        out = []
        for key, meta in SAMPLES.items():
            info = image_info(f"sample:{key}", session["uid"])
            info.update(key=key, label=meta["label"], file=meta["file"])
            out.append(info)
        uploads = []
        for p in sorted(dirs["uploads"].glob(f"{session['uid']}_*"), key=lambda x: x.stat().st_mtime, reverse=True):
            if p.suffix != ".json":
                try:
                    uploads.append(image_info(f"upload:{p.name}", session["uid"]))
                except Exception:  # noqa: BLE001
                    continue
        return jok(samples=out, uploads=uploads[:12])

    @app.post("/api/upload")
    @login_required
    def api_upload():
        f = request.files.get("file")
        if not f or not f.filename:
            return jerr("Choose an image to upload.", 400, code="no_file")
        name = secure_filename(f.filename) or "upload"
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in ALLOWED_EXT:
            return jerr("Unsupported file type. Upload a PNG or JPEG image.", 415, code="unsupported_type")
        data = f.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            return jerr("File is too large. The maximum size is 5 MB.", 413, code="too_large")
        try:
            with Image.open(io.BytesIO(data)) as probe:
                fmt = probe.format
                probe.verify()
            with Image.open(io.BytesIO(data)) as im:
                im.load()
                w, h = im.size
        except Exception:  # noqa: BLE001
            return jerr("This file is corrupted or is not a valid image.", 422, code="corrupted")
        if fmt not in ("PNG", "JPEG") or (fmt == "PNG") != (ext == "png"):
            return jerr("Unsupported file type. Upload a PNG or JPEG image.", 415, code="unsupported_type")
        if w * h > MAX_PIXELS:
            return jerr("Image is too large to process (over 4 megapixels).", 413, code="too_large")
        fname = f"{session['uid']}_{uuid.uuid4().hex}.{'png' if fmt == 'PNG' else 'jpg'}"
        (dirs["uploads"] / fname).write_bytes(data)
        (dirs["uploads"] / (fname + ".json")).write_text(json.dumps({"name": name}))
        return jok(image=image_info(f"upload:{fname}", session["uid"]))

    @app.get("/api/image-info")
    @login_required
    def api_image_info():
        return jok(image=image_info(request.args.get("ref", ""), session["uid"]))

    # ------------------------------------------------------------------ workbench: embed
    def read_payload() -> tuple[bytes, int, str, bytes]:
        """Return (packet, kind, filename, label) from the multipart/JSON request."""
        ptype = request.form.get("payload_type", "text")
        if ptype == "file":
            f = request.files.get("payload_file")
            if not f or not f.filename:
                raise sg.StegoError("Choose a payload file to hide.")
            data = f.read(5 * 1024 * 1024 + 1)
            if len(data) > 5 * 1024 * 1024:
                raise sg.StegoError("Payload file is too large (over 5 MB).")
            name = secure_filename(f.filename) or "payload.bin"
            return sg.build_packet(sg.TYPE_FILE, data, name), sg.TYPE_FILE, name, data
        text = request.form.get("text", "")
        if not text:
            raise sg.StegoError("Enter a secret message to hide.")
        return sg.build_packet(sg.TYPE_TEXT, text.encode("utf-8")), sg.TYPE_TEXT, "", text.encode("utf-8")

    @app.post("/api/embed")
    @login_required
    def api_embed():
        uid = session["uid"]
        method, key = request.form.get("method", ""), request.form.get("key", "")
        if method not in sg.METHODS:
            return jerr("Choose a hiding scheme.", 400, code="params")
        if method == "prng" and not key:
            return jerr("Parameters incomplete: Step 3 requires a passkey when Key-Randomized PRNG LSB is selected.",
                        400, code="params")
        cover, label = load_ref(request.form.get("cover", ""), uid)
        try:
            packet, kind, fname, raw = read_payload()
        except sg.StegoError as e:
            return jerr(str(e), 400, code="params")
        w, h = cover.size
        cap = metrics.capacity_bytes(w, h, method)
        body = len(packet) - metrics.HEADER_BYTES
        if body > cap:
            return jerr(f"Payload exceeds capacity ({body:,} B > {cap:,} B). Embed disabled.", 422, code="capacity",
                        payload_bytes=body, capacity=cap)
        t0 = time.perf_counter()
        stego = sg.embed(cover, packet, method, key)
        ms = (time.perf_counter() - t0) * 1000
        m = metrics.mse(cover, stego)
        p = metrics.psnr(m)
        util = body / cap * 100 if cap else 0.0
        try:
            threshold = float(store.get_settings(uid)["warn_threshold"])
        except ValueError:
            threshold = 50.0
        out_ref = save_output(stego, uid, f"stego_{Path(label).stem}.png")
        digest = metrics.sha256(raw)
        details = {"cover": label, "cover_ref": request.form.get("cover"), "method": method,
                   "method_label": sg.METHOD_LABELS[method], "passkey_set": bool(key),
                   "payload_type": "file" if kind else "text", "payload_name": fname, "payload_bytes": body,
                   "payload_sha256": digest, "capacity_bytes": cap, "utilization_pct": round(util, 3),
                   "mse": m, "psnr_db": p, "exec_ms": round(ms, 1), "output_ref": out_ref,
                   "image_size": [w, h]}
        ids = log(uid, "Workbench", "Embed", label, "PSNR dB", p, details, "embed", f"Embed Log · {label}")
        return jok(**ids, output={**image_info(out_ref, uid)}, original_url=ref_url(request.form["cover"]),
                   metrics={"mse": m, "psnr_db": p, "psnr_label": metrics.psnr_label(p),
                            "utilization_pct": round(util, 2), "exec_ms": round(ms, 1), "payload_bytes": body,
                            "capacity": cap},
                   warning=util >= threshold, threshold=threshold, receipt={**details, "report_id": ids["report_id"],
                                                                            "format": "stego-lab-receipt/1"})

    # ------------------------------------------------------------------ workbench: extract
    @app.post("/api/extract")
    @login_required
    def api_extract():
        uid = session["uid"]
        d = request.get_json(silent=True) or {}
        img, label = load_ref(d.get("image", ""), uid)
        mode = d.get("mode", "known")
        attempts, found, t_all = [], None, time.perf_counter()
        if mode == "known":
            method, key = d.get("method", ""), d.get("key", "")
            if method not in sg.METHODS:
                return jerr("Choose a method.", 400, code="params")
            plan = [(method, key)]
        else:
            words = [w.strip() for w in (d.get("wordlist") or "").splitlines() if w.strip()][:500]
            plan = []
            for m in sg.METHODS:
                plan += [(m, w) for w in words] if m == "prng" else [(m, "")]
        for method, key in plan:
            t0 = time.perf_counter()
            r = sg.extract(img, method, key)
            attempts.append({"method": sg.METHOD_LABELS[method], "key": key or "—",
                             "result": "Match (Valid)" if r.ok else {"no_payload": "No payload", "crc_mismatch": "CRC Mismatch",
                                                                      "bad_length": "Bad header", "key_required": "Key required"}.get(r.error, "Failed"),
                             "ms": round((time.perf_counter() - t0) * 1000, 1)})
            if r.ok:
                found = (method, key, r)
                break
            if time.perf_counter() - t_all > 25:
                break
        total_ms = round((time.perf_counter() - t_all) * 1000, 1)
        details = {"image": label, "mode": mode, "attempts": attempts, "found": bool(found), "total_ms": total_ms}
        resp = {"attempts": attempts, "found": bool(found), "total_ms": total_ms}
        if found:
            method, key, r = found
            details.update(method=method, method_label=sg.METHOD_LABELS[method], key_set=bool(key), payload_type=r.kind,
                           payload_bytes=len(r.data), payload_sha256=metrics.sha256(r.data), crc_valid=True)
            resp.update(method=method, method_label=sg.METHOD_LABELS[method], key=key, kind=r.kind,
                        sha256=details["payload_sha256"], bytes=len(r.data), crc_valid=True)
            if r.kind == "text":
                resp["text"] = r.data.decode("utf-8", "replace")
            else:
                name = secure_filename(r.filename) or "extracted.bin"
                fn = f"{uid}_{uuid.uuid4().hex}.bin"
                (dirs["outputs"] / fn).write_bytes(r.data)
                (dirs["outputs"] / (fn + ".json")).write_text(json.dumps({"name": name}))
                resp.update(filename=name, download=url_for("download_extracted", name=fn))
                details["payload_name"] = name
        else:
            last = r.message if plan else "Nothing to try."
            resp["message"] = ("No hidden payload was found. Check the method, the passkey, or try Unknown (Brute-Force) mode."
                               if mode == "known" else "No method and passkey from the wordlist revealed a payload. Add more candidate keys and try again.")
            details["message"] = resp["message"]
        ids = log(uid, "Workbench", "Extract", label, "Attempts", float(len(attempts)), details, "embed", f"Extraction Log · {label}")
        return jok(**ids, **resp)

    # ------------------------------------------------------------------ workbench: stress
    @app.post("/api/stress")
    @login_required
    def api_stress():
        uid = session["uid"]
        d = request.get_json(silent=True) or {}
        cover, label = load_ref(d.get("cover", ""), uid)
        text, key = d.get("text") or "", d.get("key") or "stress-key"
        tests = [t for t in (d.get("tests") or []) if t.get("kind") in distortions.DISTORTIONS][:5]
        primary = d.get("primary", "sequential")
        if not text:
            return jerr("Enter a payload to stress-test.", 400, code="params")
        if not tests:
            return jerr("Select at least one distortion.", 400, code="params")
        if primary not in sg.METHODS:
            primary = "sequential"
        packet = sg.build_packet(sg.TYPE_TEXT, text.encode("utf-8"))
        sent = np.unpackbits(np.frombuffer(packet, dtype=np.uint8))
        w, h = cover.size
        stegos = {}
        for m in sg.METHODS:
            if len(packet) - metrics.HEADER_BYTES > metrics.capacity_bytes(w, h, m):
                return jerr(f"Payload exceeds capacity for {sg.METHOD_LABELS[m]}.", 422, code="capacity")
            stegos[m] = sg.embed(cover, packet, m, key)
        rows = []
        for t in tests:
            kind = t["kind"]
            spec = distortions.DISTORTIONS[kind]
            try:
                val = float(t.get("value", spec["default"]))
            except (TypeError, ValueError):
                val = float(spec["default"])
            val = min(max(val, spec["min"]), spec["max"])
            row = {"kind": kind, "label": spec["label"], "param": distortions.describe(kind, val), "value": val, "results": {}}
            for m in sg.METHODS:
                dist = distortions.apply(stegos[m], kind, val)
                bits = sg.extract_bits(dist, m, key, len(sent))
                ber = metrics.ber(sent, bits)
                ok = sg.extract(dist, m, key).ok
                row["results"][m] = {"ber_pct": round(ber * 100, 2), "pass": ok}
                if m == primary:
                    row["image"] = {**image_info(save_output(dist, uid, f"stress_{kind}_{Path(label).stem}.png"), uid)}
            rows.append(row)
        avg = float(np.mean([r["results"][primary]["ber_pct"] for r in rows]))
        details = {"cover": label, "primary": primary, "payload_bytes": len(packet) - metrics.HEADER_BYTES, "rows": rows}
        ids = log(uid, "Workbench", "Stress-Test", label, "Avg BER %", round(avg, 2), details, "stress", f"Stress-Test · {label}")
        return jok(**ids, rows=rows, primary=primary, avg_ber_pct=round(avg, 2))

    # ------------------------------------------------------------------ lab
    LAB_OPS = {"scan": "Scan for Stego", "steganalysis": "Steganalysis", "detailed": "Detailed Analysis"}

    def lab_details(res: dict, label: str, ref: str, clean_label: str, cmp_: dict | None) -> dict:
        slim = {k: v for k, v in res.items() if k != "bit_planes"}
        return {"image": label, "image_ref": ref, "clean_reference": clean_label, "compare": cmp_, **slim}

    @app.post("/api/lab/analyze")
    @login_required
    def api_lab():
        uid = session["uid"]
        d = request.get_json(silent=True) or {}
        img, label = load_ref(d.get("image", ""), uid)
        mode = d.get("mode", "steganalysis") if d.get("mode") in LAB_OPS else "steganalysis"
        checks = tuple(c for c in (d.get("checks") or []) if c in steganalysis.WEIGHTS)
        if not checks:
            return jerr("Select at least one detection check.", 400, code="params")
        t0 = time.perf_counter()
        res = steganalysis.analyze(img, checks, mode)
        res["exec_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        cmp_, clean_label, clean_score = None, "", None
        if d.get("clean"):
            clean, clean_label = load_ref(d["clean"], uid)
            cmp_ = steganalysis.compare(clean, img)
            clean_score = steganalysis.analyze(clean, checks, "scan")["score"]
            cmp_["clean_score"] = clean_score
            cmp_["clean_label"] = clean_label
        res["compare"] = cmp_
        autosave = store.get_settings(uid)["autosave"] == "1"
        res["saved"] = autosave
        details = lab_details(res, label, d["image"], clean_label, cmp_)
        res["details"] = details
        res["operation"] = LAB_OPS[mode]
        if autosave:
            res.update(log(uid, "Lab", LAB_OPS[mode], label, "Score %", res["score"], details, "anomaly", f"Anomaly Report · {label}"))
        return jok(**res)

    @app.post("/api/lab/save")
    @login_required
    def api_lab_save():
        uid = session["uid"]
        d = request.get_json(silent=True) or {}
        det = d.get("details")
        if not isinstance(det, dict) or "score" not in det:
            return jerr("Nothing to save. Run an analysis first.", 400)
        ids = log(uid, "Lab", d.get("operation", "Steganalysis"), det.get("image", ""), "Score %", float(det["score"]), det,
                  "anomaly", f"Anomaly Report · {det.get('image', '')}")
        return jok(**ids)

    # ------------------------------------------------------------------ history, reports, export
    @app.get("/api/stats")
    @login_required
    def api_stats():
        return jok(stats=store.stats(session["uid"]))

    @app.get("/api/runs")
    @login_required
    def api_runs():
        mod = request.args.get("module", "")
        runs = store.list_runs(session["uid"], mod if mod in ("Workbench", "Lab") else "", request.args.get("q", "")[:60])
        return jok(runs=[{k: v for k, v in r.items() if k != "details"} for r in runs])

    @app.get("/api/runs/<int:rid>")
    @login_required
    def api_run(rid):
        r = store.get_run(session["uid"], rid)
        return jok(run=r) if r else jerr("Run not found.", 404)

    @app.get("/api/reports")
    @login_required
    def api_reports():
        return jok(reports=store.list_reports(session["uid"]))

    @app.get("/api/report/<rid>")
    @login_required
    def api_report(rid):
        r = store.get_report(session["uid"], rid)
        if not r:
            return jerr("Report not found.", 404)
        return Response(json.dumps(r["payload"], indent=2), mimetype="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{rid}.json"'})

    @app.get("/api/export")
    @login_required
    def api_export():
        uid, what, fmt = session["uid"], request.args.get("what", "runs"), request.args.get("format", "json")
        if what == "reports":
            data = [store.get_report(uid, r["id"])["payload"] for r in store.list_reports(uid)]
        else:
            data = store.list_runs(uid)
        if fmt == "csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            if what == "reports":
                w.writerow(["report_id", "kind", "title", "module", "operation", "filename", "created_at"])
                for p in data:
                    w.writerow([p["report_id"], p["kind"], p["title"], p["module"], p["operation"], p["filename"], p["created_at"]])
            else:
                w.writerow(["id", "created_at", "module", "operation", "filename", "metric_label", "metric_value", "report_id"])
                for r in data:
                    w.writerow([r["id"], r["created_at"], r["module"], r["operation"], r["filename"], r["metric_label"],
                                r["metric_value"], r["report_id"] or ""])
            return Response(buf.getvalue(), mimetype="text/csv",
                            headers={"Content-Disposition": f'attachment; filename="stego_{what}.csv"'})
        return Response(json.dumps(data, indent=2), mimetype="application/json",
                        headers={"Content-Disposition": f'attachment; filename="stego_{what}.json"'})

    # ------------------------------------------------------------------ profile and settings
    @app.get("/api/settings")
    @login_required
    def api_get_settings():
        u = current_user()
        return jok(settings=store.get_settings(u["id"]),
                   profile={"username": u["username"], "display_name": u["display_name"], "email": u["email"], "plan": u["plan"]})

    @app.post("/api/settings")
    @login_required
    def api_set_settings():
        uid, d = session["uid"], request.get_json(silent=True) or {}
        if "theme" in d and d["theme"] in ("light", "dark"):
            store.set_setting(uid, "theme", d["theme"])
        if "default_method" in d and d["default_method"] in sg.METHODS:
            store.set_setting(uid, "default_method", d["default_method"])
        if "autosave" in d:
            store.set_setting(uid, "autosave", "1" if d["autosave"] else "0")
        if "warn_threshold" in d:
            try:
                v = float(d["warn_threshold"])
            except (TypeError, ValueError):
                return jerr("Utilization threshold must be a number between 1 and 100.")
            if not 1 <= v <= 100:
                return jerr("Utilization threshold must be a number between 1 and 100.")
            store.set_setting(uid, "warn_threshold", str(v))
        prof = {k: str(d[k]).strip()[:120] for k in ("display_name", "email") if k in d}
        if "display_name" in prof and not prof["display_name"]:
            return jerr("Name cannot be empty.")
        store.update_user(uid, **prof)
        return jok(settings=store.get_settings(uid))

    @app.post("/api/password")
    @login_required
    def api_password():
        d, u = request.get_json(silent=True) or {}, current_user()
        if not check_password_hash(u["password_hash"], d.get("current") or ""):
            return jerr("Current password is incorrect.", 400, field="current")
        if len(d.get("new") or "") < 8:
            return jerr("New password must be at least 8 characters.", 400, field="new")
        if d.get("new") != d.get("confirm"):
            return jerr("New passwords do not match.", 400, field="confirm")
        store.update_user(u["id"], password_hash=generate_password_hash(d["new"]))
        return jok(message="Password updated")

    @app.post("/api/plan")
    @login_required
    def api_plan():
        plan = (request.get_json(silent=True) or {}).get("plan")
        if plan not in PLANS:
            return jerr("Unknown plan.")
        store.update_user(session["uid"], plan=plan)
        return jok(plan=plan, price=PLANS[plan]["price"], features=PLANS[plan]["features"])

    def own_files(folder: str, uid: int) -> list[Path]:
        return [p for p in dirs[folder].glob(f"{uid}_*")]

    @app.post("/api/clear-temp")
    @login_required
    def api_clear_temp():
        n = 0
        for folder in ("uploads", "outputs"):
            for p in own_files(folder, session["uid"]):
                p.unlink(missing_ok=True)
                n += 1
        return jok(removed=n)

    @app.post("/api/reset-demo")
    @login_required
    def api_reset():
        store.clear_history(session["uid"])
        for folder in ("uploads", "outputs"):
            for p in own_files(folder, session["uid"]):
                p.unlink(missing_ok=True)
        return jok(message="Demo data reset")

    @app.post("/api/delete-account")
    @login_required
    def api_delete():
        d, u = request.get_json(silent=True) or {}, current_user()
        if not check_password_hash(u["password_hash"], d.get("password") or ""):
            return jerr("Password is incorrect.", 400, field="password")
        for folder in ("uploads", "outputs"):
            for p in own_files(folder, u["id"]):
                p.unlink(missing_ok=True)
        store.delete_user(u["id"])
        csrf = session.get("csrf")
        session.clear()
        session["csrf"] = csrf or secrets.token_hex(16)
        return jok(next=url_for("logged_out"))

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
