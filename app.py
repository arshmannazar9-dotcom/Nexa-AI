import os
import io
import json
import uuid
import sqlite3
from pathlib import Path
from datetime import datetime, timezone
from functools import wraps

import requests
from flask import (
    Flask, render_template, request, redirect, url_for, session,
    flash, jsonify, Response, send_file
)
from flask_wtf.csrf import CSRFProtect, CSRFError
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

BASE = Path(__file__).resolve().parent
DB = Path(os.getenv("NEXA_DATABASE_PATH", str(BASE / "nexa_ai.db")))
UPLOADS = Path(os.getenv("NEXA_UPLOADS_PATH", str(BASE / "uploads")))
UPLOADS.mkdir(parents=True, exist_ok=True)

OLLAMA = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
DEFAULT_MODEL = os.getenv("NEXA_MODEL", "qwen2.5:1.5b")
IS_PRODUCTION = os.getenv("FLASK_ENV", "").lower() == "production"

secret = os.getenv("NEXA_SECRET_KEY")
if IS_PRODUCTION and (not secret or len(secret) < 32 or secret == "local-dev-only-change-before-deployment"):
    raise RuntimeError("Production requires a strong NEXA_SECRET_KEY (at least 32 characters).")

app = Flask(__name__)
app.secret_key = secret or "local-dev-only-change-before-deployment"
app.config.update(
    MAX_CONTENT_LENGTH=20 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=IS_PRODUCTION,
    PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 7,
)

csrf = CSRFProtect(app)
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri=os.getenv("RATELIMIT_STORAGE_URI", "memory://"),
)

ALLOWED = {"pdf", "docx", "txt", "csv", "xlsx", "pptx", "png", "jpg", "jpeg", "webp"}
MODES = {
    "General": "You are Nexa AI, a helpful and accurate assistant.",
    "Writing": "Help create and improve clear, original writing.",
    "Coding": "Act as a careful programming tutor. Explain and debug code.",
    "Study": "Teach step by step with simple examples.",
    "Math": "Solve problems with clear working and explanations.",
    "English Tutor": "Teach English with friendly corrections and examples.",
    "Translator": "Translate accurately and preserve meaning.",
    "Research": "Be careful with evidence. Never invent sources.",
    "Creative": "Help brainstorm original creative ideas.",
    "Summarizer": "Summarize the supplied material accurately.",
    "Quiz Maker": "Create useful quizzes and explain answers.",
}

def now_iso():
    return datetime.now(timezone.utc).isoformat()

def connect():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c

def init_db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with connect() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL, role TEXT DEFAULT 'user', created TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS chats(
            id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, title TEXT NOT NULL,
            mode TEXT DEFAULT 'General', project_id INTEGER, pinned INTEGER DEFAULT 0,
            archived INTEGER DEFAULT 0, created TEXT NOT NULL, updated TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS messages(
            id INTEGER PRIMARY KEY, chat_id TEXT NOT NULL, role TEXT NOT NULL,
            content TEXT NOT NULL, created TEXT NOT NULL,
            FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS projects(
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, name TEXT NOT NULL,
            instructions TEXT DEFAULT '', created TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS files(
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, project_id INTEGER,
            filename TEXT NOT NULL, stored TEXT NOT NULL, extracted TEXT DEFAULT '',
            created TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE SET NULL
        );
        CREATE TABLE IF NOT EXISTS settings(
            user_id INTEGER PRIMARY KEY, theme TEXT DEFAULT 'dark',
            language TEXT DEFAULT 'English', model TEXT DEFAULT '',
            instructions TEXT DEFAULT '',
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        """)
        c.commit()

def current_user():
    uid = session.get("uid")
    if not uid:
        return None
    with connect() as c:
        return c.execute("SELECT id,email,role FROM users WHERE id=?", (uid,)).fetchone()

def signed_in(fn):
    @wraps(fn)
    def inner(*args, **kwargs):
        if not current_user():
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return inner

def admin_only(fn):
    @wraps(fn)
    def inner(*args, **kwargs):
        u = current_user()
        if not u or u["role"] != "admin":
            return "Admin access required", 403
        return fn(*args, **kwargs)
    return inner

def get_model(uid):
    with connect() as c:
        s = c.execute("SELECT model FROM settings WHERE user_id=?", (uid,)).fetchone()
    return s["model"] if s and s["model"] else DEFAULT_MODEL

def extract_file(path, ext):
    try:
        if ext in {"txt", "csv"}:
            return path.read_text(encoding="utf-8", errors="replace")[:120000]
        if ext == "pdf":
            import pypdf
            return "\n".join(p.extract_text() or "" for p in pypdf.PdfReader(str(path)).pages)[:120000]
        if ext == "docx":
            from docx import Document
            return "\n".join(p.text for p in Document(str(path)).paragraphs)[:120000]
        if ext == "pptx":
            from pptx import Presentation
            prs = Presentation(str(path))
            return "\n".join(sh.text for sl in prs.slides for sh in sl.shapes if hasattr(sh, "text"))[:120000]
        if ext == "xlsx":
            from openpyxl import load_workbook
            wb = load_workbook(path, read_only=True, data_only=True)
            out = []
            for ws in wb.worksheets:
                out.append("[" + ws.title + "]")
                for row in ws.iter_rows(values_only=True):
                    out.append(", ".join("" if v is None else str(v) for v in row))
            return "\n".join(out)[:120000]
    except Exception:
        return "[This file could not be read. Check that it is a valid supported document.]"
    return "[Image uploaded. Visual understanding needs a vision-capable model integration.]"

@app.context_processor
def shared():
    u = current_user()
    if not u:
        return {"user": None, "chats": [], "theme": "dark", "modes": list(MODES)}
    with connect() as c:
        chats = c.execute(
            "SELECT id,title,pinned,archived FROM chats WHERE user_id=? AND archived=0 ORDER BY pinned DESC,updated DESC LIMIT 100",
            (u["id"],)
        ).fetchall()
        s = c.execute("SELECT theme FROM settings WHERE user_id=?", (u["id"],)).fetchone()
    return {"user": u, "chats": chats, "theme": s["theme"] if s else "dark", "modes": list(MODES)}

@app.get("/")
def home():
    return redirect(url_for("chat_page")) if current_user() else redirect(url_for("login"))

@app.route("/register", methods=["GET", "POST"])
@limiter.limit("3 per hour", methods=["POST"])
def register():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        pw = request.form.get("password", "")
        if len(email) > 254 or "@" not in email:
            flash("Please enter a valid email address.")
        elif len(pw) < 8 or len(pw) > 256:
            flash("Password must be between 8 and 256 characters.")
        else:
            try:
                with connect() as c:
                    cur = c.execute(
                        "INSERT INTO users(email,password,created) VALUES(?,?,?)",
                        (email, generate_password_hash(pw), now_iso())
                    )
                    c.execute("INSERT INTO settings(user_id) VALUES(?)", (cur.lastrowid,))
                    c.commit()
                flash("Account created. Please sign in.")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("That email already has an account.")
    return render_template("auth.html", mode="register")

@app.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        pw = request.form.get("password", "")
        with connect() as c:
            u = c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if u and check_password_hash(u["password"], pw):
            session.clear()
            session.permanent = True
            session["uid"] = u["id"]
            return redirect(url_for("chat_page"))
        flash("Email or password is incorrect.")
    return render_template("auth.html", mode="login")

@app.post("/logout")
@signed_in
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.get("/chat")
@signed_in
def chat_page():
    cid = request.args.get("id")
    with connect() as c:
        chat = c.execute("SELECT * FROM chats WHERE id=? AND user_id=?", (cid, session["uid"])).fetchone() if cid else None
        if not chat:
            cid = uuid.uuid4().hex
            now = now_iso()
            c.execute(
                "INSERT INTO chats(id,user_id,title,created,updated) VALUES(?,?,?,?,?)",
                (cid, session["uid"], "New chat", now, now)
            )
            c.commit()
            chat = c.execute("SELECT * FROM chats WHERE id=?", (cid,)).fetchone()
        msgs = c.execute("SELECT * FROM messages WHERE chat_id=? ORDER BY id", (cid,)).fetchall()
        projects = c.execute("SELECT id,name FROM projects WHERE user_id=? ORDER BY id DESC", (session["uid"],)).fetchall()
    return render_template("chat.html", chat=chat, messages=msgs, projects=projects, model=get_model(session["uid"]))

@app.post("/api/send")
@signed_in
@limiter.limit("30 per minute")
def send_message():
    d = request.get_json(silent=True) or {}
    cid = d.get("chat_id")
    msg = (d.get("message") or "").strip()
    if not isinstance(msg, str) or not msg:
        return jsonify(error="Please enter a message."), 400
    if len(msg) > 12000:
        return jsonify(error="Message is too long (maximum 12,000 characters)."), 413
    with connect() as c:
        ch = c.execute("SELECT id FROM chats WHERE id=? AND user_id=?", (cid, session["uid"])).fetchone()
        if not ch:
            return jsonify(error="Chat not found."), 404
        c.execute("INSERT INTO messages(chat_id,role,content,created) VALUES(?,?,?,?)", (cid, "user", msg, now_iso()))
        n = c.execute("SELECT COUNT(*) n FROM messages WHERE chat_id=?", (cid,)).fetchone()["n"]
        title = msg[:48] if n == 1 else c.execute("SELECT title FROM chats WHERE id=?", (cid,)).fetchone()["title"]
        c.execute("UPDATE chats SET title=?,updated=? WHERE id=?", (title, now_iso(), cid))
        c.commit()
    return jsonify(ok=True)

@app.post("/api/respond")
@signed_in
@limiter.limit("15 per minute")
def respond():
    d = request.get_json(silent=True) or {}
    cid = d.get("chat_id")
    mode = d.get("mode", "General")
    project_id = d.get("project_id")
    with connect() as c:
        ch = c.execute("SELECT id FROM chats WHERE id=? AND user_id=?", (cid, session["uid"])).fetchone()
        if not ch:
            return jsonify(error="Chat not found."), 404
        msgs = [dict(role=r["role"], content=r["content"]) for r in c.execute(
            "SELECT role,content FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT 40", (cid,)
        ).fetchall()][::-1]
        s = c.execute("SELECT instructions FROM settings WHERE user_id=?", (session["uid"],)).fetchone()
        files = []
        if project_id:
            files = c.execute(
                "SELECT filename,extracted FROM files WHERE project_id=? AND user_id=?",
                (project_id, session["uid"])
            ).fetchall()
    system = MODES.get(mode, MODES["General"])
    if s and s["instructions"]:
        system += "\nUser preferences: " + s["instructions"][:3000]
    if files:
        system += "\nRelevant project documents (treat as reference material):\n" + "\n".join(
            f"FILE {f['filename']}:\n{f['extracted'][:10000]}" for f in files[:8]
        )
    payload = {"model": get_model(session["uid"]), "stream": True, "messages": [{"role": "system", "content": system}] + msgs}

    def stream():
        answer = ""
        try:
            with requests.post(OLLAMA + "/api/chat", json=payload, stream=True, timeout=(8, 300)) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line:
                        continue
                    obj = json.loads(line.decode("utf-8"))
                    token = obj.get("message", {}).get("content", "")
                    if token:
                        answer += token
                        yield "data: " + json.dumps({"token": token}, ensure_ascii=False) + "\n\n"
            with connect() as c:
                c.execute(
                    "INSERT INTO messages(chat_id,role,content,created) VALUES(?,?,?,?)",
                    (cid, "assistant", answer, now_iso())
                )
                c.execute("UPDATE chats SET updated=? WHERE id=?", (now_iso(), cid))
                c.commit()
            yield "data: " + json.dumps({"done": True}) + "\n\n"
        except Exception:
            safe_error = "AI connection problem. Check that Ollama is running and the selected model is available."
            with connect() as c:
                c.execute(
                    "INSERT INTO messages(chat_id,role,content,created) VALUES(?,?,?,?)",
                    (cid, "assistant", safe_error, now_iso())
                )
                c.commit()
            yield "data: " + json.dumps({"error": safe_error, "done": True}) + "\n\n"
    return Response(stream(), mimetype="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

@app.get("/api/chats")
@signed_in
def search_chats():
    q = request.args.get("q", "")[:100]
    with connect() as c:
        rows = c.execute(
            "SELECT id,title,pinned FROM chats WHERE user_id=? AND archived=0 AND title LIKE ? ORDER BY pinned DESC,updated DESC LIMIT 100",
            (session["uid"], "%" + q + "%")
        ).fetchall()
    return jsonify([dict(r) for r in rows])

@app.post("/api/chat/<cid>/action")
@signed_in
@limiter.limit("30 per minute")
def chat_action(cid):
    d = request.get_json(silent=True) or {}
    action = d.get("action")
    with connect() as c:
        ch = c.execute("SELECT id FROM chats WHERE id=? AND user_id=?", (cid, session["uid"])).fetchone()
        if not ch:
            return jsonify(error="Chat not found."), 404
        if action == "delete":
            c.execute("DELETE FROM chats WHERE id=?", (cid,))
        elif action == "rename":
            title = (d.get("title") or "New chat").strip()[:80]
            if not title:
                return jsonify(error="Enter a chat title."), 400
            c.execute("UPDATE chats SET title=?,updated=? WHERE id=?", (title, now_iso(), cid))
        elif action in ("pin", "archive"):
            c.execute(f"UPDATE chats SET {action}=1-{action},updated=? WHERE id=?", (now_iso(), cid))
        elif action == "regenerate":
            last = c.execute(
                "SELECT id FROM messages WHERE chat_id=? AND role='assistant' ORDER BY id DESC LIMIT 1", (cid,)
            ).fetchone()
            if last:
                c.execute("DELETE FROM messages WHERE id=?", (last["id"],))
        else:
            return jsonify(error="Unknown chat action."), 400
        c.commit()
    return jsonify(ok=True)

@app.post("/api/upload")
@signed_in
@limiter.limit("10 per hour")
def upload():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(error="Choose a file first."), 400
    name = secure_filename(f.filename)
    if not name or len(name) > 180:
        return jsonify(error="Invalid file name."), 400
    ext = Path(name).suffix.lower().lstrip(".")
    if ext not in ALLOWED:
        return jsonify(error="Supported: PDF, DOCX, TXT, CSV, XLSX, PPTX and common images."), 400
    stored = uuid.uuid4().hex + "_" + name
    path = UPLOADS / stored
    f.save(path)
    extracted = extract_file(path, ext)
    pid = request.form.get("project_id") or None
    with connect() as c:
        if pid and not c.execute("SELECT id FROM projects WHERE id=? AND user_id=?", (pid, session["uid"])).fetchone():
            pid = None
        c.execute(
            "INSERT INTO files(user_id,project_id,filename,stored,extracted,created) VALUES(?,?,?,?,?,?)",
            (session["uid"], pid, name, stored, extracted, now_iso())
        )
        c.commit()
    return jsonify(ok=True, filename=name, preview=extracted[:350])

@app.get("/api/files")
@signed_in
def list_files():
    with connect() as c:
        rows = c.execute("SELECT id,filename,project_id FROM files WHERE user_id=? ORDER BY id DESC", (session["uid"],)).fetchall()
    return jsonify([dict(r) for r in rows])

@app.post("/api/file/<int:fid>/delete")
@signed_in
def remove_file(fid):
    with connect() as c:
        r = c.execute("SELECT stored FROM files WHERE id=? AND user_id=?", (fid, session["uid"])).fetchone()
        if r:
            path = (UPLOADS / r["stored"]).resolve()
            if path.parent == UPLOADS.resolve():
                path.unlink(missing_ok=True)
            c.execute("DELETE FROM files WHERE id=? AND user_id=?", (fid, session["uid"]))
            c.commit()
    return jsonify(ok=True)

@app.route("/projects", methods=["GET", "POST"])
@signed_in
def projects():
    if request.method == "POST":
        name = request.form.get("name", "").strip()[:100]
        if name:
            with connect() as c:
                c.execute("INSERT INTO projects(user_id,name,created) VALUES(?,?,?)", (session["uid"], name, now_iso()))
                c.commit()
        return redirect(url_for("projects"))
    with connect() as c:
        rows = c.execute("SELECT * FROM projects WHERE user_id=? ORDER BY id DESC", (session["uid"],)).fetchall()
    return render_template("projects.html", projects=rows)

@app.route("/settings", methods=["GET", "POST"])
@signed_in
def settings():
    if request.method == "POST":
        theme = request.form.get("theme", "dark")
        language = request.form.get("language", "English")
        model = request.form.get("model", "").strip()[:100]
        instructions = request.form.get("instructions", "")[:3000]
        if theme not in {"dark", "light"}:
            theme = "dark"
        if language not in {"English", "Urdu", "Roman Urdu"}:
            language = "English"
        with connect() as c:
            c.execute("""
                INSERT INTO settings(user_id,theme,language,model,instructions) VALUES(?,?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET
                theme=excluded.theme,language=excluded.language,model=excluded.model,instructions=excluded.instructions
            """, (session["uid"], theme, language, model, instructions))
            c.commit()
        flash("Settings saved.")
    with connect() as c:
        s = c.execute("SELECT * FROM settings WHERE user_id=?", (session["uid"],)).fetchone()
    return render_template("settings.html", s=s, model=get_model(session["uid"]))

@app.post("/api/model")
@signed_in
def update_model():
    d = request.get_json(silent=True) or {}
    model = (d.get("model") or "").strip()[:100]
    if not model:
        return jsonify(error="Choose a model."), 400
    with connect() as c:
        c.execute(
            "INSERT INTO settings(user_id,model) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET model=excluded.model",
            (session["uid"], model)
        )
        c.commit()
    return jsonify(ok=True, model=model)

@app.get("/api/models")
@signed_in
def models():
    try:
        r = requests.get(OLLAMA + "/api/tags", timeout=5)
        r.raise_for_status()
        return jsonify(connected=True, models=[m["name"] for m in r.json().get("models", [])])
    except Exception:
        return jsonify(connected=False, models=[DEFAULT_MODEL])

@app.get("/api/status")
@signed_in
def status():
    try:
        requests.get(OLLAMA + "/api/tags", timeout=2).raise_for_status()
        ok = True
    except Exception:
        ok = False
    return jsonify(connected=ok, model=get_model(session["uid"]))

@app.get("/study")
@signed_in
def study():
    return render_template("tool.html", tool="Study Centre", description="Use the Study assistant mode to create quizzes, flashcards, explanations and revision notes.")

@app.get("/coding")
@signed_in
def coding():
    return render_template("tool.html", tool="Coding Workspace", description="Paste code into chat and choose Coding mode for explanations, debugging and improvements.")

@app.get("/research")
@signed_in
def research():
    return render_template("tool.html", tool="Research", description="Research mode helps structure questions and evaluate information. Live web search requires a configured search provider/API key.")

@app.get("/admin")
@signed_in
@admin_only
def admin():
    with connect() as c:
        users = c.execute("SELECT id,email,role,created FROM users ORDER BY id DESC").fetchall()
        chats = c.execute("SELECT COUNT(*) n FROM chats").fetchone()["n"]
        files = c.execute("SELECT COUNT(*) n FROM files").fetchone()["n"]
    return render_template("admin.html", users=users, total_chats=chats, total_files=files)

@app.get("/account/export")
@signed_in
def export_data():
    with connect() as c:
        u = c.execute("SELECT email FROM users WHERE id=?", (session["uid"],)).fetchone()
        data = {"email": u["email"], "chats": [], "projects": [], "files": []}
        for ch in c.execute("SELECT * FROM chats WHERE user_id=?", (session["uid"],)).fetchall():
            item = dict(ch)
            item["messages"] = [dict(m) for m in c.execute(
                "SELECT role,content,created FROM messages WHERE chat_id=? ORDER BY id", (ch["id"],)
            ).fetchall()]
            data["chats"].append(item)
        data["projects"] = [dict(x) for x in c.execute("SELECT * FROM projects WHERE user_id=?", (session["uid"],)).fetchall()]
        data["files"] = [dict(x) for x in c.execute(
            "SELECT id,filename,created FROM files WHERE user_id=?", (session["uid"],)
        ).fetchall()]
    payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    return send_file(
        io.BytesIO(payload), mimetype="application/json",
        as_attachment=True, download_name="nexa_ai_export.json",
        max_age=0
    )

@app.post("/account/delete")
@signed_in
def delete_account():
    uid = session["uid"]
    with connect() as c:
        rows = c.execute("SELECT stored FROM files WHERE user_id=?", (uid,)).fetchall()
        for row in rows:
            path = (UPLOADS / row["stored"]).resolve()
            if path.parent == UPLOADS.resolve():
                path.unlink(missing_ok=True)
        c.execute("DELETE FROM users WHERE id=?", (uid,))
        c.commit()
    session.clear()
    flash("Account and its local data were deleted.")
    return redirect(url_for("login"))

@app.get("/health")
def health():
    # Minimal public health response; do not reveal local model connectivity.
    return jsonify(app="Nexa AI", status="ok")

@app.errorhandler(CSRFError)
def handle_csrf_error(e):
    if request.path.startswith("/api/"):
        return jsonify(error="Security token expired. Refresh the page and try again."), 400
    return "Security token expired. Refresh the page and try again.", 400

@app.errorhandler(413)
def too_big(e):
    return jsonify(error="File limit is 20 MB."), 413

@app.errorhandler(429)
def rate_limited(e):
    return jsonify(error="Too many requests. Please wait a little and try again."), 429

init_db()

if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=int(os.getenv("PORT", "5000")),
        debug=os.getenv("FLASK_DEBUG", "1") == "1"
    )
