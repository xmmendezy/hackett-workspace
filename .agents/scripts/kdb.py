#!/usr/bin/env python3
"""kdb.py — the AIX workspace knowledge DB (SQLite + FTS5, standard library only).

Two roles, in `.agents/db/knowledge.db` (git-ignored, local to this machine):

1. READ-ONLY INDEX of ticket markdown files (open + closed) and release notes, for tickets
   not yet adopted into the DB (`search`, `show`, `list` refresh it automatically).
2. THE ONLY STORE of every ADOPTED ticket (`ensure` / `adopt`): its documents (with a revision history),
   attachments (images, office files: NOT copied, they stay in the ticket folder; the DB keeps path/size/sha256 and
   the text of their existing `.context.md`, and never creates new context files) and ClickUp sync state. After adoption the
   ticket's markdown files are never read or written again (they stay on disk, frozen, until the user
   deletes them). Content is written as markdown TEXT, stored as records, not as files.

This is plumbing for the skills and hooks; the user never types these commands.

  ensure <CODE>                      adopt the ticket if it is not in the DB yet (idempotent; verified)
  get <CODE> <name> [--rev N]        print a document (raw text), e.g. plan.md, comments/2026-12-15.md
  put <CODE> <name> (--file F | --stdin) [--note T]   create/update a document (new revision if changed)
  ls <CODE> [--kind K]               documents of a ticket;  history <CODE> <name>   revisions of one
  export <CODE> --to DIR             write the ticket back as plain files (staging / safety copy)
  sync-run <CODE> <ticket-sync args> run ticket-sync.py on a temporary copy and store the result in the DB
  close <CODE>                       archive: move the folder to tickets/closed/ and update the DB paths
  rev <CODE> <name>                  current revision number (0 = none); `put --base-rev N` refuses a stale write
  doctor [--quick] [--rebuild-index] integrity + consistency check;  restore [--from FILE]  back to the latest backup
  backup [--max-age-hours H]         compressed copy of DB + attachments to ~/.local/share/aix-kdb-backups/
  browse <noun> [--list|--last|--all|--count|<#|date|name>] [--ticket C]   noun = ticket|comments|plans|commits|docs|prs|reviews|attachments
  index [--full] | search <q> ... | show <suffix|id> | list | stats    (index / search, see below)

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
from collections import Counter
from pathlib import Path

ROOT = Path(os.environ.get("AIX_ROOT") or Path(__file__).resolve().parents[2])
TICKETS = ROOT / ".agents" / "tickets"
RELEASES = ROOT / ".agents" / "releases"
DB_DIR = Path(os.environ.get("AIX_KDB_DIR") or ROOT / ".agents" / "db")
DB_PATH = Path(os.environ.get("AIX_KDB") or DB_DIR / "knowledge.db")
ASSETS = Path(os.environ.get("AIX_KDB_ASSETS") or DB_DIR / "assets")
BACKUP_DIR = Path(os.environ.get("AIX_KDB_BACKUPS") or Path.home() / ".local" / "share" / "aix-kdb-backups")
BACKUP_KEEP = 14
SCHEMA_VERSION = "2"
MAX_BYTES = 2 * 1024 * 1024
PRUNE = {"code", "node_modules", ".git", "__pycache__"}
SKIP_FILES = {".session", "sync.json", "MIGRATED_TO_DB.txt"}
MARKER = "MIGRATED_TO_DB.txt"
CODE_RE = re.compile(r"^[A-Z][A-Z0-9]{1,9}-[0-9]+$")
DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")

TOP_FILES = {"ticket.md": "ticket", "plan.md": "plan", "commits.md": "commits", "docs.md": "docs",
             "summary.local.md": "summary-local"}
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


def discover():
    """Yield (abs_path, rel_path, ticket, location, kind) for every indexable markdown file."""
    if TICKETS.is_dir():
        for entry in sorted(TICKETS.iterdir()):
            if not entry.is_dir():
                continue
            groups = []
            if entry.name == "closed":
                groups = [(c, "closed") for c in sorted(entry.iterdir()) if c.is_dir()]
            elif not entry.name.startswith("."):
                groups = [(entry, "open")]
            for tdir, loc in groups:
                if tdir.name.startswith("."):
                    continue
                # any folder name counts as a ticket (AIBL-123, DEV-001, FIX-AIBL-177-PROD, integration-538-...)
                for f in walk_md(tdir):
                    inner = f.relative_to(tdir).as_posix()
                    yield f, f.relative_to(ROOT).as_posix(), tdir.name, loc, classify(inner)
    if RELEASES.is_dir():
        for f in walk_md(RELEASES):
            yield f, f.relative_to(ROOT).as_posix(), None, None, "release"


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


# ------------------------------------------------------------------ index of legacy (non-migrated) files

def legacy_changed(conn):
    """Cheap, lock-free stat() pass: is there anything for refresh() to do?"""
    migrated = {r["code"] for r in conn.execute("SELECT code FROM tickets WHERE migrated_at IS NOT NULL")}
    existing = {r["rel_path"]: (r["size"], r["mtime"]) for r in conn.execute(
        "SELECT rel_path, size, mtime FROM docs WHERE source='legacy-md'")}
    seen = set()
    for fpath, rel, ticket, _loc, _kind in discover():
        if ticket in migrated:
            continue
        seen.add(rel)
        st = fpath.stat()
        ex = existing.get(rel)
        if not ex or ex[0] != st.st_size or abs(ex[1] - st.st_mtime) >= 1e-6:
            return True
    return bool(set(existing) - seen)


def refresh(conn, full=False):
    if not full and not legacy_changed(conn):
        return Counter(unchanged=conn.execute("SELECT COUNT(*) c FROM docs WHERE source='legacy-md'").fetchone()["c"])
    now = now_iso()
    stats = Counter()
    seen, tickets = set(), {}
    with tx(conn):  # BEGIN IMMEDIATE: concurrent refreshes queue instead of both inserting the same rows
        migrated = {r["code"] for r in conn.execute("SELECT code FROM tickets WHERE migrated_at IS NOT NULL")}
        existing = {r["rel_path"]: r for r in conn.execute(
            "SELECT id, rel_path, size, mtime, sha256 FROM docs WHERE source='legacy-md'")}
        for fpath, rel, ticket, loc, kind in discover():
            if ticket in migrated:  # the DB is the store for this ticket: its old files are ignored
                continue
            seen.add(rel)
            if ticket:
                tickets[ticket] = loc
            st = fpath.stat()
            ex = existing.get(rel)
            if ex and not full and ex["size"] == st.st_size and abs(ex["mtime"] - st.st_mtime) < 1e-6:
                stats["unchanged"] += 1
                continue
            if st.st_size > MAX_BYTES:
                stats["skipped_large"] += 1
                continue
            raw = fpath.read_bytes()
            sha = sha_bytes(raw)
            if ex and ex["sha256"] == sha and not full:
                conn.execute("UPDATE docs SET mtime=?, size=? WHERE id=?", (st.st_mtime, st.st_size, ex["id"]))
                stats["unchanged"] += 1
                continue
            body, masked = scrub(raw.decode("utf-8", errors="replace"))
            stats["masked_secrets"] += masked
            m = DATE_RE.match(fpath.name)
            if kind == "release":
                m = DATE_RE.match(fpath.relative_to(RELEASES).parts[0])
            row = (ticket, kind, rel, inner_name(rel), m.group(1) if m else None, doc_title(body, rel), body,
                   st.st_size, st.st_mtime, sha, now)
            if ex:
                conn.execute("UPDATE docs SET ticket=?, kind=?, rel_path=?, name=?, doc_date=?, title=?, body=?, "
                             "size=?, mtime=?, sha256=?, indexed_at=? WHERE id=?", row + (ex["id"],))
                stats["updated"] += 1
            else:
                conn.execute("INSERT INTO docs(ticket, kind, rel_path, name, doc_date, title, body, size, mtime, "
                             "sha256, indexed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)", row)
                stats["new"] += 1
        for rel in set(existing) - seen:
            conn.execute("DELETE FROM docs WHERE id=?", (existing[rel]["id"],))
            stats["removed"] += 1

        for code, loc in tickets.items():
            r = conn.execute("SELECT body FROM docs WHERE ticket=? AND kind='ticket' ORDER BY id LIMIT 1", (code,)).fetchone()
            f = parse_ticket_fields(r["body"]) if r else {}
            conn.execute(
                "INSERT INTO tickets(code, location, title, status, points, estimate, link) VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT(code) DO UPDATE SET location=excluded.location, title=excluded.title, "
                "status=excluded.status, points=excluded.points, estimate=excluded.estimate, link=excluded.link",
                (code, loc, f.get("title"), f.get("status"), f.get("points"), f.get("estimate"), f.get("link")))
        keep = list(tickets)
        if keep:
            conn.execute("DELETE FROM tickets WHERE migrated_at IS NULL AND code NOT IN (%s)" % ",".join("?" * len(keep)), keep)
        else:
            conn.execute("DELETE FROM tickets WHERE migrated_at IS NULL")
        refresh_counts(conn)
        conn.execute("INSERT INTO meta(key, value) VALUES ('last_index', ?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (now,))
        if stats["masked_secrets"]:
            conn.execute("INSERT INTO meta(key, value) VALUES ('masked_secrets_last_run', ?) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(stats["masked_secrets"]),))
    return stats


def refresh_counts(conn):
    conn.execute("UPDATE tickets SET doc_count=(SELECT COUNT(*) FROM docs d WHERE d.ticket=tickets.code), "
                 "last_doc_mtime=(SELECT MAX(mtime) FROM docs d WHERE d.ticket=tickets.code)")


# ------------------------------------------------------------------ ticket store (adopt / get / put / ...)

def find_ticket_dir(code):
    for base, loc in ((TICKETS, "open"), (TICKETS / "closed", "closed")):
        d = base / code
        if d.is_dir():
            return d, loc
    low = code.lower()  # tolerate case differences in folder names
    for base, loc in ((TICKETS, "open"), (TICKETS / "closed", "closed")):
        if base.is_dir():
            for d in base.iterdir():
                if d.is_dir() and d.name.lower() == low and d.name != "closed":
                    return d, loc
    return None, None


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
    """Import a ticket's markdown + attachments + sync state into the DB and verify it byte by byte."""
    row = ticket_row(conn, code)
    if row and row["migrated_at"]:
        n = conn.execute("SELECT COUNT(*) c FROM docs WHERE ticket=?", (row["code"],)).fetchone()["c"]
        a = conn.execute("SELECT COUNT(*) c FROM attachments WHERE ticket=?", (row["code"],)).fetchone()["c"]
        return "READY", row["code"], n, a
    tdir, loc = find_ticket_dir(code)
    if not tdir:
        sys.stderr.write(f"kdb: no ticket folder for '{code}' under .agents/tickets/ (or closed/).\n")
        sys.exit(2)
    code = tdir.name
    try:
        maybe_backup(conn, force=True)  # the DB is about to become the only copy of this ticket
    except RuntimeError as exc:
        sys.stderr.write(f"kdb: adoption of {code} NOT started: {exc}\n")
        sys.exit(7)
    md_files = list(walk_md(tdir))
    other = [p for p in walk_files(tdir, md_only=False) if not p.name.endswith(".md") and p.name not in SKIP_FILES]
    now = now_iso()
    try:
        with tx(conn):
            again = ticket_row(conn, code)
            if again and again["migrated_at"]:  # another session adopted it while we were preparing
                n = conn.execute("SELECT COUNT(*) c FROM docs WHERE ticket=?", (again["code"],)).fetchone()["c"]
                a_ = conn.execute("SELECT COUNT(*) c FROM attachments WHERE ticket=?", (again["code"],)).fetchone()["c"]
                return "READY", again["code"], n, a_
            conn.execute("DELETE FROM docs WHERE ticket=? AND source='legacy-md'", (code,))
            conn.execute("DELETE FROM attachments WHERE ticket=?", (code,))
            conn.execute("INSERT INTO tickets(code, location) VALUES (?, ?) ON CONFLICT(code) DO UPDATE SET location=excluded.location",
                         (code, loc))
            ticket_raw = None
            for f in md_files:
                name = f.relative_to(tdir).as_posix()
                raw = f.read_bytes()
                insert_db_doc(conn, code, name, loc, raw, now, "adopt", "imported from legacy markdown")
                if name == "ticket.md":
                    ticket_raw = raw.decode("utf-8")
            for f in other:  # binaries stay where they are; the DB keeps a reference (path, size, sha256)
                name = f.relative_to(tdir).as_posix()
                conn.execute("INSERT INTO attachments(ticket, name, store_path, sha256, size, added_at) VALUES (?,?,?,?,?,?)",
                             (code, name, f.relative_to(ROOT).as_posix(), sha_file(f), f.stat().st_size, now))
            sj = tdir / "sync.json"
            if sj.is_file():
                conn.execute("INSERT INTO sync_state(ticket, state, updated_at) VALUES (?,?,?) "
                             "ON CONFLICT(ticket) DO UPDATE SET state=excluded.state, updated_at=excluded.updated_at",
                             (code, sj.read_text(encoding="utf-8"), now))
            # --- verification: everything in the DB must equal the file it came from, byte for byte
            for f in md_files:
                name = f.relative_to(tdir).as_posix()
                r = conn.execute("SELECT r.body FROM revisions r JOIN docs d ON d.id=r.doc_id "
                                 "WHERE d.ticket=? AND d.name=? AND r.rev=1", (code, name)).fetchone()
                if not r or r["body"].encode("utf-8") != f.read_bytes():
                    raise RuntimeError(f"verification failed for {name}")
            for f in other:
                name = f.relative_to(tdir).as_posix()
                r = conn.execute("SELECT store_path, sha256 FROM attachments WHERE ticket=? AND name=?", (code, name)).fetchone()
                if not r or not att_path(r["store_path"]).is_file() or sha_file(att_path(r["store_path"])) != r["sha256"]:
                    raise RuntimeError(f"verification failed for attachment {name}")
            fields = parse_ticket_fields(ticket_raw) if ticket_raw else {}
            conn.execute("UPDATE tickets SET title=?, status=?, points=?, estimate=?, link=?, migrated_at=? WHERE code=?",
                         (fields.get("title"), fields.get("status"), fields.get("points"), fields.get("estimate"),
                          fields.get("link"), now, code))
            refresh_counts(conn)
    except Exception as exc:
        sys.stderr.write(f"kdb: adoption of {code} ABORTED, nothing was changed in the DB: {exc}\n")
        sys.exit(5)
    try:
        if os.environ.get("AIX_KDB_NO_MARKER"):  # tests only
            raise OSError
        (tdir / MARKER).write_text(
            f"This ticket was migrated to the Claude knowledge DB on {now}.\n"
            "The markdown files in this folder are FROZEN and no longer used or updated.\n"
            f"Work on it from Claude Code (`aix {code}`); do not edit these files.\n", encoding="utf-8")
    except OSError:
        pass
    return "ADOPTED", code, len(md_files), len(other)


def cmd_ensure(conn, a):
    status, code, n, att = adopt(conn, a.code)
    if getattr(a, "type", None):
        with tx(conn):
            conn.execute("UPDATE tickets SET type=? WHERE code=?", (a.type, code))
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
        real, _loc = find_ticket_dir(row["code"])
        if real is None:
            real = TICKETS / ("closed/" if row["location"] == "closed" else "") / row["code"]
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
        mig = " [db]" if r["migrated_at"] else ""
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
    if (not row or not row["migrated_at"]) and own:
        adopt(conn, code_arg)  # a ticket this session works on is moved to the DB the first time it is read
        row = ticket_row(conn, code_arg)
    if not row:
        refresh(conn)
        row = ticket_row(conn, code_arg)
    if not row:
        sys.exit(f"kdb: unknown ticket '{code_arg}'")
    code, from_db = row["code"], bool(row["migrated_at"])
    if not from_db:
        refresh(conn)  # legacy ticket: make sure the read-only index is current
    cfg = NOUNS[a.noun]
    entries = build_entries(conn, code, a.noun, from_db)
    hidden = 0
    if a.noun == "attachments" and not a.files:  # a file without context text is not needed any more
        hidden = sum(1 for e in entries if not e["ctx"])
        entries = [e for e in entries if e["ctx"]]
    where = "stored in the DB" if from_db else "legacy files, read-only (not migrated)"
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
    s = sub.add_parser("index"); s.add_argument("--full", action="store_true"); s.add_argument("--quiet", action="store_true")
    s = sub.add_parser("search"); s.add_argument("query")
    s.add_argument("--ticket"); s.add_argument("--not-ticket"); s.add_argument("--kind"); s.add_argument("--location", choices=["open", "closed"])
    s.add_argument("--type", choices=["ticket", "release"], help="only records of this type (default: both)")
    s.add_argument("--any", action="store_true"); s.add_argument("--sub", action="store_true"); s.add_argument("--raw", action="store_true")
    s.add_argument("--limit", type=int, default=10); s.add_argument("--json", action="store_true"); s.add_argument("--no-refresh", action="store_true")
    s = sub.add_parser("show"); s.add_argument("target"); s.add_argument("--max-chars", type=int, default=12000); s.add_argument("--no-refresh", action="store_true")
    s = sub.add_parser("list"); s.add_argument("--location", choices=["open", "closed"]); s.add_argument("--type", choices=["ticket", "release", "all"], default="ticket"); s.add_argument("--no-refresh", action="store_true")
    s = sub.add_parser("stats")
    for nm in ("ensure", "adopt"):
        s = sub.add_parser(nm); s.add_argument("code"); s.add_argument("--type", choices=["ticket", "release"])
    s = sub.add_parser("get"); s.add_argument("code"); s.add_argument("name"); s.add_argument("--rev", type=int)
    s = sub.add_parser("put"); s.add_argument("code"); s.add_argument("name")
    g = s.add_mutually_exclusive_group(required=True); g.add_argument("--file"); g.add_argument("--stdin", action="store_true")
    s.add_argument("--note"); s.add_argument("--author", default="claude")
    s.add_argument("--base-rev", type=int, help="revision you read; refuse the write (exit 6) if the document moved on")
    s = sub.add_parser("ls"); s.add_argument("code"); s.add_argument("--kind")
    s = sub.add_parser("history"); s.add_argument("code"); s.add_argument("name")
    s = sub.add_parser("export"); s.add_argument("code"); s.add_argument("--to", required=True)
    s = sub.add_parser("close"); s.add_argument("code")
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
    if a.cmd == "index":
        st = refresh(conn, full=a.full)
        if not a.quiet:
            print("index: " + ", ".join(f"{k}={v}" for k, v in sorted(st.items())) or "nothing to do")
        return
    if a.cmd in ("search", "show", "list") and (first_run or not a.no_refresh):
        st = refresh(conn)
        if first_run:
            print("kdb: first run, index built (" + ", ".join(f"{k}={v}" for k, v in sorted(st.items())) + ")", file=sys.stderr)
    handlers = {"search": cmd_search, "show": cmd_show, "list": cmd_list, "stats": cmd_stats, "ensure": cmd_ensure,
                "adopt": cmd_ensure, "get": cmd_get, "put": cmd_put, "ls": cmd_ls, "history": cmd_history,
                "export": cmd_export, "sync-run": cmd_sync_run, "backup": cmd_backup, "browse": cmd_browse, "rev": cmd_rev,
                "doctor": cmd_doctor, "restore": cmd_restore, "close": cmd_close}
    try:
        handlers[a.cmd](conn, a)
    except sqlite3.DatabaseError as exc:
        if any(x in str(exc).lower() for x in damaged):
            sys.exit(f"kdb: the database is damaged ({exc}). Do NOT write to it; run `doctor`, then restore the latest backup (`restore`).")
        raise


if __name__ == "__main__":
    main()
