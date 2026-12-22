#!/usr/bin/env python3
"""kdb.py — the AIX workspace knowledge DB (SQLite + FTS5, standard library only).

The ONLY store of every ticket, in `.agents/db/knowledge.db` (git-ignored, local to this machine): its documents (with a
revision history), attachments (images, office files: NOT in the DB, they stay in `.agents/tickets/<CODE>/assets/`; the DB
keeps path/size/sha256 and the text of their `.context.md`) and the ClickUp sync state. Folders on disk hold only the code
worktrees and the attachment files. A FAKE ticket (`create --fake`) is a local-only ticket that never touches ClickUp.

This is plumbing for the skills and hooks; the user never types these commands.

  state <CODE>                       `none` | `open` | `closed`, plus `fake` for a fake ticket (read-only, no side effects)
  create <CODE> [--fake] [--type ticket|release] [--file F]   create a ticket (ticket.md from F or a skeleton) in the DB
  fake-check <CODE>                  exit 0 when CODE may be a fake ticket; 3 when it is (or could be) a real one
  ensure <CODE>                      succeed when the ticket is in the DB (exit 2 otherwise)
  get <CODE> <name> [--rev N]        print a document (raw text), e.g. plan.md, comments/2026-12-15.md
  put <CODE> <name> (--file F | --stdin) [--note T]   create/update a document (new revision if changed)
  ls <CODE> [--kind K]               documents of a ticket;  history <CODE> <name>   revisions of one
  export <CODE> --to DIR             write the ticket back as plain files (staging / safety copy)
  sync-run <CODE> <ticket-sync args> run ticket-sync.py on a temporary copy and store the result in the DB (never for fakes)
  close <CODE>                       archive: move the folder to tickets/closed/ and update the DB paths
  reopen <CODE>                      the inverse of close: recover a closed ticket (folder back to tickets/, DB paths updated)
  export-zip [CODE ...] [--location open|closed] [--include-fake] [--include-knowledge | --knowledge-only] [--no-raw] [--to FILE]   ZIP of the chosen tickets (none given = all):
                                     documents WITH their revisions, sync state and the attachment files (default folder:
                                     .agents/transfer/, git-ignored); fake tickets only with --include-fake
  knowledge-add --title T --kind call|pdf|document|note [--date D] [--origin O] (--file F | --stdin)
                                     store a source (a call transcript, a PDF, a note ...) as general knowledge, code KN-<hash>;
                                     the agent then writes its digest.md with `put`. Same text twice = the same record.
  extract-text FILE                  plain text of a .vtt / .docx / .pdf / .txt / .md file (what knowledge-add reads)
  catalog [--location open|closed|all]   every real ticket of this DB (code | location | status | title + what it does), to match call topics to tickets by meaning
  knowledge-index [--since DAYS] [--limit N]   one compact entry per stored source (summary, topics, tickets named): the agent scans it and decides what to read
  mentions <TICKET-CODE>             a HINT only: sections that name the code or share words with the ticket; relevance is judged by the agent reading the sources
  knowledge-link KN-code CODE --evidence TEXT   keep a verified link (appended to the digest as a new revision)
  delete CODE --yes                   permanently remove a ticket record (backup first)
  import-zip FILE [--ticket CODE ...] [--dry-run] [--list] [--inventory]   MERGE a ZIP into the DB (never replaces; see cmd_import_zip)
  rev <CODE> <name>                  current revision number (0 = none); `put --base-rev N` refuses a stale write
  doctor [--quick] [--rebuild-index] integrity + consistency check;  restore [--from FILE]  back to the latest backup
  backup [--max-age-hours H]         compressed copy of DB + attachments to .agents/backups/ (git-ignored)
  browse <noun> [--list|--last|--all|--count|<#|date|name>] [--ticket C]   noun = ticket|comments|plans|commits|docs|prs|reviews|attachments
  search <q> ... | show <suffix|id> | list | stats

search modes: default = all words (AND, stemmed, ranked by BM25, title weighs more); --any = OR;
--sub = substring (file names, identifiers, SHAs; case-insensitive, >= 3 chars per term);
--raw = FTS5 syntax. Secrets-looking strings are masked in the search index only (documents are stored raw).
Kinds: ticket, plan, comment, commits, commit, docs, pr, review, summary-local, image-context, release, other.
"""
import argparse
import contextlib
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(os.environ.get("AIX_ROOT") or Path(__file__).resolve().parents[2])
TICKETS = ROOT / ".agents" / "tickets"
RELEASES = ROOT / ".agents" / "releases"
DB_DIR = Path(os.environ.get("AIX_KDB_DIR") or ROOT / ".agents" / "db")
DB_PATH = Path(os.environ.get("AIX_KDB") or DB_DIR / "knowledge.db")
ASSETS = Path(os.environ.get("AIX_KDB_ASSETS") or DB_DIR / "assets")
BACKUP_DIR = Path(os.environ.get("AIX_KDB_BACKUPS") or ROOT / ".agents" / "backups")  # git-ignored
BACKUP_KEEP = 14
TRANSFER_DIR = Path(os.environ.get("AIX_KDB_TRANSFER") or ROOT / ".agents" / "transfer")  # git-ignored
ZIP_FORMAT = "aix-ticket-transfer"
MAX_ZIP_FILE = 200 * 1024 * 1024
SCHEMA_VERSION = "2"
MAX_BYTES = 2 * 1024 * 1024
PRUNE = {"code", "node_modules", ".git", "__pycache__"}
SKIP_FILES = {".session", "sync.json", "MIGRATED_TO_DB.txt"}
MARKER = "MIGRATED_TO_DB.txt"
CODE_RE = re.compile(r"^[A-Z][A-Z0-9]{1,9}-[0-9]+$")
KN_RE = re.compile(r"^KN-[0-9a-f]{8}$")  # general-knowledge records (type 'knowledge'): the code is a hash of the source text
KN_KINDS = ("call", "pdf", "document", "note")
MAX_SOURCE_CHARS = 5_000_000
DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")

TOP_FILES = {"ticket.md": "ticket", "plan.md": "plan", "commits.md": "commits", "docs.md": "docs",
             "summary.local.md": "summary-local", "source.md": "source", "digest.md": "digest"}
TOP_DIRS = {"plans": "plan", "comments": "comment", "commits": "commit", "pr": "pr", "reviews": "review"}

SECRET_RES = [
    (re.compile(r"(?i)\b(Bearer)\s+[A-Za-z0-9._~+/=-]{16,}"), r"\1 ***"),
    (re.compile(r"(?i)\b((?:password|passwd|secret|token|api[_-]?key|pat)\s*[:=]\s*[\"']?)[A-Za-z0-9_\-+/=]{20,}"), r"\1***"),
    (re.compile(r"\b(?:ghp|gho|github_pat|glpat|xox[bap]|sk|pk)[-_][A-Za-z0-9_-]{16,}"), "***"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "***"),
    (re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), "***JWT***"),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS tickets(
  code TEXT PRIMARY KEY, location TEXT NOT NULL, title TEXT, status TEXT, points TEXT, estimate TEXT,
  link TEXT, doc_count INTEGER DEFAULT 0, last_doc_mtime REAL, migrated_at TEXT,
  type TEXT NOT NULL DEFAULT 'ticket');
CREATE TABLE IF NOT EXISTS docs(
  id INTEGER PRIMARY KEY, ticket TEXT, kind TEXT NOT NULL, rel_path TEXT NOT NULL UNIQUE, doc_date TEXT,
  title TEXT, body TEXT NOT NULL, size INTEGER, mtime REAL, sha256 TEXT,
  source TEXT NOT NULL DEFAULT 'legacy-md', indexed_at TEXT);
CREATE INDEX IF NOT EXISTS docs_ticket ON docs(ticket);
CREATE INDEX IF NOT EXISTS docs_kind ON docs(kind);
CREATE TABLE IF NOT EXISTS revisions(
  id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL, rev INTEGER NOT NULL, body TEXT NOT NULL,
  sha256 TEXT NOT NULL, created_at TEXT NOT NULL, author TEXT, note TEXT, UNIQUE(doc_id, rev));
CREATE TABLE IF NOT EXISTS attachments(
  id INTEGER PRIMARY KEY, ticket TEXT NOT NULL, name TEXT NOT NULL, store_path TEXT NOT NULL,
  sha256 TEXT, size INTEGER, added_at TEXT, UNIQUE(ticket, name));
CREATE TABLE IF NOT EXISTS sync_state(ticket TEXT PRIMARY KEY, state TEXT NOT NULL, updated_at TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
  title, body, content='docs', content_rowid='id', tokenize='porter unicode61 remove_diacritics 2');
CREATE VIRTUAL TABLE IF NOT EXISTS docs_tri USING fts5(
  body, content='docs', content_rowid='id', tokenize='trigram');
CREATE TRIGGER IF NOT EXISTS docs_ai AFTER INSERT ON docs BEGIN
  INSERT INTO docs_fts(rowid, title, body) VALUES (new.id, new.title, new.body);
  INSERT INTO docs_tri(rowid, body) VALUES (new.id, new.body);
END;
CREATE TRIGGER IF NOT EXISTS docs_ad AFTER DELETE ON docs BEGIN
  INSERT INTO docs_fts(docs_fts, rowid, title, body) VALUES ('delete', old.id, old.title, old.body);
  INSERT INTO docs_tri(docs_tri, rowid, body) VALUES ('delete', old.id, old.body);
END;
CREATE TRIGGER IF NOT EXISTS docs_au AFTER UPDATE ON docs BEGIN
  INSERT INTO docs_fts(docs_fts, rowid, title, body) VALUES ('delete', old.id, old.title, old.body);
  INSERT INTO docs_tri(docs_tri, rowid, body) VALUES ('delete', old.id, old.body);
  INSERT INTO docs_fts(rowid, title, body) VALUES (new.id, new.title, new.body);
  INSERT INTO docs_tri(rowid, body) VALUES (new.id, new.body);
END;
"""


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def inner_name(rel):
    """Logical document name inside its ticket (`plan.md`, `comments/2026-12-15.md`) from a rel_path."""
    m = re.match(r"^\.agents/tickets/(?:closed/)?[^/]+/(.*)$", rel)
    if m:
        return m.group(1)
    return re.sub(r"^\.agents/releases/", "", rel)


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")  # every commit is fsynced: a crash or power loss cannot lose a committed write
    conn.execute("PRAGMA busy_timeout=30000")
    conn.executescript(SCHEMA)
    tcols = {r["name"] for r in conn.execute("PRAGMA table_info(tickets)")}
    if "type" not in tcols:  # additive: 'ticket' | 'release'; the release records created before it are backfilled once
        conn.execute("ALTER TABLE tickets ADD COLUMN type TEXT NOT NULL DEFAULT 'ticket'")
        conn.execute("UPDATE tickets SET type='release' WHERE code LIKE 'REL-%'")
    if "fake" not in tcols:  # additive: 1 = a local-only ticket that never touches ClickUp
        conn.execute("ALTER TABLE tickets ADD COLUMN fake INTEGER NOT NULL DEFAULT 0")
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(docs)")}
    if "name" not in cols:  # v1 -> v2 (additive only: the DB may now hold the only copy of a ticket)
        conn.execute("ALTER TABLE docs ADD COLUMN name TEXT")
        for r in conn.execute("SELECT id, rel_path FROM docs").fetchall():
            conn.execute("UPDATE docs SET name=? WHERE id=?", (inner_name(r["rel_path"]), r["id"]))
    if "rev" not in cols:
        conn.execute("ALTER TABLE docs ADD COLUMN rev INTEGER NOT NULL DEFAULT 1")
    conn.execute("CREATE INDEX IF NOT EXISTS docs_ticket_name ON docs(ticket, name)")
    conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', ?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (SCHEMA_VERSION,))
    conn.commit()
    return conn


@contextlib.contextmanager
def tx(conn):
    """One write transaction (BEGIN IMMEDIATE: writers queue instead of racing on revision numbers)."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def scrub(text):
    n = 0
    for rx, repl in SECRET_RES:
        text, k = rx.subn(repl, text)
        n += k
    return text, n


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def att_path(store_path):
    """Attachments (images, office files, ...) are NOT stored in the DB: they stay in the ticket folder."""
    p = Path(store_path)
    return p if p.is_absolute() else ROOT / p


def classify(rel_in_ticket):
    parts = rel_in_ticket.split("/")
    if len(parts) == 1:
        return TOP_FILES.get(parts[0], "other")
    if parts[0] == "assets" and parts[-1].endswith(".context.md"):
        return "image-context"
    return TOP_DIRS.get(parts[0], "other")


def walk_files(base, md_only=True):
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in PRUNE)
        for fn in sorted(filenames):
            if md_only and not fn.endswith(".md"):
                continue
            p = Path(dirpath) / fn
            if p.is_file() and not p.is_symlink():
                yield p


def walk_md(base):
    yield from walk_files(base, True)


def doc_title(body, path):
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("#"):
            return s.lstrip("#").strip()[:200]
        if s:
            break
    return Path(path).name


def parse_ticket_fields(body):
    def field(name):
        m = re.search(r"^- \*\*" + re.escape(name) + r":\*\*\s*`?([^`\n]*)`?", body, re.M)
        return m.group(1).strip() if m else None

    summary = ""
    m = re.search(r"^## Summary\s*\n(.*?)(?=^## |\Z)", body, re.M | re.S)
    if m:
        summary = next((ln.strip() for ln in m.group(1).splitlines() if ln.strip()), "")
    return {"status": field("Status"), "points": field("Sprint points"), "estimate": field("Estimated time"),
            "link": field("Ticket link"), "title": re.sub(r"[*\\_`]+", "", summary)[:140]}


def refresh_counts(conn):
    conn.execute("UPDATE tickets SET doc_count=(SELECT COUNT(*) FROM docs d WHERE d.ticket=tickets.code), "
                 "last_doc_mtime=(SELECT MAX(mtime) FROM docs d WHERE d.ticket=tickets.code)")


# ------------------------------------------------------------------ ticket store (adopt / get / put / ...)

def ticket_row(conn, code):
    return conn.execute("SELECT * FROM tickets WHERE code = ? COLLATE NOCASE", (code,)).fetchone()


def need_migrated(conn, code):
    row = ticket_row(conn, code)
    if not row or not row["migrated_at"]:
        sys.stderr.write(f"kdb: ticket {code} is not in the DB yet; run `ensure {code}` first.\n")
        sys.exit(4)
    return row


def insert_db_doc(conn, ticket, name, location, raw_bytes, now, author, note):
    text = raw_bytes.decode("utf-8")  # strict: a non-UTF-8 file aborts the adoption instead of being altered
    masked, _ = scrub(text)
    base = ".agents/tickets/" + ("closed/" if location == "closed" else "")
    rel = f"{base}{ticket}/{name}"
    m = DATE_RE.match(Path(name).name)
    cur = conn.execute(
        "INSERT INTO docs(ticket, kind, rel_path, name, doc_date, title, body, size, mtime, sha256, source, rev, indexed_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,'db',1,?)",
        (ticket, classify(name), rel, name, m.group(1) if m else None, doc_title(text, name), masked,
         len(raw_bytes), time.time(), sha_bytes(raw_bytes), now))
    conn.execute("INSERT INTO revisions(doc_id, rev, body, sha256, created_at, author, note) VALUES (?,?,?,?,?,?,?)",
                 (cur.lastrowid, 1, text, sha_bytes(raw_bytes), now, author, note))
    return cur.lastrowid


def adopt(conn, code):
    """The DB is the only store: a ticket either is in it or it has to be created (`create`)."""
    row = ticket_row(conn, code)
    if row and row["migrated_at"]:
        n = conn.execute("SELECT COUNT(*) c FROM docs WHERE ticket=?", (row["code"],)).fetchone()["c"]
        a = conn.execute("SELECT COUNT(*) c FROM attachments WHERE ticket=?", (row["code"],)).fetchone()["c"]
        return "READY", row["code"], n, a
    sys.stderr.write(f"kdb: ticket '{code}' is not in the DB (create it with /ticket-create).\n")
    sys.exit(2)


def cmd_ensure(conn, a):
    status, code, n, att = adopt(conn, a.code)
    print(f"{status} {code} (documents={n}, attachments={att}, store=db)")


def doc_row(conn, code, name):
    return conn.execute("SELECT * FROM docs WHERE ticket=? COLLATE NOCASE AND name=?", (code, name)).fetchone()


def cmd_get(conn, a):
    row = need_migrated(conn, a.code)
    d = doc_row(conn, row["code"], a.name)
    if not d:
        names = [r["name"] for r in conn.execute("SELECT name FROM docs WHERE ticket=? ORDER BY name", (row["code"],))]
        close = [n for n in names if a.name.split("/")[-1] in n][:8]
        sys.stderr.write(f"kdb: no document '{a.name}' in {row['code']}." + (f" Similar: {', '.join(close)}" if close else "") + "\n")
        sys.exit(3)
    rev = a.rev or d["rev"]
    r = conn.execute("SELECT body FROM revisions WHERE doc_id=? AND rev=?", (d["id"], rev)).fetchone()
    if not r:
        sys.stderr.write(f"kdb: revision {rev} of {a.name} does not exist (latest is {d['rev']}).\n")
        sys.exit(3)
    sys.stdout.write(r["body"])


def put_doc(conn, code, name, text, author, note):
    """Create/update a document of a migrated ticket. Returns ('new'|'updated'|'unchanged', rev)."""
    row = ticket_row(conn, code)
    raw = text.encode("utf-8")
    sha = sha_bytes(raw)
    now = now_iso()
    d = doc_row(conn, row["code"], name)
    masked, _ = scrub(text)
    if d and d["sha256"] == sha:
        return "unchanged", d["rev"]
    if d:
        rev = d["rev"] + 1
        conn.execute("INSERT INTO revisions(doc_id, rev, body, sha256, created_at, author, note) VALUES (?,?,?,?,?,?,?)",
                     (d["id"], rev, text, sha, now, author, note))
        conn.execute("UPDATE docs SET body=?, title=?, size=?, mtime=?, sha256=?, rev=?, indexed_at=? WHERE id=?",
                     (masked, doc_title(text, name), len(raw), time.time(), sha, rev, now, d["id"]))
        res = "updated"
    else:
        insert_db_doc(conn, row["code"], name, row["location"], raw, now, author, note)
        rev, res = 1, "new"
    if name == "ticket.md":
        f = parse_ticket_fields(text)
        conn.execute("UPDATE tickets SET title=?, status=?, points=?, estimate=?, link=? WHERE code=?",
                     (f.get("title"), f.get("status"), f.get("points"), f.get("estimate"), f.get("link"), row["code"]))
    refresh_counts(conn)
    return res, rev


def valid_name(name):
    return bool(name) and not name.startswith("/") and ".." not in Path(name).parts and name.endswith(".md")


def cmd_put(conn, a):
    row = need_migrated(conn, a.code)
    if not valid_name(a.name):
        sys.exit("kdb: document names are relative markdown paths such as plan.md or comments/2026-12-15.md")
    if a.stdin:
        raw = sys.stdin.buffer.read()
    else:
        raw = Path(a.file).read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        sys.exit("kdb: the content is not valid UTF-8")
    with tx(conn):
        if a.base_rev is not None:
            cur = doc_row(conn, row["code"], a.name)
            now_rev = cur["rev"] if cur else 0
            if now_rev != a.base_rev:  # somebody else changed it since the caller read it: refuse, lose nothing
                sys.stderr.write(f"kdb: CONFLICT: {a.name} of {row['code']} is at revision {now_rev}, you edited revision "
                                 f"{a.base_rev}. Nothing was written. Re-read the latest (`get`), merge, and `put` again.\n")
                sys.exit(6)
        res, rev = put_doc(conn, row["code"], a.name, text, a.author, a.note)
    print(f"{res} {row['code']}/{a.name} rev {rev}")


def cmd_rev(conn, a):
    row = need_migrated(conn, a.code)
    d = doc_row(conn, row["code"], a.name)
    print(d["rev"] if d else 0)


def cmd_ls(conn, a):
    row = need_migrated(conn, a.code)
    q = "SELECT name, kind, rev, size, doc_date FROM docs WHERE ticket=?" + (" AND kind=?" if a.kind else "") + " ORDER BY name"
    for r in conn.execute(q, [row["code"]] + ([a.kind] if a.kind else [])):
        print(f"{r['name']:<46} {r['kind']:<13} rev {r['rev']:<3} {r['size']:>7}B {r['doc_date'] or ''}")
    att = conn.execute("SELECT COUNT(*) c FROM attachments WHERE ticket=?", (row["code"],)).fetchone()["c"]
    print(f"-- attachments (files): {att}")


def cmd_history(conn, a):
    row = need_migrated(conn, a.code)
    d = doc_row(conn, row["code"], a.name)
    if not d:
        sys.exit(f"kdb: no document '{a.name}' in {row['code']}")
    for r in conn.execute("SELECT rev, created_at, author, note, length(body) n FROM revisions WHERE doc_id=? ORDER BY rev", (d["id"],)):
        print(f"rev {r['rev']:<3} {r['created_at']}  {r['n']:>7} chars  {r['author'] or '-':<8} {r['note'] or ''}")


def export_ticket(conn, code, dest, link=False):
    """Write a migrated ticket back as plain files under `dest` (docs latest rev + attachments + sync.json)."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    n = 0
    for d in conn.execute("SELECT id, name FROM docs WHERE ticket=? ORDER BY name", (code,)).fetchall():
        r = conn.execute("SELECT body FROM revisions WHERE doc_id=? ORDER BY rev DESC LIMIT 1", (d["id"],)).fetchone()
        p = dest / d["name"]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(r["body"].encode("utf-8"))
        n += 1
    for at in conn.execute("SELECT name, store_path FROM attachments WHERE ticket=?", (code,)).fetchall():
        src = att_path(at["store_path"])
        if not src.is_file():
            continue
        p = dest / at["name"]
        p.parent.mkdir(parents=True, exist_ok=True)
        if link:
            os.symlink(src, p)  # staging for ticket-sync.py: no copies of the binaries
        else:
            shutil.copy2(src, p)
    s = conn.execute("SELECT state FROM sync_state WHERE ticket=?", (code,)).fetchone()
    if s:
        (dest / "sync.json").write_text(s["state"], encoding="utf-8")
    return n


def cmd_export(conn, a):
    row = need_migrated(conn, a.code)
    n = export_ticket(conn, row["code"], a.to)
    print(f"exported {row['code']}: {n} document(s) + attachments -> {a.to}")


def ingest_dir(conn, code, tdir, note):
    """Store what changed in a (temporary) ticket folder back into the DB. Returns a list of change lines."""
    changes = []
    row = ticket_row(conn, code)
    now = now_iso()
    tdir = Path(tdir)
    for f in walk_md(tdir):
        name = f.relative_to(tdir).as_posix()
        try:
            text = f.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            changes.append(f"SKIPPED (not UTF-8) {name}")
            continue
        res, rev = put_doc(conn, row["code"], name, text, "ticket-sync", note)
        if res != "unchanged":
            changes.append(f"{res} {name} (rev {rev})")
    for f in walk_files(tdir, md_only=False):
        if f.name.endswith(".md") or f.name in SKIP_FILES:
            continue
        name = f.relative_to(tdir).as_posix()
        raw = f.read_bytes()
        sha = sha_bytes(raw)
        ex = conn.execute("SELECT sha256 FROM attachments WHERE ticket=? AND name=?", (row["code"], name)).fetchone()
        if ex and ex["sha256"] == sha:
            continue
        real = TICKETS / ("closed" if row["location"] == "closed" else "") / row["code"]
        dest = real / name  # binaries live in the ticket folder, never inside the DB
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)
        conn.execute("INSERT INTO attachments(ticket, name, store_path, sha256, size, added_at) VALUES (?,?,?,?,?,?) "
                     "ON CONFLICT(ticket, name) DO UPDATE SET store_path=excluded.store_path, sha256=excluded.sha256, "
                     "size=excluded.size, added_at=excluded.added_at",
                     (row["code"], name, dest.relative_to(ROOT).as_posix(), sha, len(raw), now))
        changes.append(f"{'updated' if ex else 'new'} attachment {name}")
    sj = tdir / "sync.json"
    if sj.is_file():
        state = sj.read_text(encoding="utf-8")
        ex = conn.execute("SELECT state FROM sync_state WHERE ticket=?", (row["code"],)).fetchone()
        if not ex or ex["state"] != state:
            conn.execute("INSERT INTO sync_state(ticket, state, updated_at) VALUES (?,?,?) "
                         "ON CONFLICT(ticket) DO UPDATE SET state=excluded.state, updated_at=excluded.updated_at",
                         (row["code"], state, now))
            changes.append("updated sync state")
    refresh_counts(conn)
    return changes


def cmd_sync_run(conn, a):
    """Run ticket-sync.py against a TEMPORARY copy of the ticket, then store the result in the DB."""
    row = need_migrated(conn, a.code)
    code = row["code"]
    if row["fake"]:
        sys.stderr.write(f"kdb: {code} is a FAKE ticket (local only): ClickUp is never read or written for it.\n")
        sys.exit(5)
    script = ROOT / ".agents" / "scripts" / "ticket-sync.py"
    stage = Path(tempfile.mkdtemp(prefix="aix-sync-"))
    try:
        (stage / ".agents" / "scripts").mkdir(parents=True)
        os.symlink(script, stage / ".agents" / "scripts" / "ticket-sync.py")
        for extra in ("clickup.json",):
            if (ROOT / ".agents" / extra).is_file():
                shutil.copy2(ROOT / ".agents" / extra, stage / ".agents" / extra)
        export_ticket(conn, code, stage / ".agents" / "tickets" / code, link=True)
        args = [x for x in a.args if x != "--"]
        if not args:
            sys.exit("kdb: sync-run needs a ticket-sync.py subcommand (pull|push|comment|all|status)")
        if len(args) < 2 or args[1].lower() != code.lower():
            args.insert(1, code)  # ticket-sync.py expects: <subcommand> <CODE> [flags]
        if args[0] in ("pull", "all") and "--no-analyze" not in args:
            args.append("--no-analyze")  # old images without a context are NOT pending; new ones are read from the output below
        # the script derives its ROOT from its own (symlink) location -> the temporary tree
        r = subprocess.run([sys.executable, str(stage / ".agents" / "scripts" / "ticket-sync.py"), *args], cwd=stage,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=dict(os.environ, AIX_ROOT=str(stage)))
        sys.stdout.write(r.stdout)
        with tx(conn):
            changes = ingest_dir(conn, code, stage / ".agents" / "tickets" / code, "ticket-sync " + " ".join(args))
        print("-- stored in the DB: " + ("; ".join(changes) if changes else "no changes"))
        sys.exit(r.returncode)
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def cmd_delete(conn, a):
    """Permanently remove a ticket record (documents, revisions, attachments, sync state). Backup first; --yes is required."""
    row = need_migrated(conn, a.code)
    code = row["code"]
    folder = TICKETS / ("closed" if row["location"] == "closed" else "") / code
    if (folder / "code").is_dir():
        sys.exit(f"kdb: {code} still has code worktrees ({folder / 'code'}); close it first (/ticket-close)")
    n = conn.execute("SELECT COUNT(*) c FROM docs WHERE ticket=?", (code,)).fetchone()["c"]
    if not a.yes:
        sys.exit(f"kdb: this would permanently delete {code} ({n} documents, with all revisions and attachments); re-run with --yes")
    try:
        maybe_backup(conn, force=True)
    except RuntimeError as exc:
        sys.exit(f"kdb: delete NOT started: {exc}")
    atts = conn.execute("SELECT store_path FROM attachments WHERE ticket=?", (code,)).fetchall()
    with tx(conn):
        conn.execute("DELETE FROM revisions WHERE doc_id IN (SELECT id FROM docs WHERE ticket=?)", (code,))
        conn.execute("DELETE FROM docs WHERE ticket=?", (code,))
        conn.execute("DELETE FROM attachments WHERE ticket=?", (code,))
        conn.execute("DELETE FROM sync_state WHERE ticket=?", (code,))
        conn.execute("DELETE FROM tickets WHERE code=?", (code,))
    for at in atts:
        att_path(at["store_path"]).unlink(missing_ok=True)
    if folder.is_dir() and not any(f for f in folder.rglob("*") if f.is_file() and f.name not in SKIP_FILES):
        shutil.rmtree(folder, ignore_errors=True)  # only legacy markers / empty dirs were left
    print(f"DELETED {code} ({n} documents). A backup was taken first (.agents/backups/).")


def cmd_close(conn, a):
    """Archive a migrated ticket: move its folder to tickets/closed/ and keep the DB paths in step (one unit)."""
    row = need_migrated(conn, a.code)
    code = row["code"]
    src, dst = TICKETS / code, TICKETS / "closed" / code
    if row["location"] == "closed" or not src.is_dir():
        sys.exit(f"kdb: {code} is already closed or has no open folder ({src})")
    if dst.exists():
        sys.exit(f"kdb: {dst} already exists; refusing to overwrite")
    maybe_backup(conn, force=True)
    dst.parent.mkdir(parents=True, exist_ok=True)
    old, new = f".agents/tickets/{code}/", f".agents/tickets/closed/{code}/"
    shutil.move(str(src), str(dst))
    try:
        with tx(conn):
            conn.execute("UPDATE tickets SET location='closed' WHERE code=?", (code,))
            conn.execute("UPDATE docs SET rel_path = ? || substr(rel_path, ?) WHERE ticket=? AND rel_path LIKE ?",
                         (new, len(old) + 1, code, old + "%"))
            conn.execute("UPDATE attachments SET store_path = ? || substr(store_path, ?) WHERE ticket=? AND store_path LIKE ?",
                         (new, len(old) + 1, code, old + "%"))
            for at in conn.execute("SELECT name, store_path FROM attachments WHERE ticket=?", (code,)).fetchall():
                if not att_path(at["store_path"]).is_file():
                    raise RuntimeError(f"attachment {at['name']} not found after the move")
    except Exception as exc:
        shutil.move(str(dst), str(src))  # roll the folder back: DB and disk stay consistent
        sys.exit(f"kdb: close of {code} ABORTED, folder restored: {exc}")
    print(f"CLOSED {code} (folder now at {new}, DB paths updated)")


def cmd_reopen(conn, a):
    """Recover a closed ticket: the inverse of `close` (folder back to tickets/, DB paths in step, one unit)."""
    row = need_migrated(conn, a.code)
    code = row["code"]
    if row["location"] != "closed":
        sys.exit(f"kdb: {code} is not closed")
    src, dst = TICKETS / "closed" / code, TICKETS / code
    if dst.exists():
        sys.exit(f"kdb: {dst} already exists; refusing to overwrite")
    maybe_backup(conn, force=True)
    moved = src.is_dir()
    dst.parent.mkdir(parents=True, exist_ok=True)
    if moved:
        shutil.move(str(src), str(dst))
    else:
        dst.mkdir()  # e.g. a ticket that came from an import: the record had no folder here
    old, new = f".agents/tickets/closed/{code}/", f".agents/tickets/{code}/"
    try:
        with tx(conn):
            conn.execute("UPDATE tickets SET location='open' WHERE code=?", (code,))
            conn.execute("UPDATE docs SET rel_path = ? || substr(rel_path, ?) WHERE ticket=? AND rel_path LIKE ?",
                         (new, len(old) + 1, code, old + "%"))
            conn.execute("UPDATE attachments SET store_path = ? || substr(store_path, ?) WHERE ticket=? AND store_path LIKE ?",
                         (new, len(old) + 1, code, old + "%"))
            if moved:
                for at in conn.execute("SELECT name, store_path FROM attachments WHERE ticket=?", (code,)).fetchall():
                    if not att_path(at["store_path"]).is_file():
                        raise RuntimeError(f"attachment {at['name']} not found after the move")
    except Exception as exc:
        if moved:
            shutil.move(str(dst), str(src))
        else:
            shutil.rmtree(dst, ignore_errors=True)
        sys.exit(f"kdb: reopen of {code} ABORTED, folder restored: {exc}")
    print(f"REOPENED {code} (folder now at {new}, DB paths updated)")


# ------------------------------------------------------------------ create / state / fake-check

def cmd_state(conn, a):
    row = ticket_row(conn, a.code)
    print("none" if not row or not row["migrated_at"] else row["location"] + (" fake" if row["fake"] else ""))


def clickup_has(code):
    """True/False when ClickUp answers for the task `code`; None when it cannot be asked."""
    exe = shutil.which("clickup-cli")
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "task", "get", code, "--custom-task-id", "--output", "json"], capture_output=True,
                           text=True, timeout=45)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return True if r.returncode == 0 and r.stdout.lstrip().startswith("[") else False


def fake_code_problem(conn, code):
    """None when `code` may name a fake ticket; otherwise why not. A fake ticket must never share a code with a real one,
    neither in the DB nor in ClickUp (even a ticket we have not created locally yet)."""
    if not CODE_RE.match(code):
        return f"'{code}' is not a ticket code (expected e.g. DEV-002)"
    row = ticket_row(conn, code)
    if row:
        return None if row["fake"] else f"{code} is a real ticket in the DB"
    if clickup_has(code):
        return f"{code} is a real ClickUp ticket"
    # ClickUp answers an unknown id with the same auth-looking error as a real auth failure: prove that the CLI works
    # by reading a ticket we know is real, otherwise "not found" cannot be told from "could not ask".
    for r in conn.execute("SELECT code FROM tickets WHERE type='ticket' AND fake=0 ORDER BY migrated_at DESC LIMIT 3"):
        if clickup_has(r["code"]):
            return None
    return "ClickUp cannot be reached or is not authorized (run clickup-cli setup), so it cannot be verified that this is not a real ticket"


def cmd_fake_check(conn, a):
    why = fake_code_problem(conn, a.code.upper())
    if why:
        sys.stderr.write(f"kdb: {why}. A fake ticket needs a code that is not real.\n")
        sys.exit(3)
    print(f"OK {a.code.upper()} may be a fake ticket")


def cmd_create(conn, a):
    code = a.code.upper()
    if not CODE_RE.match(code):
        sys.exit(f"kdb: '{a.code}' is not a ticket code")
    if ticket_row(conn, code):
        sys.stderr.write(f"kdb: {code} already exists.\n")
        sys.exit(3)
    typ = a.type or "ticket"
    if a.fake:
        if typ != "ticket":
            sys.exit("kdb: only tickets can be fake")
        why = fake_code_problem(conn, code)
        if why:
            sys.stderr.write(f"kdb: {why}. A fake ticket needs a code that is not real.\n")
            sys.exit(3)
    if a.file:
        text = Path(a.file).read_bytes().decode("utf-8")
    elif typ == "release":
        d = code.split("-", 1)[1]
        day = f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else d
        text = (f"# Release {day}\n\n## Fields\n\n- **Code:** {code}\n- **Status:** release\n\n## Summary\n\n"
                f"Release dev → production {day}\n\n## Work log\n")
    else:
        text = (f"# Ticket: {code}\n\n## Fields\n\n- **Code:** {code}\n- **Status:** `to do`\n"
                f"- **Ticket link:** " + ("N/A (fake, local-only — never sync)" if a.fake else f"https://app.clickup.com/t/9015896416/{code}") +
                "\n\n## Summary\n\n\n## Work log\n")
    maybe_backup(conn, force=True)
    now = now_iso()
    f = parse_ticket_fields(text)
    with tx(conn):
        conn.execute("INSERT INTO tickets(code, location, title, status, points, estimate, link, type, fake, migrated_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (code, "open", f.get("title"), f.get("status"), f.get("points"), f.get("estimate"), f.get("link"),
                      typ, 1 if a.fake else 0, now))
        insert_db_doc(conn, code, "ticket.md", "open", text.encode("utf-8"), now, "create", "created" + (" (fake)" if a.fake else ""))
        refresh_counts(conn)
    (TICKETS / code).mkdir(parents=True, exist_ok=True)  # holds the worktrees and the attachment files
    print(f"CREATED {code}{' (fake)' if a.fake else ''}")


# ------------------------------------------------------------------ general knowledge (sources + digests)

def _vtt_text(raw):
    """WebVTT (a Teams transcript) -> `[HH:MM:SS] Speaker: text` lines."""
    out, t0, speaker, buf = [], None, None, []

    def flush():
        if t0 is not None and buf:
            out.append(f"[{t0}] " + (f"{speaker}: " if speaker else "") + " ".join(buf))
    for ln in raw.splitlines():
        ln = ln.strip()
        m = re.match(r"^(?:(\d+):)?(\d{2}):(\d{2})[.,]\d{3}\s*-->", ln)
        if m:
            flush()
            t0, speaker, buf = f"{int(m.group(1) or 0):02d}:{m.group(2)}:{m.group(3)}", None, []
            continue
        if not ln or ln.upper().startswith(("WEBVTT", "NOTE")) or (t0 is None):
            continue
        v = re.match(r"^<v\s+([^>]+)>(.*?)(?:</v>)?$", ln)
        if v:
            speaker, ln = v.group(1).strip(), v.group(2)
        ln = re.sub(r"<[^>]+>", "", ln).strip()
        if ln:
            buf.append(ln)
    flush()
    return "\n".join(out)


def extract_text(path):
    """Plain text of a source file. Raises ValueError with a message the caller shows as it is."""
    import html
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"{path} is not a file")
    ext = p.suffix.lower()
    if ext == ".pdf":
        exe = shutil.which("pdftotext")
        if not exe:
            raise ValueError("no PDF text extractor on this machine (pdftotext / poppler-utils). Read the PDF pages with the "
                             "Read tool instead and pass the text with --stdin")
        r = subprocess.run([exe, "-layout", str(p), "-"], capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise ValueError(f"pdftotext failed: {r.stderr.strip()[:200]}")
        return r.stdout
    if ext == ".docx":
        try:
            with zipfile.ZipFile(p) as z:
                xml = z.read("word/document.xml").decode("utf-8")
        except (KeyError, zipfile.BadZipFile) as exc:
            raise ValueError(f"{p.name} is not a readable .docx ({exc})")
        paras = []
        for para in xml.split("</w:p>"):
            para = re.sub(r"<w:tab\s*/>", "\t", para)
            para = re.sub(r"<w:br\s*/>", "\n", para)
            txt = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>|(\t|\n)", para) and
                          [a or b for a, b in re.findall(r"<w:t[^>]*>([^<]*)</w:t>|(\t|\n)", para)])
            if txt.strip():
                paras.append(html.unescape(txt))
        return "\n".join(paras)
    try:
        raw = p.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{p.name} is not UTF-8 text, .docx or .pdf")
    return _vtt_text(raw) if ext == ".vtt" else raw


def cmd_extract_text(conn, a):
    try:
        sys.stdout.write(extract_text(a.file).rstrip("\n") + "\n")
    except ValueError as exc:
        sys.exit(f"kdb: {exc}")


def cmd_knowledge_add(conn, a):
    if bool(a.file) == bool(a.stdin):
        sys.exit("kdb: give the source with exactly one of --file or --stdin")
    try:
        text = extract_text(a.file) if a.file else sys.stdin.buffer.read().decode("utf-8")
    except (ValueError, UnicodeDecodeError) as exc:
        sys.exit(f"kdb: {exc}")
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        sys.exit("kdb: the source is empty")
    if len(text) > MAX_SOURCE_CHARS:
        sys.exit(f"kdb: the source has {len(text)} characters (limit {MAX_SOURCE_CHARS}); split it")
    date = a.date or time.strftime("%Y-%m-%d")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        sys.exit("kdb: --date must be YYYY-MM-DD")
    code = "KN-" + sha_bytes(text.encode("utf-8"))[:8]
    if ticket_row(conn, code):
        sys.stderr.write(f"kdb: this exact source is already stored as {code}.\n")
        print(f"EXISTS {code}")
        sys.exit(3)
    body = (f"# {a.title}\n\n- **Kind:** {a.kind}\n- **Date:** {date}\n- **Origin:** {a.origin or 'N/A'}\n\n"
            f"## Source text\n\n{text}\n")
    maybe_backup(conn, force=True)
    now = now_iso()
    with tx(conn):
        conn.execute("INSERT INTO tickets(code, location, title, status, link, type, fake, migrated_at) VALUES (?,?,?,?,?,'knowledge',0,?)",
                     (code, "open", f"{date} · {a.title}", a.kind, a.origin, now))
        insert_db_doc(conn, code, "source.md", "open", body.encode("utf-8"), now, "knowledge-add", f"{a.kind} source added")
        refresh_counts(conn)
    print(f"ADDED {code} ({a.kind}, {date}, {len(text)} characters). Next: write its digest with `put {code} digest.md`.")


STOP = set("""about above after again against also because been before being below between both could does doing down during each
either else every from further have having here hers into itself just like made make many might more most much must myself
need never none only other ought over same should since some such than that their theirs them then there these they this
those through under until upon very want well were what when where which while will with within without would your
ticket tickets change changes current behavior expected result results issue issues need needs should must user users
add added adding update updated updating fix fixed support using used use uses new existing instead already""".split())


def _stem(w):
    w = w.lower()
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


def _words(text):
    return [_stem(w) for w in re.findall(r"[A-Za-z][A-Za-z\-]{3,}", text) if w.lower() not in STOP]


def ticket_summary(body, n):
    m = re.search(r"^## Summary\s*\n(.*?)(?=^## |\Z)", body or "", re.S | re.M)
    txt = m.group(1) if m else ""
    txt = re.sub(r"!\[[^\]]*\]\([^)]*\)|\\\[[^\]]*\]|[*_`>#]|\s+", lambda x: " " if x.group(0).isspace() or x.group(0) in "*_`>#" else "", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    return re.sub(r"^(Background|Context|Description|Goal|Overview)\s+", "", txt)[:n]


def ticket_title(row, doc):
    """The real title is the first line of ticket.md (`# Ticket: <title>`); the `tickets.title` column can hold a later heading."""
    m = re.match(r"#\s*Ticket:\s*(.+)", (doc["body"] if doc else "").lstrip())
    t = (m.group(1).strip() if m else (row["title"] or "")).strip()
    if not t or t.upper() == row["code"].upper() or t in ("Background", "Context"):  # no real title: use what the ticket says
        t = ticket_summary(doc["body"] if doc else "", 100) or row["code"]
    return t


def cmd_catalog(conn, a):
    """Every real ticket in this DB, one block each: what it does, so a call topic can be matched to it by meaning."""
    q = "SELECT * FROM tickets WHERE type='ticket' AND fake=0 AND migrated_at IS NOT NULL"
    if a.location != "all":
        q += " AND location=?"
    rows = conn.execute(q + " ORDER BY location DESC, code", (() if a.location == "all" else (a.location,))).fetchall()
    for r in rows:
        d = doc_row(conn, r["code"], "ticket.md")
        n = 400 if r["location"] == "open" else 160
        print(f"{r['code']} | {r['location']} | {r['status'] or '?'} | {ticket_title(r, d)}")
        sm = ticket_summary(d["body"] if d else "", n)
        if sm:
            print(f"    {sm}")
    print(f"-- {len(rows)} ticket(s). Tickets in this DB are the user's own (open = being worked, closed = done by them).")


def _sections(text):
    """Split a digest into (heading, body lines) blocks at every markdown heading."""
    out, head, buf = [], "", []
    for ln in text.splitlines():
        if ln.startswith("#"):
            if buf:
                out.append((head, buf))
            head, buf = ln.lstrip("# ").strip(), []
        else:
            buf.append(ln)
    if buf:
        out.append((head, buf))
    return out


def cmd_mentions(conn, a):
    code = a.code.upper()
    if not CODE_RE.match(code):
        sys.exit(f"kdb: '{a.code}' is not a ticket code")
    pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(code) + r"(?![0-9])", re.I)
    trow = ticket_row(conn, code)
    tdoc = doc_row(conn, code, "ticket.md") if trow else None
    title = ticket_title(trow, tdoc) if trow else ""
    summ = ticket_summary(tdoc["body"] if tdoc else "", 1800)
    tw = set(_words(title))
    freq = Counter(_words(summ))
    sw = {w for w, _ in freq.most_common(14)} - tw
    explicit, fuzzy, nodigest = [], [], 0
    for t in conn.execute("SELECT code, title, status FROM tickets WHERE type='knowledge' ORDER BY title DESC").fetchall():
        dg = doc_row(conn, t["code"], "digest.md")
        if not dg:
            nodigest += 1
            continue
        for head, lines in _sections(dg["body"]):
            body = "\n".join(lines)
            hit = [ln.strip() for ln in lines if pat.search(ln)]
            if hit or pat.search(head):
                explicit.append((t, head, hit or [head]))
                continue
            if not trow:
                continue
            ws = set(_words(head + " " + body))
            tm, sm = sorted(tw & ws), sorted(sw & ws)
            score = 2 * len(tm) + len(sm)
            if tm and score >= 4 or len(tm) >= 2 or len(sm) >= 4:
                fuzzy.append((score, t, head, tm + sm, [ln.strip() for ln in lines if ln.strip()][:2]))
    for t, head, hit in explicit:
        print(f"{t['code']}  {t['title']}")
        for h in hit[:4]:
            print(f"  [{head}] {h}")
    if fuzzy:
        fuzzy.sort(key=lambda x: -x[0])
        print(f"-- possible (matched by what the ticket is about, NOT by code — verify before relying on them):")
        for score, t, head, terms, ln in fuzzy[:6]:
            print(f"{t['code']}  {t['title']}\n  [{head}] words: {', '.join(terms)}" + (f"\n  {ln[0][:160]}" if ln else ""))
    if not explicit and not fuzzy:
        print(f"no stored knowledge mentions {code}")
    else:
        print(f"-- {len(explicit)} linked section(s), {min(len(fuzzy), 6)} possible. Confirm a possible one with "
              f"`kdb.py knowledge-link <KN-code> {code} --evidence \"...\"` so it stays linked.")
    if nodigest:
        print(f"-- {nodigest} source(s) have no digest yet (not searched).")


def cmd_knowledge_index(conn, a):
    """Compact overview of the stored sources so the AGENT can decide which ones to read (it judges relevance, not this script)."""
    rows = conn.execute("SELECT code, title, status, link FROM tickets WHERE type='knowledge' ORDER BY title DESC").fetchall()
    if a.since is not None:
        cut = time.strftime("%Y-%m-%d", time.localtime(time.time() - a.since * 86400))
        rows = [r for r in rows if (r["title"] or "")[:10] >= cut]
    total = len(rows)
    for r in rows[: a.limit]:
        dg = doc_row(conn, r["code"], "digest.md")
        print(f"{r['code']} | {r['status']} | {r['title']}" + (f" | {r['link']}" if r["link"] else ""))
        if not dg:
            print("    (no digest yet)")
            continue
        secs = _sections(dg["body"])
        summ = next((" ".join(x.strip() for x in ls if x.strip()) for h, ls in secs if h.lower() == "summary"), "")
        topics = [h for h, _ in secs if h and h.lower() not in ("summary", "topics", "decisions", "action items", "people and roles",
                                                               "open questions", "ticket links added later")][1:]
        codes = sorted(set(re.findall(r"(?<![A-Za-z0-9])[A-Z][A-Z0-9]{1,9}-[0-9]+(?![0-9])", dg["body"])))
        if summ:
            print(f"    {summ[:300]}")
        if topics:
            print("    topics: " + "; ".join(t[:60] for t in topics[:14]))
        if codes:
            print("    tickets: " + ", ".join(codes[:15]))
    print(f"-- {min(total, a.limit)} of {total} source(s). Read one: kdb.py get <KN-code> digest.md (or source.md for the raw text)." )


def cmd_knowledge_link(conn, a):
    kn, code = a.kn, a.code.upper()
    r = ticket_row(conn, kn)
    if not r or r["type"] != "knowledge":
        sys.exit(f"kdb: {kn} is not a general-knowledge record")
    if not CODE_RE.match(code):
        sys.exit(f"kdb: '{a.code}' is not a ticket code")
    dg = doc_row(conn, r["code"], "digest.md")
    if not dg:
        sys.exit(f"kdb: {kn} has no digest.md yet")
    text = dg["body"].rstrip("\n")
    line = f"- {code} — {a.evidence.strip()} (linked {time.strftime('%Y-%m-%d')})"
    if line.split(" (linked")[0] in text:
        print(f"unchanged {kn}: already linked to {code}")
        return
    head = "## Ticket links added later"
    text = (text + "\n" + line if head in text else text + f"\n\n{head}\n\n{line}") + "\n"
    maybe_backup(conn, force=True)
    with tx(conn):
        res, rev = put_doc(conn, r["code"], "digest.md", text, "knowledge-link", f"linked to {code}")
    print(f"{res} {kn}/digest.md rev {rev}: linked to {code}")


# ------------------------------------------------------------------ transfer ZIP (export-zip / import-zip)

class _DryRun(Exception):
    pass


def safe_rel(name):
    """A relative, forward-slash path with no `..` (names come from a ZIP we did not write: never trust them)."""
    return bool(name) and "\\" not in name and not name.startswith("/") and not re.match(r"^[A-Za-z]:", name) \
        and ".." not in Path(name).parts


def cmd_export_zip(conn, a):
    """Pack tickets for another developer / machine: documents with ALL revisions, sync state and attachment files."""
    if a.knowledge_only and a.codes:
        sys.exit("kdb: --knowledge-only takes no codes (name a knowledge record by its KN- code without the flag)")
    rows = []
    if a.codes:
        rows = [need_migrated(conn, c) for c in a.codes]
        fakes = [r["code"] for r in rows if r["fake"]]
        if fakes and not a.include_fake:
            sys.exit(f"kdb: {', '.join(fakes)} is a fake ticket (local only); add --include-fake to export it")
    elif not a.knowledge_only:  # no codes = every ticket
        q = "SELECT * FROM tickets WHERE type='ticket' AND migrated_at IS NOT NULL"
        if not a.include_fake:
            q += " AND fake=0"
        if a.location:
            q += " AND location=?"
        rows = conn.execute(q + " ORDER BY code", ((a.location,) if a.location else ())).fetchall()
    if a.include_knowledge or a.knowledge_only:
        have = {r["code"] for r in rows}
        rows += [r for r in conn.execute("SELECT * FROM tickets WHERE type='knowledge' AND migrated_at IS NOT NULL ORDER BY code")
                 if r["code"] not in have]
    if not rows:
        sys.exit("kdb: nothing to export")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = Path(a.to) if a.to else TRANSFER_DIR / (f"aix-{rows[0]['code']}-{stamp}.zip" if len(rows) == 1 else
                                          f"aix-knowledge-{stamp}.zip" if all(r["type"] == "knowledge" for r in rows) else f"aix-tickets-{stamp}.zip")
    out.parent.mkdir(parents=True, exist_ok=True)
    if not a.to:
        os.chmod(out.parent, 0o700)
    manifest = {"format": ZIP_FORMAT, "version": 1, "created_at": now_iso(), "tickets": []}
    missing = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for row in rows:
            code = row["code"]
            docs = []
            for d in conn.execute("SELECT id, name FROM docs WHERE ticket=? ORDER BY name", (code,)).fetchall():
                revs = [dict(r) for r in conn.execute(
                    "SELECT rev, body, created_at, author, note FROM revisions WHERE doc_id=? ORDER BY rev", (d["id"],))]
                if a.no_raw and row["type"] == "knowledge" and d["name"] == "source.md":
                    continue  # digest only: the raw text (what people said) stays on this machine
                docs.append({"name": d["name"], "revisions": revs})
            atts = []
            for at in conn.execute("SELECT name, store_path, sha256, size FROM attachments WHERE ticket=? ORDER BY name", (code,)).fetchall():
                src = att_path(at["store_path"])
                if not src.is_file():
                    missing.append(f"{code}/{at['name']}")
                    continue
                z.write(src, f"tickets/{code}/files/{at['name']}")
                atts.append({"name": at["name"], "sha256": at["sha256"] or sha_file(src), "size": at["size"]})
            ss = conn.execute("SELECT state FROM sync_state WHERE ticket=?", (code,)).fetchone()
            meta = {k: row[k] for k in ("code", "location", "title", "status", "points", "estimate", "link", "type", "fake")}
            z.writestr(f"tickets/{code}/ticket.json", json.dumps(
                {"ticket": meta, "docs": docs, "attachments": atts, "sync_state": ss["state"] if ss else None},
                ensure_ascii=False))
            manifest["tickets"].append({"code": code, "type": row["type"], "location": row["location"], "title": row["title"],
                                        "documents": len(docs), "attachments": len(atts)})
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    os.chmod(out, 0o600)
    print(f"EXPORTED {len(rows)} record(s) -> {out} ({out.stat().st_size / 1e6:.1f} MB)")
    for t in manifest["tickets"]:
        print(f"  {t['code']:<11} {t['type']:<9} {t['location']:<6} docs={t['documents']} attachments={t['attachments']}")
    if missing:
        print("WARNING: attachment files missing on disk (not in the ZIP): " + ", ".join(missing))


def _revision_rows(conn, doc_id):
    return conn.execute("SELECT rev, sha256 FROM revisions WHERE doc_id=? ORDER BY rev", (doc_id,)).fetchall()


def _add_revisions(conn, d, revs, name):
    """Append incoming revisions (keeping their author/date/note) after the document's last one and make the last current."""
    rev = d["rev"]
    for r in revs:
        rev += 1
        raw = r["body"].encode("utf-8")
        conn.execute("INSERT INTO revisions(doc_id, rev, body, sha256, created_at, author, note) VALUES (?,?,?,?,?,?,?)",
                     (d["id"], rev, r["body"], sha_bytes(raw), r.get("created_at") or now_iso(), r.get("author"), r.get("note")))
    last = revs[-1]["body"]
    raw = last.encode("utf-8")
    conn.execute("UPDATE docs SET body=?, title=?, size=?, mtime=?, sha256=?, rev=?, indexed_at=? WHERE id=?",
                 (scrub(last)[0], doc_title(last, name), len(raw), time.time(), sha_bytes(raw), rev, now_iso(), d["id"]))
    return rev


COMMIT_LINE = re.compile(r"^- ([0-9a-f]{7,40})\b")


def merge_commit_index(local, incoming):
    """UNION of two `commits.md` bodies (`### <repo>` sections of `- <sha> — <subject>` lines): which commits belong to
    the ticket is knowledge, so a diverged index must never lose one side's commits. Local order is kept; commits only the
    incoming side has are added at the end of their repo section (same short/long SHA = same commit). Returns the merged
    text and how many commits were added."""
    def parse(text):
        secs, cur = [["", []]], 0
        for ln in text.splitlines():
            if ln.startswith("### "):
                secs.append([ln, []])
            else:
                secs[-1][1].append(ln)
        return secs
    merged, added = parse(local), 0
    for head, lines in parse(incoming):
        sec = next((m for m in merged if m[0] == head), None)
        have = [COMMIT_LINE.match(x).group(1) for x in (sec[1] if sec else []) if COMMIT_LINE.match(x)]
        new = []
        for ln in lines:
            m = COMMIT_LINE.match(ln)
            if m and not any(h.startswith(m.group(1)) or m.group(1).startswith(h) for h in have):
                new.append(ln)
                have.append(m.group(1))
        if not new:
            continue
        if sec is None:
            sec = [head, []]
            merged.append(sec)
        body = [x for x in sec[1] if x.strip() != "- No commits"]
        while body and not body[-1].strip():
            body.pop()
        sec[1] = body + new + [""]
        added += len(new)
    out = []
    for head, lines in merged:
        out += ([head] if head else []) + lines
    return "\n".join(out).rstrip("\n") + "\n", added


def merge_ticket(conn, zf, data, dry):
    meta = data["ticket"]
    code = meta["code"]
    typ = meta.get("type", "ticket")
    if not ((typ == "ticket" and CODE_RE.match(code)) or (typ == "knowledge" and KN_RE.match(code))):
        return [f"SKIPPED {code!r}: not a ticket or knowledge code"]
    out = []
    now = now_iso()
    names = set(zf.namelist())
    try:
        with tx(conn):
            row = ticket_row(conn, code)
            if not row:
                loc = meta.get("location") if meta.get("location") in ("open", "closed") else "closed"
                conn.execute("INSERT INTO tickets(code, location, title, status, points, estimate, link, type, fake, migrated_at) "
                             "VALUES (?,?,?,?,?,?,?,?,?,?)",
                             (code, loc, meta.get("title"), meta.get("status"), meta.get("points"), meta.get("estimate"),
                              meta.get("link"), typ, 1 if meta.get("fake") else 0, now))
                row = ticket_row(conn, code)
                out.append(f"NEW {'knowledge' if typ == 'knowledge' else 'ticket'} {code} ({loc})")
            elif bool(row["fake"]) != bool(meta.get("fake")):
                raise RuntimeError(f"{code} is {'fake' if meta.get('fake') else 'real'} in the ZIP but {'fake' if row['fake'] else 'real'} here: refusing to merge them")
            if row["type"] != typ:
                raise RuntimeError(f"{code} is a {typ} in the ZIP but a {row['type']} here")
            code = row["code"]
            loc = row["location"]
            base = ".agents/tickets/" + ("closed/" if loc == "closed" else "")
            ticket_md_changed = False
            for d in data["docs"]:
                name, revs = d["name"], sorted(d["revisions"], key=lambda r: r["rev"])
                if not valid_name(name) or not revs:
                    out.append(f"SKIPPED document {name!r}")
                    continue
                inc = [sha_bytes(r["body"].encode("utf-8")) for r in revs]
                local = doc_row(conn, code, name)
                if not local:
                    first = revs[0]
                    cur = conn.execute(
                        "INSERT INTO docs(ticket, kind, rel_path, name, doc_date, title, body, size, mtime, sha256, source, rev, indexed_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,'db',0,?)",
                        (code, classify(name), f"{base}{code}/{name}", name,
                         (DATE_RE.match(Path(name).name).group(1) if DATE_RE.match(Path(name).name) else None),
                         doc_title(first["body"], name), "", 0, time.time(), "", now))
                    _add_revisions(conn, {"id": cur.lastrowid, "rev": 0}, revs, name)
                    out.append(f"new {name} ({len(revs)} revision(s))")
                    ticket_md_changed |= name == "ticket.md"
                    continue
                have = [r["sha256"] for r in _revision_rows(conn, local["id"])]
                if inc[-1] == have[-1] or inc[-1] in have:
                    continue  # identical, or the local copy is already ahead
                if have[-1] in inc:  # the incoming history continues ours: append what we do not have
                    k = len(inc) - 1 - inc[::-1].index(have[-1])
                    _add_revisions(conn, local, revs[k + 1:], name)
                    out.append(f"updated {name} (+{len(revs) - k - 1} revision(s))")
                    ticket_md_changed |= name == "ticket.md"
                    continue
                if name == "commits.md":  # the commit index is knowledge of which commits are the ticket's: union, never a conflict
                    text, n_added = merge_commit_index(local["body"], revs[-1]["body"])
                    if n_added:
                        _add_revisions(conn, local, [{"body": text, "created_at": now, "author": "import",
                                                      "note": "commit index merged from an imported ZIP"}], name)
                        out.append(f"merged {name} (+{n_added} commit(s) from the ZIP)")
                    continue
                # diverged: keep ours as the current text and store theirs next to it, so nothing is lost
                if conn.execute("SELECT 1 FROM docs WHERE ticket=? AND name LIKE 'conflicts/%' AND sha256=?", (code, inc[-1])).fetchone():
                    continue
                cname = f"conflicts/{time.strftime('%Y%m%d-%H%M%S')}/{name}"
                raw = revs[-1]["body"].encode("utf-8")
                insert_db_doc(conn, code, cname, loc, raw, now, "import", f"imported version of {name} that diverged from the local one")
                out.append(f"CONFLICT {name}: kept the local text; the imported one is stored as {cname}")
            if ticket_md_changed and typ == "ticket":
                f = parse_ticket_fields(doc_row(conn, code, "ticket.md")["body"])
                conn.execute("UPDATE tickets SET title=?, status=?, points=?, estimate=?, link=? WHERE code=?",
                             (f.get("title"), f.get("status"), f.get("points"), f.get("estimate"), f.get("link"), code))
            if data.get("sync_state") and not conn.execute("SELECT 1 FROM sync_state WHERE ticket=?", (code,)).fetchone():
                conn.execute("INSERT INTO sync_state(ticket, state, updated_at) VALUES (?,?,?)", (code, data["sync_state"], now))
                out.append("sync state taken from the ZIP")
            tdir = TICKETS / ("closed" if loc == "closed" else "") / code
            for at in data["attachments"]:
                name = at["name"]
                zname = f"tickets/{code}/files/{name}" if f"tickets/{code}/files/{name}" in names else f"tickets/{meta['code']}/files/{name}"
                if not safe_rel(name) or zname not in names:
                    out.append(f"SKIPPED attachment {name!r}")
                    continue
                if zf.getinfo(zname).file_size > MAX_ZIP_FILE:
                    out.append(f"SKIPPED attachment {name} (too large)")
                    continue
                raw = zf.read(zname)
                sha = sha_bytes(raw)
                if at.get("sha256") and at["sha256"] != sha:
                    out.append(f"SKIPPED attachment {name} (checksum mismatch: the ZIP is damaged)")
                    continue
                ex = conn.execute("SELECT sha256 FROM attachments WHERE ticket=? AND name=?", (code, name)).fetchone()
                final = name
                if ex and ex["sha256"] != sha:  # same name, different file: keep both
                    p_ = Path(name)
                    final = p_.with_name(f"{p_.stem}.imported-{sha[:8]}{p_.suffix}").as_posix()
                    if conn.execute("SELECT 1 FROM attachments WHERE ticket=? AND name=?", (code, final)).fetchone():
                        continue
                dest = tdir / final
                if ex and ex["sha256"] == sha and dest.is_file():
                    continue
                if not dry:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(raw)
                conn.execute("INSERT INTO attachments(ticket, name, store_path, sha256, size, added_at) VALUES (?,?,?,?,?,?) "
                             "ON CONFLICT(ticket, name) DO UPDATE SET store_path=excluded.store_path, sha256=excluded.sha256, "
                             "size=excluded.size, added_at=excluded.added_at",
                             (code, final, f"{base}{code}/{final}", sha, len(raw), now))
                out.append(f"{'updated' if ex and final == name else 'new'} attachment {final}")
            refresh_counts(conn)
            if dry:
                raise _DryRun()
    except _DryRun:
        pass
    return out


def print_import_inventory(conn, zf, manifest, items, path):
    """Read-only preview of a transfer ZIP as markdown: what it holds and what importing would change. Writes nothing."""
    size = Path(path).stat().st_size
    print(f"ZIP: {Path(path).name} ({size / 1e6:.1f} MB), created {manifest.get('created_at', '?')}, {len(items)} ticket(s)\n")
    print("| Ticket | Title | Kind | Documents | Attachments | Here today | What the import does |")
    print("|---|---|---|---|---|---|---|")
    totals = Counter()
    for t in items:
        code = t["code"]
        try:
            data = json.loads(zf.read(f"tickets/{code}/ticket.json"))
            lines = merge_ticket(conn, zf, data, True)
        except Exception as exc:
            print(f"| {code} | {t.get('title') or ''} | | | | | FAILED, would import nothing: {exc} |")
            totals["failed"] += 1
            continue
        kinds = Counter(classify(d["name"]) for d in data["docs"])
        revs = sum(len(d["revisions"]) for d in data["docs"])
        docs = (", ".join(f"{n} {k}" for k, n in sorted(kinds.items())) or "none") if len(items) <= 5 else f"{sum(kinds.values())}"
        atts = data["attachments"]
        asz = sum(at.get("size") or 0 for at in atts)
        att = f"{len(atts)} ({asz / 1e6:.1f} MB)" if atts else "none"
        row = ticket_row(conn, code)
        here = f"{row['location']}{', fake' if row['fake'] else ''}" if row else "not here"
        c = Counter()
        for ln in lines:
            if ln.startswith("NEW ticket") or ln.startswith("NEW knowledge"):
                c["new ticket" if ln.startswith("NEW ticket") else "new knowledge"] += 1
            elif ln.startswith("new attachment") or ln.startswith("updated attachment"):
                c["attachments"] += 1
            elif ln.startswith("new "):
                c["new docs"] += 1
            elif ln.startswith("updated ") or ln.startswith("merged "):
                c["updated docs"] += 1
            elif ln.startswith("CONFLICT"):
                c["CONFLICTS"] += 1
            elif ln.startswith("SKIPPED"):
                c["skipped"] += 1
        totals.update(c)
        eff = ", ".join(f"{n} {k}" for k, n in c.items()) or "already up to date"
        kind = "knowledge" if data["ticket"].get("type") == "knowledge" else ("fake" if data["ticket"].get("fake") else "real")
        print(f"| {code} | {(t.get('title') or '')[:60]} | {kind} | {docs} ({revs} revisions) | {att} | {here} | {eff} |")
    print("\nTotals: " + (", ".join(f"{n} {k}" for k, n in totals.items()) or "nothing to change") + ". Nothing was written.")


def cmd_import_zip(conn, a):
    """MERGE a transfer ZIP into the DB. Never replaces anything: new tickets/documents are added, a document whose
    history continues the local one gets the new revisions, a local copy that is already ahead is kept, and a diverged
    one keeps the local text while the imported version is stored as `conflicts/<time>/<name>`. Same result whether the
    ZIP holds one ticket or a hundred."""
    try:
        zf = zipfile.ZipFile(a.file)
        manifest = json.loads(zf.read("manifest.json"))
    except (OSError, KeyError, zipfile.BadZipFile, ValueError) as exc:
        sys.exit(f"kdb: {a.file} is not a readable transfer ZIP ({exc})")
    if manifest.get("format") != ZIP_FORMAT or manifest.get("version") != 1:
        sys.exit("kdb: the ZIP is not an AIX ticket transfer (format/version not recognised)")
    items = manifest["tickets"]
    if a.list:
        for t in items:
            print(f"{t['code']:<11} {t.get('type', 'ticket'):<9} {t['location']:<6} docs={t['documents']} attachments={t['attachments']}  {t.get('title') or ''}")
        return
    want = {c.upper() for c in a.ticket} if a.ticket else None
    items = [t for t in items if want is None or t["code"].upper() in want]
    if not items:
        sys.exit("kdb: none of the requested tickets is in the ZIP")
    if a.inventory:
        print_import_inventory(conn, zf, manifest, items, a.file)
        return
    if not a.dry_run:
        try:
            maybe_backup(conn, force=True)  # the merge is additive, but a restore point costs nothing
        except RuntimeError as exc:
            sys.exit(f"kdb: import NOT started: {exc}")
    for t in items:
        try:
            data = json.loads(zf.read(f"tickets/{t['code']}/ticket.json"))
            lines = merge_ticket(conn, zf, data, a.dry_run)
        except Exception as exc:  # one ticket failing must not hide the others; its own changes were rolled back
            print(f"{t['code']}: FAILED, nothing of it was imported: {exc}")
            continue
        print(f"{t['code']}: " + (f"{len(lines)} change(s)" if lines else "already up to date") + (" (dry run, nothing written)" if a.dry_run else ""))
        for ln in lines:
            print("  " + ln)


# ------------------------------------------------------------------ health: doctor / restore

def run_doctor(conn, quick=False):
    problems, warnings = [], []
    chk = [r[0] for r in conn.execute("PRAGMA quick_check" if quick else "PRAGMA integrity_check").fetchall()]
    if chk != ["ok"]:
        problems.append("SQLite integrity check failed: " + "; ".join(chk[:3]))
    if not quick:
        for t in ("docs_fts", "docs_tri"):
            try:  # rank=1: also compare the index against the content table (external-content FTS5)
                conn.execute(f"INSERT INTO {t}({t}, rank) VALUES('integrity-check', 1)")
            except sqlite3.DatabaseError as exc:
                problems.append(f"search index {t} is inconsistent ({exc}); it can be rebuilt (`doctor --rebuild-index`)")
    for d in conn.execute("SELECT d.id, d.ticket, d.name, d.rev, d.sha256, "
                          "(SELECT COUNT(*) FROM revisions r WHERE r.doc_id=d.id) n, "
                          "(SELECT MAX(rev) FROM revisions r WHERE r.doc_id=d.id) mx, "
                          "(SELECT sha256 FROM revisions r WHERE r.doc_id=d.id ORDER BY rev DESC LIMIT 1) last_sha "
                          "FROM docs d WHERE d.source='db'").fetchall():
        if d["n"] != d["rev"] or d["mx"] != d["rev"]:
            problems.append(f"{d['ticket']}/{d['name']}: revisions are not 1..{d['rev']} (found {d['n']}, max {d['mx']})")
        elif d["last_sha"] != d["sha256"]:
            problems.append(f"{d['ticket']}/{d['name']}: stored text does not match its latest revision")
    orphans = conn.execute("SELECT COUNT(*) c FROM revisions r WHERE NOT EXISTS (SELECT 1 FROM docs d WHERE d.id=r.doc_id)").fetchone()["c"]
    if orphans:
        problems.append(f"{orphans} revision(s) without a document")
    missing = 0
    for at in conn.execute("SELECT ticket, name, store_path, sha256 FROM attachments").fetchall():
        p = att_path(at["store_path"])
        if not p.is_file():
            missing += 1
    if missing:
        warnings.append(f"{missing} attachment file(s) referenced by the DB are missing on disk (their context text is still in the DB)")
    return problems, warnings


def cmd_doctor(conn, a):
    if a.rebuild_index:
        with tx(conn):
            conn.execute("INSERT INTO docs_fts(docs_fts) VALUES('rebuild')")
            conn.execute("INSERT INTO docs_tri(docs_tri) VALUES('rebuild')")
        print("search index rebuilt from the stored documents")
    problems, warnings = run_doctor(conn, quick=a.quick)
    n = conn.execute("SELECT COUNT(*) c FROM docs WHERE source='db'").fetchone()["c"]
    for w_ in warnings:
        print("WARNING:", w_)
    if problems:
        for p_ in problems:
            print("PROBLEM:", p_)
        print(f"DOCTOR: {len(problems)} problem(s). Do not write to the DB; restore from a backup (`restore`).")
        sys.exit(7)
    print(f"DOCTOR: ok ({n} stored documents{', quick check' if a.quick else ''})")


def cmd_restore(conn, a):
    backups = sorted(BACKUP_DIR.glob("aix-kdb-*.tar.gz"))
    src = Path(a.src) if a.src else (backups[-1] if backups else None)
    if not src or not src.is_file():
        sys.exit("kdb: no backup found to restore from")
    tmp = Path(tempfile.mkdtemp(prefix="aix-kdb-restore-"))
    try:
        with tarfile.open(src) as tar:
            member = tar.getmember("knowledge.db")
            member.name = "knowledge.db"
            tar.extract(member, tmp)
        c2 = sqlite3.connect(tmp / "knowledge.db")
        ok = [r[0] for r in c2.execute("PRAGMA integrity_check")] == ["ok"]
        n = c2.execute("SELECT COUNT(*) FROM docs WHERE source='db'").fetchone()[0]
        c2.close()
        if not ok:
            sys.exit(f"kdb: the backup {src.name} is itself damaged; try an older one (--from)")
        if conn is not None:
            conn.close()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for suffix in ("", "-wal", "-shm"):
            f = Path(str(DB_PATH) + suffix)
            if f.exists():
                f.rename(Path(str(DB_PATH) + f".damaged-{stamp}{suffix}"))  # never deleted: it may still be recoverable
        shutil.copy2(tmp / "knowledge.db", DB_PATH)
        print(f"restored {src.name} ({n} stored documents). The previous DB was kept as {DB_PATH.name}.damaged-{stamp}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ backup

def maybe_backup(conn, force=False, max_age_hours=24):
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    # never copy a damaged DB over the good backups (and never rotate them out because of it)
    chk = [r[0] for r in conn.execute("PRAGMA quick_check").fetchall()]
    if chk != ["ok"]:
        raise RuntimeError("the DB failed its integrity check; backup refused so the good copies are kept: " + "; ".join(chk[:2]))
    existing = sorted(BACKUP_DIR.glob("aix-kdb-*.tar.gz"))
    if not force and existing and (time.time() - existing[-1].stat().st_mtime) < max_age_hours * 3600:
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = BACKUP_DIR / f"aix-kdb-{stamp}.tar.gz"
    tmp = Path(tempfile.mkdtemp(prefix="aix-kdb-bak-"))
    try:
        snap = tmp / "knowledge.db"
        dst = sqlite3.connect(snap)
        conn.backup(dst)  # consistent online snapshot
        dst.close()
        with tarfile.open(out, "w:gz") as tar:
            tar.add(snap, arcname="knowledge.db")
            if ASSETS.is_dir():
                tar.add(ASSETS, arcname="assets")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for old in sorted(BACKUP_DIR.glob("aix-kdb-*.tar.gz"))[:-BACKUP_KEEP]:
        old.unlink(missing_ok=True)
    return out


def cmd_backup(conn, a):
    try:
        out = maybe_backup(conn, force=a.max_age_hours is None, max_age_hours=a.max_age_hours or 24)
    except RuntimeError as exc:
        sys.stderr.write(f"kdb: {exc}\n")
        sys.exit(7)
    print(f"backup: {out} ({out.stat().st_size / 1e6:.1f} MB)" if out else "backup: recent enough, skipped")


# ------------------------------------------------------------------ search / show / list / stats

def _terms(q):
    return [t.strip('"') for t in re.findall(r'"[^"]+"|\S+', q) if t.strip('"')]


def build_match(q, mode):
    terms = _terms(q)
    if not terms:
        return None
    quoted = ['"%s"' % t.replace('"', '""') for t in terms]
    return (" OR " if mode == "any" else " AND ").join(quoted)


def make_snip(body, terms, width=80):
    """Context window around the first occurrence of any term, with terms marked «like this»."""
    low = body.lower()
    hits = [low.find(t.lower()) for t in terms if t and low.find(t.lower()) >= 0]
    if not hits:
        return re.sub(r"\s+", " ", body[:2 * width]).strip()
    i = min(hits)
    lo, hi = max(i - width, 0), min(i + width + len(terms[0]), len(body))
    chunk = body[lo:hi]
    for t in sorted(set(terms), key=len, reverse=True):
        chunk = re.sub("(" + re.escape(t) + ")", "«\\1»", chunk, flags=re.I)
    chunk = re.sub(r"\s+", " ", chunk).strip()
    return ("… " if lo > 0 else "") + chunk + (" …" if hi < len(body) else "")


def cmd_search(conn, a):
    where, params = [], []
    if a.ticket:
        where.append("d.ticket = ? COLLATE NOCASE"); params.append(a.ticket)
    if a.not_ticket:
        where.append("(d.ticket IS NULL OR d.ticket != ? COLLATE NOCASE)"); params.append(a.not_ticket)
    if a.kind:
        ks = [k.strip() for k in a.kind.split(",") if k.strip()]
        where.append("d.kind IN (%s)" % ",".join("?" * len(ks))); params += ks
    if a.location:
        where.append("d.ticket IN (SELECT code FROM tickets WHERE location = ?)"); params.append(a.location)
    if getattr(a, "type", None):
        where.append("d.ticket IN (SELECT code FROM tickets WHERE type = ?)"); params.append(a.type)
    extra = (" AND " + " AND ".join(where)) if where else ""
    rows, note = [], ""

    if a.sub:
        terms = _terms(a.query)
        if terms and all(len(t) >= 3 for t in terms):
            match = " AND ".join('"%s"' % t.replace('"', '""') for t in terms)
            sql = ("SELECT d.id, d.ticket, d.kind, d.rel_path, d.doc_date, d.title, "
                   "d.body AS snip, 0 AS score FROM docs_tri "
                   "JOIN docs d ON d.id = docs_tri.rowid WHERE docs_tri MATCH ?" + extra +
                   " ORDER BY d.doc_date DESC, d.id LIMIT ?")
            rows = conn.execute(sql, [match] + params + [a.limit]).fetchall()
        else:
            like = " AND ".join("d.body LIKE ?" for _ in terms) or "0"
            sql = ("SELECT d.id, d.ticket, d.kind, d.rel_path, d.doc_date, d.title, "
                   "d.body AS snip, 0 AS score "
                   "FROM docs d WHERE " + like + extra + " ORDER BY d.doc_date DESC, d.id LIMIT ?")
            rows = conn.execute(sql, ["%" + t + "%" for t in terms] + params + [a.limit]).fetchall()
        rows = [dict(r, snip=make_snip(r["snip"], terms)) for r in rows]
    else:
        match = a.query if a.raw else build_match(a.query, "any" if a.any else "all")
        if not match:
            sys.exit("kdb: empty query")
        sql = ("SELECT d.id, d.ticket, d.kind, d.rel_path, d.doc_date, d.title, "
               "snippet(docs_fts, 1, '«', '»', ' … ', 14) AS snip, bm25(docs_fts, 3.0, 1.0) AS score "
               "FROM docs_fts JOIN docs d ON d.id = docs_fts.rowid WHERE docs_fts MATCH ?" + extra +
               " ORDER BY score LIMIT ?")
        try:
            rows = conn.execute(sql, [match] + params + [a.limit]).fetchall()
        except sqlite3.OperationalError as exc:
            sys.exit(f"kdb: invalid FTS query ({exc}). Quote terms or drop --raw.")
        if not rows and not a.any and len(_terms(a.query)) > 1:
            note = "no result with ALL words; try --any (OR) or --sub (substring)."

    if a.json:
        print(json.dumps([{k: r[k] for k in r.keys()} for r in rows], ensure_ascii=False, indent=1))
        return
    if not rows:
        print("no results" + (": " + note if note else ". Try --any (OR) or --sub (substring)."))
        return
    for i, r in enumerate(rows, 1):
        who = r["ticket"] or "release"
        date = f" {r['doc_date']}" if r["doc_date"] else ""
        print(f"{i}. {who} [{r['kind']}{date}] {r['rel_path']}")
        print("   " + re.sub(r"\s+", " ", r["snip"] or "").strip())
    print(f"-- {len(rows)} result(s) (limit {a.limit}). Read one: kdb.py show <path-suffix>")


def cmd_show(conn, a):
    key = a.target
    if key.isdigit():
        r = conn.execute("SELECT * FROM docs WHERE id=?", (int(key),)).fetchone()
        rows = [r] if r else []
    else:
        rows = conn.execute("SELECT * FROM docs WHERE rel_path = ? OR rel_path LIKE ? ORDER BY rel_path LIMIT 6",
                            (key, "%" + key)).fetchall()
    if not rows:
        sys.exit(f"kdb: no document matches '{key}'")
    if len(rows) > 1 and not any(r["rel_path"] == key for r in rows):
        print("ambiguous, candidates:")
        for r in rows:
            print(f"  {r['rel_path']}")
        sys.exit(1)
    r = rows[0] if len(rows) == 1 else next(x for x in rows if x["rel_path"] == key)
    print(f"# {r['rel_path']}  [{r['kind']}{' ' + r['doc_date'] if r['doc_date'] else ''}] ticket={r['ticket']} "
          f"rev={r['rev']} indexed={r['indexed_at']} ({r['size']} bytes, source={r['source']})\n")
    body = r["body"]
    print(body if len(body) <= a.max_chars else body[:a.max_chars] + f"\n… [truncated, {len(body)} chars total]")


def cmd_list(conn, a):
    conds, params = [], []
    if a.location:
        conds.append("location = ?"); params.append(a.location)
    if a.type != "all":
        conds.append("type = ?"); params.append(a.type)
    q = "SELECT * FROM tickets" + (" WHERE " + " AND ".join(conds) if conds else "") + " ORDER BY type, location, code"
    rows = conn.execute(q, params).fetchall()
    for r in rows:
        mig = (" [db]" if r["migrated_at"] else "") + (" [fake]" if r["fake"] else "")
        print(f"{r['code']:<10} {r['location']:<6} {(r['status'] or '-'):<18} pts={(r['points'] or '-'):<4} "
              f"docs={r['doc_count']:<4}{mig} {(r['title'] or '')[:80]}")
    print(f"-- {len(rows)} {a.type if a.type != 'all' else 'record'}(s), {sum(1 for r in rows if r['migrated_at'])} in the DB")


def cmd_stats(conn, a):
    n = conn.execute("SELECT COUNT(*) c FROM docs").fetchone()["c"]
    print(f"db: {DB_PATH} ({DB_PATH.stat().st_size / 1e6:.1f} MB) · documents: {n}")
    for r in conn.execute("SELECT type, location, COUNT(*) c, SUM(migrated_at IS NOT NULL) m FROM tickets GROUP BY type, location"):
        print(f"{r['type']}s {r['location']}: {r['c']} ({r['m'] or 0} stored in the DB)")
    for r in conn.execute("SELECT kind, COUNT(*) c FROM docs GROUP BY kind ORDER BY c DESC"):
        print(f"  {r['kind']:<14} {r['c']}")
    for r in conn.execute("SELECT key, value FROM meta ORDER BY key"):
        print(f"meta {r['key']} = {r['value']}")


# ------------------------------------------------------------------ browse (what the /comments, /plans, ... skills call)

NOUNS = {
    "ticket":      {"label": "Ticket", "single": "ticket.md"},
    "comments":    {"label": "Comments", "prefix": "comments/"},
    "plans":       {"label": "Plans", "single": "plan.md", "prefix": "plans/", "history": True},
    "commits":     {"label": "Commits", "single": "commits.md", "prefix": "commits/"},
    "docs":        {"label": "Task documentation", "single": "docs.md"},
    "prs":         {"label": "Pull request texts", "prefix": "pr/"},
    "reviews":     {"label": "Reviews", "prefix": "reviews/"},
    "attachments": {"label": "Attachments"},
}
NOUN_CMD = {"ticket": "ticket-view", "comments": "ticket-comments", "plans": "ticket-plans", "commits": "ticket-commits",
            "docs": "ticket-docs", "prs": "ticket-prs", "reviews": "ticket-reviews", "attachments": "ticket-attachments"}
NAME_RE = re.compile(r"^(?:.*/)?(\d{4}-\d{2}-\d{2})(?:-(\d+))?")


def sort_key(name):
    m = NAME_RE.match(name)
    return (m.group(1) if m else "9999", int(m.group(2)) if m and m.group(2) else 1, name)


def first_line(text, width=64):
    """One-line preview; understands the `---` front matter of ClickUp comments (author + first body line)."""
    lead = ""
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end > 0:
            fm = {}
            for ln in text[4:end].splitlines():
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    fm[k.strip()] = v.strip()
            text = text[end + 4:]
            if fm.get("author"):
                lead = fm["author"] + ": "
    for ln in text.splitlines():
        s_ = re.sub(r"[#*`>_\[\]]+", "", ln).strip()
        if s_ and not s_.startswith("---"):
            s_ = lead + s_
            return (s_[:width - 1] + "…") if len(s_) > width else s_
    return lead.rstrip(": ")


def human(n):
    return f"{n}B" if n < 1024 else f"{n / 1024:.1f}KB"


def comment_time(conn, row):
    """Local naive ISO time of a comment: the `date:` of its ClickUp front matter, else its first revision (a comment we
    published has no front matter), else the document date."""
    from datetime import datetime
    body = row["body"] or ""
    if body.startswith("---\n"):
        end = body.find("\n---", 4)
        for ln in (body[4:end].splitlines() if end > 0 else []):
            if ln.startswith("date:"):
                try:
                    dt = datetime.fromisoformat(ln.split(":", 1)[1].strip())
                    return (dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt).isoformat(timespec="seconds")
                except ValueError:
                    break
    r = conn.execute("SELECT min(created_at) c FROM revisions WHERE doc_id=?", (row["id"],)).fetchone()
    day = (NAME_RE.match(row["name"]).group(1) if NAME_RE.match(row["name"]) else None) or row["doc_date"] or "9999"
    t = r["c"] if r and r["c"] else ""
    return t if t[:10] == day else day + "T00:00:00"  # a revision made on another day (migration) says nothing about the comment


def build_entries(conn, code, noun, from_db):
    """Chronological entries (oldest first, the current version last) for a noun of one ticket."""
    cfg = NOUNS[noun]
    out = []
    if noun == "attachments":
        for r in conn.execute("SELECT name, store_path, size FROM attachments WHERE ticket=? ORDER BY name", (code,)):
            ctx = None
            for cand in (r["name"] + ".context.md", re.sub(r"\.[^./]+$", "", r["name"]) + ".context.md"):
                if conn.execute("SELECT 1 FROM docs WHERE ticket=? AND name=?", (code, cand)).fetchone():
                    ctx = cand
                    break
            has = ctx
            out.append({"name": r["name"], "date": None, "rev": None, "size": r["size"], "ctx": ctx if has else None,
                        "preview": "context text available" if has else "no context text", "path": r["store_path"]})
        return out
    prefix, single = cfg.get("prefix"), cfg.get("single")
    rows = conn.execute("SELECT id, name, rev, doc_date, size, body FROM docs WHERE ticket=?", (code,)).fetchall()
    if prefix:
        def order(x):
            if noun == "comments":  # the -2/-3 suffixes follow arrival order, not time: sort by the real comment time
                return (comment_time(conn, x), sort_key(x["name"]))
            return sort_key(x["name"])
        for r in sorted((x for x in rows if x["name"].startswith(prefix) and x["name"] != single), key=order):
            out.append({"id": r["id"], "name": r["name"], "date": r["doc_date"], "rev": r["rev"], "size": r["size"],
                        "preview": first_line(r["body"]), "current": False})
    if single:
        d = next((x for x in rows if x["name"] == single), None)
        if d:
            revs = conn.execute("SELECT rev, created_at, note, length(body) n, body FROM revisions WHERE doc_id=? ORDER BY rev", (d["id"],)).fetchall() if from_db else []
            hist = cfg.get("history") or noun in ("ticket", "docs")
            if revs and hist:
                for rv in revs:
                    last = rv["rev"] == d["rev"]
                    out.append({"id": d["id"], "name": single, "date": rv["created_at"][:10], "rev": rv["rev"], "size": rv["n"],
                                "preview": (rv["note"] or first_line(rv["body"])) if not last else first_line(rv["body"]),
                                "current": last, "revision": True})
            else:
                out.append({"id": d["id"], "name": single, "date": d["doc_date"], "rev": d["rev"], "size": d["size"],
                            "preview": first_line(d["body"]), "current": True})
    return out


def entry_label(e):
    if e.get("revision") or (e.get("current") and e.get("rev")):
        base = f"{e['name']} rev {e['rev']}"
    else:
        base = e["name"]
    return base + (" (current)" if e.get("current") else "")


def read_entry(conn, code, e, from_db):
    if "ctx" in e and "path" in e:  # attachment
        if e["ctx"]:
            r = conn.execute("SELECT body FROM docs WHERE ticket=? AND name=?", (code, e["ctx"])).fetchone()
            return r["body"]
        return f"(no context text yet for {e['name']}; stored file: {e['path']})\n"
    if from_db and e.get("rev"):
        r = conn.execute("SELECT body FROM revisions WHERE doc_id=? AND rev=?", (e["id"], e["rev"])).fetchone()
        if r:
            return r["body"]
    return conn.execute("SELECT body FROM docs WHERE id=?", (e["id"],)).fetchone()["body"]


def resolve_entry(entries, token):
    t = token.strip().lstrip("#")
    if t in ("last", "current", "latest") and entries:
        return entries[-1], None
    if t.isdigit():
        i = int(t)
        return (entries[i - 1], None) if 1 <= i <= len(entries) else (None, f"no entry #{i} (there are {len(entries)})")
    m = re.fullmatch(r"r(?:ev)?:?(\d+)", t)
    if m:
        hit = [e for e in entries if e.get("revision") and e["rev"] == int(m.group(1))]
        return (hit[0], None) if hit else (None, f"no revision {m.group(1)}")
    hits = [e for e in entries if e["name"] == t or e["name"].endswith("/" + t) or re.sub(r"\.md$", "", e["name"]).endswith(t)
            or e.get("date") == t]
    if len(hits) == 1:
        return hits[0], None
    if not hits:
        return None, f"nothing matches '{token}' (use --list)"
    return None, "ambiguous, matches: " + ", ".join(f"#{entries.index(h) + 1} {entry_label(h)}" for h in hits)


def cmd_browse(conn, a):
    code_arg = a.ticket or os.environ.get("AIX_TICKET")
    if not code_arg:
        sys.exit("kdb: no ticket bound to this session; open one with `aix <CODE>` or pass --ticket CODE")
    row = ticket_row(conn, code_arg)
    own = not a.ticket or (os.environ.get("AIX_TICKET") and a.ticket.lower() == os.environ["AIX_TICKET"].lower())
    if not row:
        sys.exit(f"kdb: unknown ticket '{code_arg}'")
    code, from_db = row["code"], True
    cfg = NOUNS[a.noun]
    entries = build_entries(conn, code, a.noun, from_db)
    hidden = 0
    if a.noun == "attachments" and not a.files:  # a file without context text is not needed any more
        hidden = sum(1 for e in entries if not e["ctx"])
        entries = [e for e in entries if e["ctx"]]
    where = "stored in the DB"
    head = f"{cfg['label']} of {code} ({where})"

    if a.count:
        print(len(entries)); return
    if not entries:
        print(f"{head}: nothing recorded."); return
    if a.noun == "ticket" and a.fields:
        body = read_entry(conn, code, entries[-1], from_db)
        print(body.split("\n## Summary")[0].rstrip()); return

    explicit_view = bool(a.which or a.last or a.all or a.rev)
    do_list = a.list or (not explicit_view and "single" not in cfg and a.noun != "attachments") or (not explicit_view and a.noun == "attachments")
    if do_list and not (a.which or a.last or a.all):
        print(f"{head} — {len(entries)} total")
        print(f"{'#':>3}  {'date':<10}  {'document':<44} {'size':>7}  preview")
        for i, e in enumerate(entries, 1):
            print(f"{i:>3}  {(e.get('date') or '-'):<10}  {entry_label(e)[:44]:<44} {human(e['size'] or 0):>7}  {e['preview']}")
        if hidden:
            print(f"-- {hidden} more file(s) have no context text (not needed); /ticket-attachments --files lists every file")
        cmd = NOUN_CMD[a.noun]
        hint = {"attachments": f"/{cmd} <#|name> shows its context text · /{cmd} --files lists every file",
                "plans": f"/{cmd} (current) · /{cmd} <#> · /{cmd} --all",
                "ticket": f"/{cmd} (current) · /{cmd} <#|rN> · /{cmd} --fields"}.get(a.noun, f"/{cmd} <#|date|name> · /{cmd} --last · /{cmd} --all")
        print(f"-- {hint}")
        return

    if a.all:
        total, shown = 0, 0
        print(f"{head} — showing all {len(entries)}")
        for i, e in enumerate(entries, 1):
            body = read_entry(conn, code, e, from_db)
            if total + len(body) > a.max_total:
                print(f"\n… output limit reached after {shown} of {len(entries)}; use --list and open the rest one by one"); break
            print(f"\n══ #{i} {entry_label(e)} · {e.get('date') or '-'} · {human(e['size'] or 0)} ══\n")
            print(body.rstrip("\n"))
            total += len(body); shown += 1
        return

    token = a.which or ("last" if a.last else ("current" if "single" in cfg else "last"))
    if a.rev and "single" in cfg:
        token = f"r{a.rev}"
    e, err = resolve_entry(entries, token)
    if err:
        sys.exit(f"kdb: {err}")
    pos = entries.index(e) + 1
    body = read_entry(conn, code, e, from_db)
    print(f"══ {cfg['label']} #{pos}/{len(entries)} · {entry_label(e)} · {e.get('date') or '-'} · {human(e['size'] or 0)} · {where} ══\n")
    print(body if len(body) <= a.max_chars else body[:a.max_chars] + f"\n… [truncated: {len(body)} chars; --max-chars {len(body)} for all]")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="kdb.py", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search"); s.add_argument("query")
    s.add_argument("--ticket"); s.add_argument("--not-ticket"); s.add_argument("--kind"); s.add_argument("--location", choices=["open", "closed"])
    s.add_argument("--type", choices=["ticket", "release", "knowledge"], help="only records of this type (default: all)")
    s.add_argument("--any", action="store_true"); s.add_argument("--sub", action="store_true"); s.add_argument("--raw", action="store_true")
    s.add_argument("--limit", type=int, default=10); s.add_argument("--json", action="store_true"); s.add_argument("--no-refresh", action="store_true")
    s = sub.add_parser("show"); s.add_argument("target"); s.add_argument("--max-chars", type=int, default=12000); s.add_argument("--no-refresh", action="store_true")
    s = sub.add_parser("list"); s.add_argument("--location", choices=["open", "closed"]); s.add_argument("--type", choices=["ticket", "release", "knowledge", "all"], default="ticket"); s.add_argument("--no-refresh", action="store_true")
    s = sub.add_parser("stats")
    for nm in ("ensure", "adopt"):
        s = sub.add_parser(nm); s.add_argument("code")
    s = sub.add_parser("get"); s.add_argument("code"); s.add_argument("name"); s.add_argument("--rev", type=int)
    s = sub.add_parser("put"); s.add_argument("code"); s.add_argument("name")
    g = s.add_mutually_exclusive_group(required=True); g.add_argument("--file"); g.add_argument("--stdin", action="store_true")
    s.add_argument("--note"); s.add_argument("--author", default="claude")
    s.add_argument("--base-rev", type=int, help="revision you read; refuse the write (exit 6) if the document moved on")
    s = sub.add_parser("ls"); s.add_argument("code"); s.add_argument("--kind")
    s = sub.add_parser("history"); s.add_argument("code"); s.add_argument("name")
    s = sub.add_parser("export"); s.add_argument("code"); s.add_argument("--to", required=True)
    s = sub.add_parser("close"); s.add_argument("code")
    s = sub.add_parser("reopen"); s.add_argument("code")
    s = sub.add_parser("export-zip"); s.add_argument("codes", nargs="*"); s.add_argument("--include-fake", action="store_true")
    s.add_argument("--location", choices=["open", "closed"]); s.add_argument("--to")
    s.add_argument("--include-knowledge", action="store_true"); s.add_argument("--knowledge-only", action="store_true")
    s.add_argument("--no-raw", action="store_true")
    s = sub.add_parser("knowledge-add"); s.add_argument("--title", required=True); s.add_argument("--kind", choices=KN_KINDS, required=True)
    s.add_argument("--date"); s.add_argument("--origin"); s.add_argument("--file"); s.add_argument("--stdin", action="store_true")
    s = sub.add_parser("extract-text"); s.add_argument("file")
    s = sub.add_parser("mentions"); s.add_argument("code")
    s = sub.add_parser("catalog"); s.add_argument("--location", choices=["open", "closed", "all"], default="all")
    s = sub.add_parser("knowledge-index"); s.add_argument("--since", type=int, help="only the last N days"); s.add_argument("--limit", type=int, default=40)
    s = sub.add_parser("knowledge-link"); s.add_argument("kn"); s.add_argument("code"); s.add_argument("--evidence", required=True)
    s = sub.add_parser("delete"); s.add_argument("code"); s.add_argument("--yes", action="store_true")
    s = sub.add_parser("state"); s.add_argument("code")
    s = sub.add_parser("fake-check"); s.add_argument("code")
    s = sub.add_parser("create"); s.add_argument("code"); s.add_argument("--fake", action="store_true")
    s.add_argument("--type", choices=["ticket", "release"]); s.add_argument("--file")
    s = sub.add_parser("import-zip"); s.add_argument("file"); s.add_argument("--ticket", nargs="+")
    s.add_argument("--dry-run", action="store_true"); s.add_argument("--list", action="store_true"); s.add_argument("--inventory", action="store_true")
    s = sub.add_parser("sync-run"); s.add_argument("code"); s.add_argument("args", nargs=argparse.REMAINDER)
    s = sub.add_parser("rev"); s.add_argument("code"); s.add_argument("name")
    s = sub.add_parser("doctor"); s.add_argument("--quick", action="store_true"); s.add_argument("--rebuild-index", action="store_true")
    s = sub.add_parser("restore"); s.add_argument("--from", dest="src")
    s = sub.add_parser("backup"); s.add_argument("--max-age-hours", type=float)
    s = sub.add_parser("browse"); s.add_argument("noun", choices=sorted(NOUNS)); s.add_argument("which", nargs="?")
    s.add_argument("--list", action="store_true"); s.add_argument("--last", action="store_true"); s.add_argument("--all", action="store_true")
    s.add_argument("--count", action="store_true"); s.add_argument("--fields", action="store_true"); s.add_argument("--rev", type=int)
    s.add_argument("--files", action="store_true"); s.add_argument("--ticket"); s.add_argument("--max-chars", type=int, default=20000); s.add_argument("--max-total", type=int, default=60000)
    a = p.parse_args()

    first_run = not DB_PATH.exists()
    damaged = ("malformed", "not a database", "corrupt", "disk image")
    try:
        conn = connect() if a.cmd != "restore" else None
    except sqlite3.DatabaseError as exc:
        if any(x in str(exc).lower() for x in damaged):
            sys.exit(f"kdb: the database is damaged or unreadable ({exc}). Do NOT write to it; restore the latest backup (`restore`).")
        raise
    if a.cmd == "restore":
        return cmd_restore(None, a)
    handlers = {"search": cmd_search, "show": cmd_show, "list": cmd_list, "stats": cmd_stats, "ensure": cmd_ensure,
                "adopt": cmd_ensure, "get": cmd_get, "put": cmd_put, "ls": cmd_ls, "history": cmd_history,
                "export": cmd_export, "sync-run": cmd_sync_run, "backup": cmd_backup, "browse": cmd_browse, "rev": cmd_rev,
                "doctor": cmd_doctor, "restore": cmd_restore, "close": cmd_close,
                "reopen": cmd_reopen, "state": cmd_state, "fake-check": cmd_fake_check, "create": cmd_create, "export-zip": cmd_export_zip, "knowledge-add": cmd_knowledge_add, "extract-text": cmd_extract_text, "mentions": cmd_mentions, "catalog": cmd_catalog, "knowledge-index": cmd_knowledge_index, "knowledge-link": cmd_knowledge_link, "delete": cmd_delete, "import-zip": cmd_import_zip}
    try:
        handlers[a.cmd](conn, a)
    except sqlite3.DatabaseError as exc:
        if any(x in str(exc).lower() for x in damaged):
            sys.exit(f"kdb: the database is damaged ({exc}). Do NOT write to it; run `doctor`, then restore the latest backup (`restore`).")
        raise
    except RuntimeError as exc:
        if "integrity check" in str(exc):
            sys.stderr.write(f"kdb: the database is damaged ({exc}). Nothing was written; run `doctor`, then restore the latest backup (`restore`).\n")
            sys.exit(7)
        raise


if __name__ == "__main__":
    main()
