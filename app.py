import hashlib
import io
import os
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
import secrets
import sqlite3
import time
from typing import Annotated

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from answer import ProviderError, answer_question, llm_mode

load_dotenv()
ROOT = Path(__file__).resolve().parent
DATABASE = Path(os.getenv("DATABASE_PATH", ROOT / "data/assistant.sqlite"))
LIMIT_BYTES = 10 * 1024 * 1024
SESSION_TTL = 12 * 60 * 60
SECURE_COOKIE = os.getenv("COOKIE_SECURE", "false").lower() == "true"


@contextmanager
def database():
    connection = sqlite3.connect(DATABASE, timeout=10)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        yield connection
    finally:
        connection.close()


@asynccontextmanager
async def lifespan(_):
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.executescript("""
        PRAGMA journal_mode = WAL;
        CREATE TABLE IF NOT EXISTS organizations (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL, token TEXT NOT NULL UNIQUE,
            asked INTEGER NOT NULL DEFAULT 0,
            answered INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS sessions (
            digest TEXT PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES organizations(id),
            expires INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES organizations(id),
            name TEXT NOT NULL, pages INTEGER NOT NULL, bytes INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS documents_org ON documents(org_id);
        CREATE TABLE IF NOT EXISTS pages (
            document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            page INTEGER NOT NULL, text TEXT NOT NULL, PRIMARY KEY(document_id, page)
        );
        CREATE TABLE IF NOT EXISTS ask_limits (
            org_id INTEGER PRIMARY KEY REFERENCES organizations(id),
            window INTEGER NOT NULL, requests INTEGER NOT NULL
        );
        """)
    yield


app = FastAPI(title="Policy Desk", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.middleware("http")
async def security_headers(request, call_next):
    if request.method in {"POST", "DELETE"} and request.url.path.startswith("/api/") and request.url.path != "/api/ask":
        if request.headers.get("X-Policy-Desk") != "1":
            return JSONResponse({"detail": "Missing request header."}, status_code=403)
    try:
        length = int(request.headers.get("content-length", 0))
    except ValueError:
        return JSONResponse({"detail": "Invalid request length."}, status_code=400)
    limit = LIMIT_BYTES + 65536 if request.url.path == "/api/documents" else 16384
    if length > limit:
        return JSONResponse({"detail": "Request exceeds the size limit."}, status_code=413)
    response = await call_next(request)
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith(("/api/", "/assistant/")):
        response.headers["Cache-Control"] = "no-store"
    if not request.url.path.startswith("/assistant/"):
        response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; base-uri 'none'; "
        "form-action 'self'"
    )
    return response


class Login(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=8, max_length=128)


class Registration(Login):
    name: str = Field(min_length=2, max_length=80, pattern=r"\S")


class Question(BaseModel):
    token: str = Field(min_length=32, max_length=80)
    question: str = Field(min_length=1, max_length=1500)


def password_digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()


def session_digest(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def start_session(db, org_id, response):
    raw = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires <= ?", (int(time.time()),))
    db.execute("INSERT INTO sessions VALUES (?, ?, ?)",
               (session_digest(raw), org_id, int(time.time()) + SESSION_TTL))
    response.set_cookie("desk_session", raw, httponly=True, secure=SECURE_COOKIE,
                        samesite="lax", max_age=SESSION_TTL)


def current_org(request: Request):
    with database() as db:
        org = db.execute("""
            SELECT o.* FROM organizations o JOIN sessions s ON o.id = s.org_id
            WHERE s.digest = ? AND s.expires > ?
        """, (session_digest(request.cookies.get("desk_session", "")), int(time.time()))).fetchone()
    if org is None:
        raise HTTPException(401, "Sign in to manage your organization.")
    return org


Org = Annotated[sqlite3.Row, Depends(current_org)]


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(ROOT / "static/index.html")


@app.get("/assistant/{token}", include_in_schema=False)
def visitor(token: str):
    return FileResponse(ROOT / "static/chat.html")


@app.post("/api/register", status_code=201)
def register(body: Registration, response: Response):
    salt = secrets.token_hex(16)
    password = salt + ":" + password_digest(body.password, salt)
    try:
        with database() as db:
            row = db.execute("INSERT INTO organizations (name,email,password,token) VALUES (?,?,?,?)",
                             (body.name.strip(), body.email.lower(), password, secrets.token_urlsafe(32)))
            start_session(db, row.lastrowid, response)
            db.commit()
    except sqlite3.IntegrityError as error:
        raise HTTPException(409, "This email is already registered.") from error
    return {"ok": True}


@app.post("/api/login")
def login(body: Login, response: Response):
    with database() as db:
        org = db.execute("SELECT * FROM organizations WHERE email = ?", (body.email.lower(),)).fetchone()
        salt, stored = org["password"].split(":") if org else ("0" * 32, "")
        valid = secrets.compare_digest(password_digest(body.password, salt), stored)
        if not valid:
            raise HTTPException(401, "Email or password is incorrect.")
        start_session(db, org["id"], response)
        db.commit()
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    with database() as db:
        db.execute("DELETE FROM sessions WHERE digest = ?", (session_digest(request.cookies.get("desk_session", "")),))
        db.commit()
    response.delete_cookie("desk_session", secure=SECURE_COOKIE, httponly=True, samesite="lax")
    return {"ok": True}


@app.get("/api/dashboard")
def dashboard(org: Org):
    with database() as db:
        documents = db.execute("""
            SELECT id,name,pages,bytes,created_at FROM documents WHERE org_id = ? ORDER BY id
        """, (org["id"],)).fetchall()
    return {
        "name": org["name"], "email": org["email"], "token": org["token"],
        "public_base": os.getenv("PUBLIC_BASE_URL", "").rstrip("/"),
        "documents": [dict(doc) for doc in documents],
        "asked": org["asked"], "answered": org["answered"], "llm": llm_mode(),
    }


@app.post("/api/assistant/rotate")
def rotate(org: Org):
    with database() as db:
        db.execute("UPDATE organizations SET token = ? WHERE id = ?",
                   (secrets.token_urlsafe(32), org["id"]))
        db.commit()
    return {"ok": True}


def extract_pdf(raw):
    if not raw.startswith(b"%PDF-"):
        raise HTTPException(422, "Upload a valid PDF.")
    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted:
            raise HTTPException(422, "Encrypted PDFs are unsupported.")
        count = len(reader.pages)
        if not 1 <= count <= 20:
            raise HTTPException(422, "Each PDF must contain 1 to 20 pages.")
        texts = [(page.extract_text() or "").strip()[:24000] for page in reader.pages]
    except (PdfReadError, ValueError, TypeError, KeyError, IndexError, OSError, RecursionError) as error:
        raise HTTPException(422, "The PDF could not be processed.") from error
    if not any(texts):
        raise HTTPException(422, "No text was found. Upload a text-based PDF.")
    return texts


@app.post("/api/documents", status_code=201)
def upload(org: Org, file: UploadFile = File(...)):
    raw = file.file.read(LIMIT_BYTES + 1)
    if len(raw) > LIMIT_BYTES:
        raise HTTPException(413, "Each PDF can be at most 10 MB.")
    texts = extract_pdf(raw)
    name = (file.filename or "Document.pdf").replace("\\", "/").rsplit("/", 1)[-1][:160]
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        count = db.execute("SELECT COUNT(*) FROM documents WHERE org_id = ?", (org["id"],)).fetchone()[0]
        if count >= 10:
            raise HTTPException(409, "You can keep up to 10 PDFs. Delete one before uploading another.")
        doc = db.execute("INSERT INTO documents (org_id,name,pages,bytes) VALUES (?,?,?,?)",
                         (org["id"], name, len(texts), len(raw)))
        db.executemany("INSERT INTO pages VALUES (?,?,?)",
                       [(doc.lastrowid, page, content) for page, content in enumerate(texts, 1)])
        db.commit()
    return {"id": doc.lastrowid, "name": name, "pages": len(texts)}


@app.delete("/api/documents/{doc_id}", status_code=204)
def delete_document(doc_id: int, org: Org):
    with database() as db:
        deleted = db.execute("DELETE FROM documents WHERE id = ? AND org_id = ?", (doc_id, org["id"]))
        if not deleted.rowcount:
            raise HTTPException(404, "Document not found.")
        db.commit()


@app.post("/api/ask")
def ask(body: Question):
    question = body.question.strip()
    if not question:
        raise HTTPException(422, "Enter a question.")
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        org = db.execute("SELECT id FROM organizations WHERE token = ?", (body.token,)).fetchone()
        if org is None:
            raise HTTPException(404, "This assistant link is invalid or has been replaced.")
        org_id = org["id"]
        window = int(time.time()) // 60
        requests = db.execute("""
            INSERT INTO ask_limits VALUES (?, ?, 1)
            ON CONFLICT(org_id) DO UPDATE SET
                requests = CASE WHEN window = excluded.window THEN requests + 1 ELSE 1 END,
                window = excluded.window
            RETURNING requests
        """, (org_id, window)).fetchone()[0]
        if requests > 30:
            raise HTTPException(429, "This assistant has reached its request limit. Try again shortly.")
        pages = db.execute("""
            SELECT d.name, p.page, p.text FROM pages p
            JOIN documents d ON p.document_id = d.id WHERE d.org_id = ? ORDER BY d.id, p.page
        """, (org_id,)).fetchall()
        db.execute("UPDATE organizations SET asked = asked + 1 WHERE id = ?", (org_id,))
        db.commit()
    try:
        result = answer_question(question, [dict(page) for page in pages])
    except ProviderError as error:
        raise HTTPException(502, "The language model is temporarily unavailable. Try again shortly.") from error
    except Exception as error:
        raise HTTPException(500, "The answer could not be processed.") from error
    if result["references"]:
        with database() as db:
            db.execute("UPDATE organizations SET answered = answered + 1 WHERE id = ?", (org_id,))
            db.commit()
    return result
