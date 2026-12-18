#!/usr/bin/env python3
"""ticket-sync.py - ClickUp <-> repo ticket sync. Read-only by default.

Faithful, stdlib-only, cross-platform port of ticket-sync.sh.
USAGE: ticket-sync.py <status|discover|pull|push|comment|all|scan|set-status> [CODE] [STATUS]
                      [--yes] [--dry-run] [--no-analyze] [--init] [--if-todo] [--if-status S]
                      [--text @file] [--output json]
EXIT: 0 ok | 2 usage | 3 auth | 4 no ticket | 5 write refused | 6 clickup error
"""
import base64
import datetime
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

# The script derives ROOT from its own (possibly symlinked) location, never resolving symlinks,
# exactly like the .sh does (kdb stages a symlink inside a temporary tree).
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
TICKETS = os.path.join(ROOT, ".agents", "tickets")
CLICKUP_JSON = os.path.join(ROOT, ".agents", "clickup.json")

ENC = "utf-8"
ERR = "surrogateescape"
WS = " \t\n\v\f\r"  # POSIX [[:space:]]
ENV = dict(os.environ)  # environment passed to clickup-cli (CLICKUP_READ_ONLY is toggled here)

YES = False
DRY_RUN = False
NO_ANALYZE = False
INIT = False
IF_STATUS = ""
OUTPUT = ""
TEXT_FILE = ""


# --------------------------------------------------------------------------- output / io helpers

def out(s=""):
    sys.stdout.write(s + "\n")


def err(s):
    sys.stdout.flush()
    sys.stderr.write(s + "\n")
    sys.stderr.flush()


def die(code, msg):
    err(msg)
    sys.exit(code)


def read_text(path):
    with open(path, "r", encoding=ENC, errors=ERR, newline="") as f:
        return f.read()


def write_text(path, s):
    with open(path, "w", encoding=ENC, errors=ERR, newline="") as f:
        f.write(s)


def append_text(path, s):
    with open(path, "a", encoding=ENC, errors=ERR, newline="") as f:
        f.write(s)


def awk_lines(content):
    """Split like awk records: the final newline does not create an extra empty record."""
    parts = content.split("\n")
    if parts and parts[-1] == "":
        parts.pop()
    return parts


def file_lines(path):
    try:
        return awk_lines(read_text(path))
    except OSError:
        return []


def write_lines(path, lines):
    write_text(path, "".join(line + "\n" for line in lines))


def rstrip_lines(text):
    """sed -e 's/[[:space:]]*$//' applied per line, keeping the (missing) final newline."""
    return "\n".join(line.rstrip(WS) for line in text.split("\n"))


def hash_text(text):
    return hashlib.sha256(rstrip_lines(text).encode(ENC, ERR)).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def glob_files(d):
    """Equivalent of "$d"/* limited to regular files (no dotfiles, sorted)."""
    try:
        names = sorted(n for n in os.listdir(d) if not n.startswith("."))
    except OSError:
        return []
    return [os.path.join(d, n) for n in names if os.path.isfile(os.path.join(d, n))]


# --------------------------------------------------------------------------- jq-like helpers

_TOKEN = re.compile(r"\.?([A-Za-z_][A-Za-z0-9_]*)|\.?\[(\d+)\]")


class _JqError(Exception):
    pass


def jq_path(obj, path):
    """Minimal `jq -r PATH` for paths like .a.b or .[0].id. Returns the printed text
    ("null" for missing values, "" when jq would fail)."""
    cur = obj
    pos = 0
    try:
        while pos < len(path):
            m = _TOKEN.match(path, pos)
            if not m:
                return ""
            pos = m.end()
            if m.group(1) is not None:
                if cur is None:
                    continue
                if not isinstance(cur, dict):
                    raise _JqError()
                cur = cur.get(m.group(1))
            else:
                if cur is None:
                    continue
                if not isinstance(cur, list):
                    raise _JqError()
                i = int(m.group(2))
                cur = cur[i] if i < len(cur) else None
    except _JqError:
        return ""
    return jq_format(cur)


def jq_format(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return v.rstrip("\n")
    if isinstance(v, (int, float)):
        return str(v)
    return json.dumps(v, indent=2, ensure_ascii=False)


def jq_tostring(v):
    if isinstance(v, str):
        return v
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return json.dumps(v, separators=(",", ":"), ensure_ascii=False)


def jq_alt(*vals):
    """jq `a // b // c`: first value that is neither null nor false."""
    for v in vals:
        if v is not None and v is not False:
            return v
    return None


def parse_json(text):
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def jq_get(text, path):
    try:
        obj = json.loads(text)
    except (ValueError, TypeError):
        return ""
    return jq_path(obj, path)


def jq_get_file(path, jpath):
    try:
        return jq_get(read_text(path), jpath)
    except OSError:
        return ""


def json_field(text, *paths):
    """clickup-cli returns a single-element JSON array; unwrap it so `.id` etc. resolve."""
    obj = parse_json(text)
    first = text.split("\n")[0].lstrip(WS)
    prefix = ".[0]" if first.startswith("[") else ""
    for p in paths:
        o = jq_path(obj, prefix + p)
        if o != "" and o != "null":
            return o
    return ""


# --------------------------------------------------------------------------- clickup-cli

def cli(*args):
    """Run clickup-cli (stderr discarded). Returns (returncode, stdout without trailing newlines)."""
    exe = shutil.which("clickup-cli", path=ENV.get("PATH"))
    if exe is None:
        return 127, ""
    try:
        r = subprocess.run([exe, *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=ENV, shell=False)
    except OSError:
        return 127, ""
    return r.returncode, r.stdout.decode(ENC, "replace").rstrip("\n")


def auth_gate():
    rc, _ = cli("auth", "whoami")
    if rc != 0:
        die(3, "ERROR: clickup-cli not authenticated. Run: clickup-cli setup")


def own_id():
    _, o = cli("auth", "whoami", "--output", "json")
    return jq_get(o, ".[0].id")


def workspace_id():
    ws = ""
    if os.path.isfile(CLICKUP_JSON):
        ws = jq_get_file(CLICKUP_JSON, ".workspace_id")
    if ws == "" or ws == "null":
        ws = "9015896416"
    return ws


# --------------------------------------------------------------------------- markdown sections

def extract_section(path, prefix):
    found = False
    res = []
    for line in file_lines(path):
        if line.startswith(prefix):
            found = True
            continue
        if found and line.startswith("## "):
            break
        if found:
            res.append(line)
    return "\n".join(res).rstrip("\n")


def replace_section(path, prefix, body_content):
    """Replace the body of the section starting with `prefix`; body_content is the text of the body file."""
    buf = []
    for line in awk_lines(body_content):
        if line.strip(WS) == "":
            if buf:
                buf.append(line)
        else:
            buf.append(line)
    while buf and buf[-1].strip(WS) == "":
        buf.pop()
    res = []
    found = False
    for line in file_lines(path):
        if line.startswith(prefix):
            res.append(line)
            res.append("")
            res.extend(buf)
            if buf:
                res.append("")
            found = True
            continue
        if found and line.startswith("## "):
            found = False
        if found:
            continue
        res.append(line)
    write_lines(path, res)


def append_worklog(path, author, sdate, rel):
    res = []
    inwl = False
    done = False
    for line in file_lines(path):
        if line.startswith("## Work log"):
            inwl = True
            res.append(line)
            continue
        if inwl and line.startswith("## ") and not done:
            res.extend(["- " + author, "  " + sdate, "", "  " + rel, ""])
            done = True
            inwl = False
        res.append(line)
    if inwl and not done:
        res.extend(["- " + author, "  " + sdate, "", "  " + rel])
    write_lines(path, res)


def clean_val(s):
    s = re.sub(r"^`", "", s)
    s = re.sub(r"`$", "", s)
    s = s.lstrip(WS)
    s = s.rstrip(WS)
    return s


def field_value(path, label):
    pat = re.compile(r"^- \*\*" + label + r":\*\*")
    for line in file_lines(path):
        if pat.search(line):
            return re.sub(r"^- \*\*" + label + r":\*\* *", "", line)
    return ""


# --------------------------------------------------------------------------- dates

MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def _is_ms(ms):
    return bool(ms) and re.fullmatch(r"[0-9]+", ms) is not None


def _local(ms):
    return datetime.datetime.fromtimestamp(int(ms) // 1000).astimezone()


def spanish_date(ms):
    if not _is_ms(ms):
        return "unknown date"
    t = _local(ms)
    h12 = t.hour % 12 or 12
    ap = "am" if t.hour < 12 else "pm"
    return "%d de %s. a las %d:%02d %s" % (t.day, MONTHS[t.month - 1], h12, t.minute, ap)


def iso_date(ms):
    if not _is_ms(ms):
        return ""
    return _local(ms).isoformat(timespec="seconds")


def ymd(ms):
    if not _is_ms(ms):
        return "unknown-date"
    return _local(ms).strftime("%Y-%m-%d")


# --------------------------------------------------------------------------- status mapping

def map_status_to_local(s):
    o = ""
    if os.path.isfile(CLICKUP_JSON):
        cfg = parse_json(read_text(CLICKUP_JSON))
        if isinstance(cfg, dict) and isinstance(cfg.get("status_map"), dict):
            v = jq_alt(cfg["status_map"].get(s))
            if v is not None:
                o = jq_tostring(v)
    if o == "":
        if s in ("backlog", "to do", "not started"):
            o = "to do"
        elif s in ("in progress", "in review"):
            o = "in progress"
        elif s in ("complete", "completed", "done", "closed"):
            o = "done"
        else:
            o = s
    return o


def map_status_to_clickup(s):
    if s in ("to do", "todo", "backlog"):
        return "backlog"
    if s in ("in progress", "in_progress"):
        return "in progress"
    if s in ("done", "complete", "completed"):
        return "complete"
    return s


# --------------------------------------------------------------------------- comments / attachments parsing

def _tsv_esc(s):
    return s.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


def _body_jq(c):
    cm = c.get("comment")
    if isinstance(cm, list):
        parts = []
        for b in cm:
            t = b.get("type")
            if t == "image":
                im = b.get("image")
                parts.append("![%s](%s)" % (jq_tostring(im.get("name") if isinstance(im, dict) else None),
                                            jq_tostring(im.get("url") if isinstance(im, dict) else None)))
            elif t == "attachment":
                at = b.get("attachment")
                parts.append("[%s](%s)" % (jq_tostring(at.get("title") if isinstance(at, dict) else None),
                                           jq_tostring(at.get("url") if isinstance(at, dict) else None)))
            elif t == "link_mention":
                lm = b.get("link_mention")
                v = jq_alt(lm.get("url") if isinstance(lm, dict) else None, b.get("text"), "")
                parts.append(jq_tostring(v) if v is not None else "")
            elif t == "divider":
                parts.append("---")
            else:
                v = jq_alt(b.get("text"), "")
                parts.append(jq_tostring(v))
        return "".join(parts)
    v = jq_alt(c.get("comment_text"), c.get("text"), "")
    return jq_tostring(v)


def _truthy(v):
    return v not in (None, False, 0, "", 0.0)


def _body_js(c):
    """Comment body as the node merge script computed it (JS `||` truthiness)."""
    cm = c.get("comment")
    if isinstance(cm, list):
        parts = []
        for b in cm:
            t = b.get("type")
            im, at, lm = b.get("image"), b.get("attachment"), b.get("link_mention")
            if t == "image" and _truthy(im):
                parts.append("![%s](%s)" % (_js_str(im.get("name")), _js_str(im.get("url"))))
            elif t == "attachment" and _truthy(at):
                parts.append("[%s](%s)" % (_js_str(at.get("title")), _js_str(at.get("url"))))
            elif t == "link_mention":
                u = lm.get("url") if isinstance(lm, dict) else None
                parts.append(_js_str(u if _truthy(u) else (b.get("text") if _truthy(b.get("text")) else "")))
            elif t == "divider":
                parts.append("---")
            else:
                parts.append(_js_str(b.get("text") if _truthy(b.get("text")) else ""))
        return "".join(parts)
    for k in ("comment_text", "text"):
        if _truthy(c.get(k)):
            return _js_str(c.get(k))
    return ""


def _js_str(v):
    if v is None:
        return "undefined"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return v
    if isinstance(v, (int, float)):
        return str(v)
    return json.dumps(v, ensure_ascii=False)


def comments_rows(json_text):
    """[(id, author, user_id, date, body_base64)] like the jq TSV in the .sh."""
    obj = parse_json(json_text)
    if isinstance(obj, list):
        items = obj
    elif isinstance(obj, dict):
        items = jq_alt(obj.get("comments"), []) or []
        if not isinstance(items, list):
            return []
    else:
        return []
    rows = []
    for c in items:
        try:
            user = c.get("user")
            if user is not None and not isinstance(user, dict):
                raise _JqError()
            u = user or {}
            author = jq_tostring(jq_alt(u.get("username"), u.get("name"), "unknown"))
            body = _body_jq(c)
            rows.append((_tsv_esc(jq_tostring(c.get("id"))), _tsv_esc(author), _tsv_esc(jq_tostring(u.get("id"))),
                         _tsv_esc(jq_tostring(c.get("date"))),
                         base64.b64encode(body.encode(ENC, ERR)).decode("ascii")))
        except (AttributeError, _JqError, TypeError):
            break
    return rows


def attachments_rows(json_text):
    obj = parse_json(json_text)
    if isinstance(obj, list):
        items = obj
    elif isinstance(obj, dict):
        items = jq_alt(obj.get("attachments"), []) or []
        if not isinstance(items, list):
            return []
    else:
        return []
    rows = []
    for a in items:
        try:
            rows.append((_tsv_esc(jq_tostring(a.get("id"))),
                         _tsv_esc(jq_tostring(jq_alt(a.get("title"), a.get("name"), ""))),
                         _tsv_esc(jq_tostring(jq_alt(a.get("url"), a.get("url_w_host"), ""))),
                         _tsv_esc(jq_tostring(jq_alt(a.get("extension"), "")))))
        except AttributeError:
            break
    return rows


def sanitize_name(t, ext, n):
    raw = t.encode(ENC, ERR)
    base = "".join(chr(b) if (chr(b) in "._-" or chr(b).isascii() and chr(b).isalnum()) else "_" for b in raw)
    base = base.strip("_")
    if base == "":
        base = "image_%s" % n
    if "." not in base and ext:
        base = base + "." + ext
    stem = base.rpartition(".")[0] if "." in base else base
    if re.fullmatch(r"image[-_ ]?[0-9]*", stem):
        e = base.rpartition(".")[2] if "." in base else base
        if e == base:
            e = ext
        base = "image_%s%s" % (n, "." + e if e else "")
    return base


def rewrite_asset_urls(text, amap):
    """Swap `](https://...<uuid>...)` links for `](<local asset path>)` (uuid = attachment id minus extension)."""
    pairs = []
    for aid, _sha, path in amap:
        if not aid or not path:
            continue
        pairs.append((re.sub(r"\.[^.]+$", "", aid), path))

    def repl(m):
        url = m.group(1)
        for uuid, path in pairs:
            if uuid and uuid in url:
                return "](" + path + ")"
        return m.group(0)

    return re.sub(r"\]\((https?://[^)]*)\)", repl, text)


def download(url):
    """Like `curl -sS -L`: follows redirects; an HTTP error body is still written (no --fail)."""
    req = urllib.request.Request(url, headers={"User-Agent": "curl/8.0.0", "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        try:
            return e.read()
        except Exception:
            return None
    except Exception:
        return None


# --------------------------------------------------------------------------- merge decisions (was the node script)

def _js_number(v, missing=False):
    if missing:
        return math.nan
    if v is None:
        return 0.0
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        if s == "":
            return 0.0
        try:
            return float(s)
        except ValueError:
            return math.nan
    return math.nan


def _norm(s):
    s = re.sub(r"^---\r?\n[\s\S]*?\r?\n---\r?\n", "", s or "", count=1)
    s = re.sub(r"[*_`]", "", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()


def _similarity(a, b):
    ta = set(x for x in a.split(" ") if x)
    tb = set(x for x in b.split(" ") if x)
    if not ta and not tb:
        return 1
    inter = len(ta & tb)
    union = len(ta) + len(tb) - inter
    return 0 if union == 0 else inter / union


def _utc_ymd(ms):
    n = _js_number(ms)
    if n != n or n == 0:
        return "unknown-date"
    return datetime.datetime.fromtimestamp(n / 1000.0, datetime.timezone.utc).strftime("%Y-%m-%d")


def merge_decisions(comments_json, comments_dir, own_id_str, sync_obj):
    comments = parse_json(comments_json)
    if comments is None:
        comments = []
    if not isinstance(comments, list):
        comments = (comments.get("comments") if isinstance(comments, dict) else None) or []
    sync = sync_obj if isinstance(sync_obj, dict) else {}
    sc = sync.get("comments") if isinstance(sync.get("comments"), dict) else {}
    known = set(sc.keys())
    used = set(os.path.basename(str(p)) for p in sc.values())
    local = []
    try:
        for f in sorted(os.listdir(comments_dir)):
            if f.endswith(".md"):
                local.append((f, _norm(read_text(os.path.join(comments_dir, f)))))
    except OSError:
        local = []
    own = _js_number(own_id_str)
    res = []
    for c in comments:
        cid = _js_str(c.get("id"))
        if cid in known:
            res.append((cid, "SKIP", ""))
            continue
        nb = _norm(_body_js(c))
        user = c.get("user")
        if _truthy(user) and isinstance(user, dict) and "id" in user:
            mine = _js_number(user.get("id")) == own
        else:
            mine = False
        cdate = _utc_ymd(c.get("date"))
        exact = next((f for f, n in local if f not in used and n == nb), None)
        if exact is not None:
            used.add(exact)
            res.append((cid, "MAP", "comments/" + exact))
            continue
        if mine:
            same = [(f, n) for f, n in local if f not in used and f.startswith(cdate)]
            if same:
                best, best_score = None, -1
                for f, n in same:
                    s = _similarity(n, nb)
                    if s > best_score:
                        best_score, best = s, f
                if best is not None:
                    used.add(best)
                    res.append((cid, "MAP", "comments/" + best))
                    continue
        res.append((cid, "CREATE", ""))
    return res


# --------------------------------------------------------------------------- commands

def fm_block(author, aid, cid, cdate, mine):
    return ("---\nauthor: %s\nauthor_id: %s\nclickup_comment_id: %s\ndate: %s\nsource: clickup\nmine: %s\n---\n\n"
            % (author, aid, cid, iso_date(cdate), mine))


def cmd_status(code):
    ENV["CLICKUP_READ_ONLY"] = "1"
    auth_gate()
    _, who = cli("auth", "whoami", "--output", "json")
    user = jq_get(who, ".[0].username")
    if user == "" or user == "null":
        user = "unknown"
    ws = workspace_id()
    out("AUTH: " + user)
    out("WORKSPACE: " + ws)
    if code:
        out("SYNCED: yes" if os.path.isfile(os.path.join(TICKETS, code, "sync.json")) else "SYNCED: no")
    sys.exit(0)


def cmd_discover():
    ENV["CLICKUP_READ_ONLY"] = "1"
    auth_gate()
    if not os.path.isfile(CLICKUP_JSON):
        die(6, "ERROR: missing " + CLICKUP_JSON)
    out("WORKSPACE: " + workspace_id())
    out("CONFIG: ok")
    sys.exit(0)


def _local_fields(ticket_md):
    return (clean_val(field_value(ticket_md, "Status")),
            clean_val(field_value(ticket_md, "Sprint points")),
            clean_val(field_value(ticket_md, "Estimated time")))


def _fields_hash(st, pts, tm):
    return hash_text("%s\n%s\n%s" % (st, pts, tm))


def _est_hours(te):
    try:
        return "%g" % (float(te) / 3600000)
    except (ValueError, OverflowError):
        return ""


def cmd_pull(code):
    ENV["CLICKUP_READ_ONLY"] = "1"
    auth_gate()
    if not code:
        die(2, "ERROR: pull requires CODE")
    tdir = os.path.join(TICKETS, code)
    tmd = os.path.join(tdir, "ticket.md")
    if not os.path.isfile(tmd):
        die(4, "ERROR: no ticket.md for " + code)

    rc, task_json = cli("task", "get", code, "--custom-task-id", "--markdown", "--output", "json")
    if rc != 0:
        die(6, "ERROR: clickup task get failed")
    if task_json == "":
        die(6, "ERROR: empty task response")
    rc, comments_json = cli("comment", "list", "--task", code, "--output", "json")
    if rc != 0:
        comments_json = "[]"
    rc, attach_json = cli("attachment", "list", "--task", code, "--output", "json")
    if rc != 0:
        attach_json = "[]"

    date_updated = json_field(task_json, ".date_updated", ".task.date_updated")
    cu_status = json_field(task_json, ".status.status", ".status", ".task.status.status")
    points = json_field(task_json, ".points", ".task.points")
    time_estimate = json_field(task_json, ".time_estimate", ".task.time_estimate")
    desc = json_field(task_json, ".markdown_description", ".description", ".task.markdown_description",
                      ".task.description")

    local_summary = extract_section(tmd, "## Summary")
    local_status, local_points, local_time = _local_fields(tmd)
    sum_hash = hash_text(local_summary)
    fields_hash = _fields_hash(local_status, local_points, local_time)

    sync_path = os.path.join(tdir, "sync.json")
    sync_obj = None
    s_du = s_sh = s_fh = ""
    if os.path.isfile(sync_path):
        sync_text = read_text(sync_path)
        sync_obj = parse_json(sync_text)
        s_du = jq_get(sync_text, ".date_updated")
        s_sh = jq_get(sync_text, ".section_hashes.summary")
        s_fh = jq_get(sync_text, ".section_hashes.fields")
    if s_du != "" and s_du != "null" and s_du == date_updated and s_sh == sum_hash and s_fh == fields_hash:
        out("NO CHANGES")
        sys.exit(0)

    known_comments = set()
    known_attachments = set()
    if os.path.isfile(sync_path) and isinstance(sync_obj, dict):
        if isinstance(sync_obj.get("comments"), dict):
            known_comments = set(sync_obj["comments"].keys())
        if isinstance(sync_obj.get("attachments"), dict):
            known_attachments = set(sync_obj["attachments"].keys())

    crows = comments_rows(comments_json)
    arows = attachments_rows(attach_json)

    new_comments = sum(1 for r in crows if r[0] and r[0] not in known_comments)
    new_attachments = sum(1 for r in arows if r[0] and r[0] not in known_attachments)

    mapped_status = map_status_to_local(cu_status)
    desc_trim = rstrip_lines(desc).rstrip("\n")
    local_trim = rstrip_lines(local_summary).rstrip("\n")

    plan = ""
    if desc_trim != local_trim:
        plan += "- Summary update: ClickUp description differs from local summary\n"
    field_changes = ""
    if mapped_status != "" and mapped_status != local_status:
        field_changes += "status "
    if points != "" and points != "null" and points != local_points:
        field_changes += "points "
    if time_estimate != "" and time_estimate != "null":
        est_h = _est_hours(time_estimate)
        if est_h not in local_time:
            field_changes += "time "
    if field_changes:
        plan += "- Fields update: " + field_changes + "\n"
    if new_comments > 0:
        plan += "- %d new comments\n" % new_comments
    if new_attachments > 0:
        plan += "- %d new attachments\n" % new_attachments
    has_commits = any(l.startswith("## Commits") for l in file_lines(tmd))
    if has_commits and not os.path.isfile(os.path.join(tdir, "commits.md")):
        plan += "- Commit-index move: ## Commits -> commits.md\n"
    if plan == "":
        plan = "- No applicable changes\n"
    out("PLAN for " + code)
    sys.stdout.write(plan)

    if DRY_RUN:
        out("DRY-RUN: no files written")
        sys.exit(0)

    # (a) Summary
    if desc_trim != local_trim:
        slocal = os.path.join(tdir, "summary.local.md")
        if (not os.path.isfile(slocal) and local_trim != ""
                and not any(re.fullmatch(r"<[^>]*>", l) for l in local_trim.split("\n"))):
            write_text(slocal, "# Local summary (pre-pull)\n\n" + local_summary + "\n")
        body = desc
        if body.strip(WS) == "":
            body = "_ClickUp has no description._"
        replace_section(tmd, "## Summary", body + "\n")

    # (b) Fields
    if field_changes:
        fbody = extract_section(tmd, "## Fields")
        est_h2 = ""
        if time_estimate != "" and time_estimate != "null":
            est_h2 = _est_hours(time_estimate)
        nf = []
        for line in (fbody + "\n").split("\n")[:-1]:
            if line.startswith("- **Status:**"):
                nf.append("- **Status:** `" + mapped_status + "`" if mapped_status != "" else line)
            elif line.startswith("- **Sprint points:**"):
                nf.append("- **Sprint points:** " + points if points != "" and points != "null" else line)
            elif line.startswith("- **Estimated time:**"):
                nf.append("- **Estimated time:** " + est_h2 + "h" if est_h2 != "" else line)
            else:
                nf.append(line)
        nf_text = "\n".join(nf).rstrip("\n")
        replace_section(tmd, "## Fields", nf_text + "\n")

    # (c) Comments - merge-aware
    myid = own_id()
    cmap = []   # [(comment id, "comments/<file>")]
    amap = []   # [(attachment id, sha256, "assets/<file>")]
    if isinstance(sync_obj, dict):
        if isinstance(sync_obj.get("comments"), dict):
            for k, v in sync_obj["comments"].items():
                if isinstance(v, str):
                    cmap.append((k, v))
        if isinstance(sync_obj.get("attachments"), dict):
            for k, v in sync_obj["attachments"].items():
                if isinstance(v, dict):
                    sha = jq_alt(v.get("sha256"), "")
                    path = jq_alt(v.get("path"), "")
                    amap.append((k, jq_tostring(sha), jq_tostring(path)))
    decisions = {}
    for cid, action, mfile in merge_decisions(comments_json, os.path.join(tdir, "comments"), myid, sync_obj):
        decisions.setdefault(cid, (action, mfile))
    created_comments = []
    for cid, author, aid, cdate, b64 in crows:
        if not cid or cid in known_comments:
            continue
        action, mfile = decisions.get(cid, ("", ""))
        if action == "":
            action = "CREATE"
        if action == "MAP" and os.path.isfile(os.path.join(tdir, mfile)):
            mpath = os.path.join(tdir, mfile)
            existing = read_text(mpath)
            if existing.split("\n")[0] != "---":
                write_text(mpath, fm_block(author, aid, cid, cdate, "true" if aid == myid else "false") + existing)
            rel = ".agents/tickets/%s/%s" % (code, mfile)
            if rel not in read_text(tmd):
                append_worklog(tmd, author, spanish_date(cdate), rel)
            cmap.append((cid, mfile))
            continue
        try:
            cbody = base64.b64decode(b64.encode("ascii")).decode(ENC, ERR)
        except (ValueError, TypeError):
            cbody = ""
        cbody = cbody.rstrip("\n")
        y = ymd(cdate)
        os.makedirs(os.path.join(tdir, "comments"), exist_ok=True)
        f = os.path.join(tdir, "comments", y + ".md")
        n = 2
        while os.path.exists(f):
            f = os.path.join(tdir, "comments", "%s-%d.md" % (y, n))
            n += 1
        write_text(f, fm_block(author, aid, cid, cdate, "true" if aid == myid else "false") + cbody + "\n")
        rel = ".agents/tickets/%s/comments/%s" % (code, os.path.basename(f))
        if rel not in read_text(tmd):
            append_worklog(tmd, author, spanish_date(cdate), rel)
        cmap.append((cid, "comments/" + os.path.basename(f)))
        created_comments.append(f)

    # (d) Attachments
    if arows:
        assets = os.path.join(tdir, "assets")
        existing_hashes = []
        if os.path.isdir(assets):
            for ef in glob_files(assets):
                if ef.endswith(".context.md") or ef.endswith(".json"):
                    continue
                existing_hashes.append(sha256_file(ef))
        an = 0
        for aid, title, url, ext in arows:
            if not aid or aid in known_attachments:
                continue
            an += 1
            if not url:
                continue
            data = download(url)
            if data is None:
                continue
            h = hashlib.sha256(data).hexdigest()
            if h in existing_hashes:
                for dupf in glob_files(assets):
                    if sha256_file(dupf) == h:
                        amap.append((aid, h, "assets/" + os.path.basename(dupf)))
                        break
                continue
            os.makedirs(assets, exist_ok=True)
            name = sanitize_name(title, ext, an)
            dest = os.path.join(assets, name)
            if os.path.exists(dest):
                if "." in name:
                    stem, _, ext2 = name.rpartition(".")
                else:
                    stem, ext2 = name, ""
                k2 = 2
                while os.path.exists(os.path.join(assets, "%s-%d%s" % (stem, k2, "." + ext2 if ext2 else ""))):
                    k2 += 1
                dest = os.path.join(assets, "%s-%d%s" % (stem, k2, "." + ext2 if ext2 else ""))
            with open(dest, "wb") as fh:
                fh.write(data)
            existing_hashes.append(h)
            amap.append((aid, h, "assets/" + os.path.basename(dest)))

    # (d.2) Rewrite ClickUp attachment URLs in the comment bodies written this run
    if created_comments and amap:
        for f in created_comments:
            try:
                s = read_text(f)
            except OSError:
                continue
            o = rewrite_asset_urls(s, amap)
            if o != s:
                write_text(f, o)

    # (d.3) Rewrite ClickUp attachment URLs in the ## Summary section of ticket.md
    if amap:
        sum_body = extract_section(tmd, "## Summary")
        if sum_body.strip(WS) != "":
            sum_in = sum_body + "\n"
            sum_out = rewrite_asset_urls(sum_in, amap)
            if sum_in != sum_out:
                replace_section(tmd, "## Summary", sum_out)

    # (e) Commits index move
    if any(l.startswith("## Commits") for l in file_lines(tmd)):
        cbody2 = extract_section(tmd, "## Commits")
        mach = re.compile(r"^(- [0-9a-f]{7,} \u2014 |### [A-Za-z0-9._-]+$|- No commits)")
        clines = (cbody2 + "\n").split("\n")[:-1]
        machine = "\n".join(l for l in clines if mach.search(l)).rstrip("\n")
        context = "\n".join(l for l in clines if not mach.search(l)).rstrip("\n")
        cpath = os.path.join(tdir, "commits.md")
        if not os.path.isfile(cpath):
            write_text(cpath, machine + "\n")
        res = []
        skip = False
        for line in file_lines(tmd):
            if line.startswith("## Commits"):
                skip = True
                continue
            if skip and line.startswith("## "):
                skip = False
            if not skip:
                res.append(line)
        write_lines(tmd, res)
        if context.strip(WS) != "" and not any(l.startswith("## Commit context") for l in file_lines(tmd)):
            append_text(tmd, "\n## Commit context\n\n" + context + "\n")

    # (f) sync.json
    local_summary = extract_section(tmd, "## Summary")
    local_status, local_points, local_time = _local_fields(tmd)
    sum_hash = hash_text(local_summary)
    fields_hash = _fields_hash(local_status, local_points, local_time)
    comments_map = {}
    for k, v in cmap:
        comments_map[k] = v
    attach_map = {}
    for k, s, p in amap:
        attach_map[k] = {"sha256": s, "path": p}
    pending = []
    assets = os.path.join(tdir, "assets")
    if not NO_ANALYZE and os.path.isdir(assets):
        for img in glob_files(assets):
            if not img.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp")):
                continue
            if not os.path.isfile(img + ".context.md"):
                pending.append("assets/" + os.path.basename(img))
    state = {"date_updated": date_updated,
             "section_hashes": {"summary": sum_hash, "fields": fields_hash},
             "comments": comments_map, "attachments": attach_map, "pending_analysis": pending}
    write_text(sync_path, json.dumps(state, indent=2, ensure_ascii=False) + "\n")
    out("PULLED " + code)


def _write_gate():
    """Shared by push/comment. Returns the extra CLI flag for comment (--dry-run) or ''."""
    if DRY_RUN:
        ENV.pop("CLICKUP_READ_ONLY", None)
        return "--dry-run"
    if YES:
        ENV.pop("CLICKUP_READ_ONLY", None)
        return ""
    die(5, "REFUSED: pass --yes to write")


def _task_id(code, *extra):
    rc, task_json = cli("task", "get", code, "--custom-task-id", *extra, "--output", "json")
    if rc != 0:
        die(6, "ERROR: clickup task get failed")
    task_id = json_field(task_json, ".id", ".task.id")
    if task_id == "":
        die(6, "ERROR: task id not found")
    return task_json, task_id


def _if_status_skip(cur_status):
    return IF_STATUS != "" and ("," + cur_status + ",") not in ("," + IF_STATUS + ",")


def cmd_push(code):
    auth_gate()
    if not code:
        die(2, "ERROR: push requires CODE")
    tmd = os.path.join(TICKETS, code, "ticket.md")
    if not os.path.isfile(tmd):
        die(4, "ERROR: no ticket.md for " + code)
    _write_gate()
    task_json, task_id = _task_id(code)
    cur_status = json_field(task_json, ".status.status", ".status")
    skip_status = _if_status_skip(cur_status)
    local_status, local_points, local_time = _local_fields(tmd)
    cu_status = map_status_to_clickup(local_status)
    if DRY_RUN:
        out("DRY-RUN push %s (no writes sent):" % code)
        if skip_status:
            out("  SKIP status: %s is '%s' (not in [%s])" % (code, cur_status, IF_STATUS))
        elif cu_status != "":
            out("  status -> " + cu_status)
        if local_points != "" and local_points != "null":
            out("  points -> " + local_points)
        if local_time != "":
            out("  estimate -> " + local_time)
        out("PUSHED %s (dry-run)" % code)
        return
    if skip_status:
        out("SKIP status: %s is '%s' (not in [%s]); points/time still pushed" % (code, cur_status, IF_STATUS))
    elif cu_status != "":
        rc, _ = cli("task", "update", task_id, "--status", cu_status)
        if rc != 0:
            die(6, "ERROR: status update failed")
    if local_points != "" and local_points != "null":
        rc, _ = cli("api", "PUT", "/v2/task/" + task_id, "--body", '{"points":%s}' % local_points)
        if rc != 0:
            die(6, "ERROR: points update failed")
    if local_time != "":
        m = re.search(r"[0-9]+(\.[0-9]+)?", local_time)
        if m:
            ms = int(float(m.group(0)) * 3600000)
            rc, _ = cli("task", "set-estimate", "--id", task_id, "--time", str(ms))
            if rc != 0:
                die(6, "ERROR: estimate update failed")
    out("PUSHED " + code)


def cmd_comment(code):
    auth_gate()
    if not code:
        die(2, "ERROR: comment requires CODE")
    tmd = os.path.join(TICKETS, code, "ticket.md")
    if not os.path.isfile(tmd):
        die(4, "ERROR: no ticket.md for " + code)
    dryflag = _write_gate()
    if not TEXT_FILE:
        die(2, "ERROR: comment requires --text @file")
    file = TEXT_FILE[1:] if TEXT_FILE.startswith("@") else TEXT_FILE
    if not os.path.isfile(file):
        die(2, "ERROR: text file not found: " + file)
    _, task_id = _task_id(code)
    args = ["comment", "create", "--task", task_id, "--text", "@" + file, "--markdown"]
    if dryflag:
        args.append(dryflag)
    rc, _ = cli(*args)
    if rc != 0:
        die(6, "ERROR: comment create failed")
    out("COMMENTED " + code)


def cmd_all(code):
    cmd_pull(code)
    if YES:
        cmd_push(code)


def cmd_set_status(code, target):
    auth_gate()
    if not code:
        die(2, "ERROR: set-status requires CODE")
    if not target:
        die(2, "ERROR: set-status requires a status")
    tmd = os.path.join(TICKETS, code, "ticket.md")
    if not os.path.isfile(tmd):
        die(4, "ERROR: no ticket.md for " + code)
    task_json, task_id = _task_id(code)
    cur_status = json_field(task_json, ".status.status", ".status")
    if IF_STATUS != "" and _if_status_skip(cur_status):
        out("SKIP: %s is '%s' (not in [%s]); status not changed" % (code, cur_status, IF_STATUS))
        sys.exit(0)
    if DRY_RUN:
        out("DRY-RUN set-status %s: %s -> %s (no write)" % (code, cur_status, target))
        sys.exit(0)
    if not YES:
        die(5, "REFUSED: pass --yes to write")
    ENV.pop("CLICKUP_READ_ONLY", None)
    rc, _ = cli("task", "update", task_id, "--status", target)
    if rc != 0:
        die(6, "ERROR: status update failed")
    new_local = map_status_to_local(target)
    lines = file_lines(tmd)
    write_lines(tmd, ["- **Status:** `" + new_local + "`" if l.startswith("- **Status:**") else l for l in lines])
    out("STATUS: %s %s -> %s (local: %s)" % (code, cur_status, target, new_local))


def _jstr(v):
    return "" if v is None else _js_str(v)


def cmd_scan():
    ENV["CLICKUP_READ_ONLY"] = "1"
    auth_gate()
    baseline = os.path.join(ROOT, ".agents", "sync-status.json")
    me = own_id()
    if me == "":
        die(6, "ERROR: cannot resolve own user id")
    rc, tasks_json = cli("task", "search", "--assignee", me, "--output", "json")
    if rc != 0:
        die(6, "ERROR: task search failed")
    if tasks_json == "":
        tasks_json = "[]"

    tasks = parse_json(tasks_json)
    if tasks is None:
        tasks = []
    if not isinstance(tasks, list):
        tasks = (tasks.get("tasks") if isinstance(tasks, dict) else None) or []
    base = {"tickets": {}}
    try:
        b = json.loads(read_text(baseline))
        base = b if isinstance(b, dict) else {"tickets": {}}
    except (OSError, ValueError):
        base = {"tickets": {}}
    if not _truthy(base.get("tickets")):
        base["tickets"] = {}
    closed = {"cancelled", "completed", "resolved"}
    local_codes = set()
    try:
        for d in os.listdir(TICKETS):
            if os.path.exists(os.path.join(TICKETS, d, "ticket.md")):
                local_codes.add(d)
    except OSError:
        pass
    events = []
    now = datetime.datetime.now(datetime.timezone.utc)
    nxt = {"last_run": now.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (now.microsecond // 1000), "tickets": {}}
    for t in tasks:
        code = _js_str(jq_alt(t.get("custom_id") if _truthy(t.get("custom_id")) else None, t.get("id")))
        st = t.get("status")
        status = st.get("status") if isinstance(st, dict) and _truthy(st.get("status")) else ""
        upd = _jstr(t.get("date_updated")) if _truthy(t.get("date_updated")) else ""
        assignees = [(a.get("username") if _truthy(a.get("username")) else a.get("id")) for a in (t.get("assignees") or [])]
        prev = base["tickets"].get(code) if isinstance(base["tickets"], dict) else None
        nxt["tickets"][code] = {"date_updated": upd, "status": status, "assignees": assignees}
        if INIT:
            continue
        if not prev:
            if code not in local_codes:
                events.append({"code": code, "type": "new_ticket", "status": status, "action": "create-ticket",
                               "detail": "not in local repo"})
            continue
        if prev.get("status") != status:
            detail = "%s -> %s" % (_jstr(prev.get("status")) or "undefined", status)
            if status in closed and code in local_codes:
                events.append({"code": code, "type": "closed", "status": status, "action": "close-ticket",
                               "detail": detail})
            else:
                events.append({"code": code, "type": "status_change", "status": status, "action": "sync-ticket",
                               "detail": detail})
        if prev.get("date_updated") != upd and prev.get("status") == status:
            events.append({"code": code, "type": "updated", "status": status, "action": "sync-ticket",
                           "detail": "comments/fields changed"})
    as_json = OUTPUT == "json"
    write_text(baseline, json.dumps(nxt, indent=2, ensure_ascii=False))
    if INIT:
        if as_json:
            out(json.dumps({"initialized": True, "tickets": len(nxt["tickets"])}, separators=(",", ":")))
        else:
            out("BASELINE INITIALIZED: %d tickets" % len(nxt["tickets"]))
        sys.exit(0)
    if as_json:
        out(json.dumps({"events": events}, separators=(",", ":"), ensure_ascii=False))
        sys.exit(0)
    if not events:
        out("NO CHANGES")
        sys.exit(0)
    groups = {}
    for e in events:
        groups.setdefault(e["type"], []).append(e)
    labels = {"new_ticket": "New tickets (not in local)", "closed": "Closed/cancelled (local still open)",
              "status_change": "Status changes", "updated": "New comments / updates"}
    for k in ("new_ticket", "closed", "status_change", "updated"):
        if k not in groups:
            continue
        sys.stdout.write("\n### %s (%d)\n" % (labels[k], len(groups[k])))
        for e in groups[k]:
            sys.stdout.write("- %s [%s] %s -> action: %s %s\n" % (e["code"], e["status"], e["detail"], e["action"], e["code"]))
    sys.stdout.write("\n")
    sys.exit(0)


USAGE = ("USAGE: ticket-sync.sh <status|discover|pull|push|comment|all|scan|set-status> [CODE] [STATUS] "
         "[--yes] [--dry-run] [--no-analyze] [--init] [--if-todo] [--output json]")


def main(argv):
    global YES, DRY_RUN, NO_ANALYZE, INIT, IF_STATUS, OUTPUT, TEXT_FILE
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding=ENC, errors=ERR, newline="\n")
        except (AttributeError, ValueError):
            pass
    cmd = code = status_arg = ""
    i = 0
    n = len(argv)
    while i < n:
        a = argv[i]
        nxt = argv[i + 1] if i + 1 < n else ""
        if a == "--yes":
            YES = True
        elif a == "--dry-run":
            DRY_RUN = True
        elif a == "--no-analyze":
            NO_ANALYZE = True
        elif a == "--init":
            INIT = True
        elif a == "--if-todo":
            IF_STATUS = "backlog,waiting for triage,planning"
        elif a == "--if-status":
            IF_STATUS = nxt
            i += 1
        elif a == "--output":
            OUTPUT = nxt
            i += 1
        elif a == "--text":
            TEXT_FILE = nxt
            i += 1
        elif a.startswith("-"):
            pass
        elif not cmd:
            cmd = a
        elif not code:
            code = a
        elif not status_arg:
            status_arg = a
        i += 1

    if cmd == "status":
        cmd_status(code)
    elif cmd == "discover":
        cmd_discover()
    elif cmd == "pull":
        cmd_pull(code)
    elif cmd == "push":
        cmd_push(code)
    elif cmd == "comment":
        cmd_comment(code)
    elif cmd == "all":
        cmd_all(code)
    elif cmd == "scan":
        cmd_scan()
    elif cmd == "set-status":
        cmd_set_status(code, status_arg)
    elif cmd in ("", "-h", "--help", "help"):
        err(USAGE)
        sys.exit(2)
    else:
        err("ERROR: unknown subcommand: " + cmd)
        sys.exit(2)
    sys.exit(0)


if __name__ == "__main__":
    main(sys.argv[1:])
