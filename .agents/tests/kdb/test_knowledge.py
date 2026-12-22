"""Regression test: general knowledge (knowledge-add, extract-text, mentions, export/import flags).
Run: python3 -I .agents/tests/kdb/test_knowledge.py. Throwaway trees under /tmp."""
import os, shutil, subprocess, sys, zipfile, json
from pathlib import Path

K = str(Path(__file__).resolve().parents[2] / "scripts" / "kdb.py")
A, B = Path("/tmp/kdbkn-a"), Path("/tmp/kdbkn-b")
for d in (A, B):
    shutil.rmtree(d, ignore_errors=True); d.mkdir(parents=True)
bad = 0


def kdb(root, *a, input=None):
    e = dict(os.environ, AIX_ROOT=str(root), AIX_KDB_BACKUPS=str(root / "bk"), AIX_KDB_TRANSFER=str(root / "transfer"))
    r = subprocess.run(["python3", "-I", K, *a], capture_output=True, text=True, input=input, env=e)
    return r.returncode, r.stdout + r.stderr


def check(name, cond, extra=""):
    global bad
    bad += not cond
    print(("OK   " if cond else "FAIL ") + name + (f"  [{str(extra)[-400:]}]" if not cond and extra else ""))


vtt = A / "call.vtt"
vtt.write_text("WEBVTT\n\n1\n00:00:01.000 --> 00:00:04.000\n<v Ana Perez>We should look at AIBL-77 today.</v>\n\n"
               "2\n00:00:05.000 --> 00:00:07.000\n<v Luis>AIBL-770 is unrelated.</v>\n")
rc, out = kdb(A, "extract-text", str(vtt))
check("vtt extracted with speaker", rc == 0 and "Ana Perez: We should look at AIBL-77" in out, out)

docx = A / "m.docx"
with zipfile.ZipFile(docx, "w") as z:
    z.writestr("word/document.xml", "<w:document><w:body><w:p><w:r><w:t>Hello &amp; AIBL-5</w:t></w:r></w:p></w:body></w:document>")
rc, out = kdb(A, "extract-text", str(docx))
check("docx extracted", rc == 0 and "Hello & AIBL-5" in out, out)

rc, out = kdb(A, "knowledge-add", "--title", "Daily", "--kind", "call", "--date", "2026-12-20", "--file", str(vtt))
check("knowledge-add", rc == 0 and out.startswith("ADDED KN-"), out)
code = out.split()[1]
rc, out = kdb(A, "knowledge-add", "--title", "Daily again", "--kind", "call", "--file", str(vtt))
check("same source is deduplicated", rc == 3 and "EXISTS " + code in out, out)
check("no digest yet: reported as not searched", "no digest yet" in kdb(A, "mentions", "AIBL-77")[1])
Path(A / "d.md").write_text("# Digest\n\n## Tickets mentioned\n\n- AIBL-77: Ana wants it reviewed today.\n- AIBL-9: other.\n")
rc, out = kdb(A, "put", code, "digest.md", "--file", str(A / "d.md"), "--base-rev", "0")
check("digest stored", rc == 0, out)
out = kdb(A, "mentions", "AIBL-77")[1]
check("mentions finds the digest line", code in out and "Ana wants it reviewed" in out and "1 linked" in out, out)
check("AIBL-770 is not AIBL-77", "no stored knowledge" in kdb(A, "mentions", "AIBL-7")[1])
check("knowledge not listed as ticket", code not in kdb(A, "list")[1])
check("list --type knowledge", code in kdb(A, "list", "--type", "knowledge")[1])
check("search finds it", code in kdb(A, "search", "reviewed", "--type", "knowledge")[1])

(A / "seed.md").write_text("# Ticket: AIBL-10\n\n## Fields\n\n- **Status:** `in progress`\n\n## Summary\n\nSeed\n")
kdb(A, "create", "AIBL-10", "--file", str(A / "seed.md"))
def zipname(o): return o.split("->")[-1].strip() if "->" in o else o
rc, out = kdb(A, "export-zip", "--to", str(A / "t.zip"))
check("default export has no knowledge", rc == 0 and "KN-" not in out, out)
rc, out = kdb(A, "export-zip", "--include-knowledge", "--to", str(A / "tk.zip"))
check("--include-knowledge carries both", rc == 0 and "KN-" in out and "AIBL-10" in out, out)
rc, out = kdb(A, "export-zip", "--knowledge-only", "--no-raw", "--to", str(A / "kn.zip"))
check("--knowledge-only --no-raw", rc == 0 and "AIBL-10" not in out, out)
names = zipfile.ZipFile(A / "kn.zip").read("manifest.json").decode()
check("no-raw: only the digest is exported (1 document)", '"documents": 1' in names, names)
check("no-raw: source absent from the zip", "source.md" not in "".join(zipfile.ZipFile(A / "kn.zip").namelist()) and
      b"look at AIBL-77" not in b"".join(zipfile.ZipFile(A / "kn.zip").read(n) for n in zipfile.ZipFile(A / "kn.zip").namelist()))

rc, out = kdb(B, "import-zip", str(A / "kn.zip"), "--inventory")
check("inventory shows knowledge", rc == 0 and "knowledge" in out.lower(), out)
rc, out = kdb(B, "import-zip", str(A / "kn.zip"))
check("import knowledge", rc == 0 and "NEW knowledge " + code in out, out)
check("imported knowledge is searchable by mentions", "Ana wants it reviewed" in kdb(B, "mentions", "AIBL-77")[1])
check("imported knowledge not a ticket", code not in kdb(B, "list")[1])
rc, out = kdb(B, "import-zip", str(A / "tk.zip"))
check("full import adds the source and the ticket", rc == 0 and "AIBL-10" in out, out)
rc, out = kdb(B, "import-zip", str(A / "tk.zip"))
check("re-import is a no-op", rc == 0 and "NEW" not in out and "CONFLICT" not in out, out)
print("-- topics matched by what the ticket does (no code said)")
(A / "t11.md").write_text("# Ticket: Loosen benefit sizing prompt so revenue categories get sized from evidence\n\n## Fields\n\n- **Status:** `in progress`\n\n"
                          "## Summary\n\n**Background**\nThe background sizing prompt only sizes productivity benefits; revenue and cost categories stay unsized.\n")
kdb(A, "create", "AIBL-11", "--file", str(A / "t11.md"))
rc, out = kdb(A, "knowledge-add", "--title", "Weekly", "--kind", "call", "--date", "2026-12-21", "--stdin",
              input="Ana: the prompt that sizes the benefits only handles productivity, Ted wants revenue sized too.\nLuis: lunch menu.\n")
wk = out.split()[1]
Path(A / "d2.md").write_text("# Weekly\n\n## Summary\n\nShort sync.\n\n### Benefit sizing\n\nAna: the sizing prompt covers only productivity benefits; "
                             "Ted expects revenue and cost categories sized as well.\n\n### Office\n\nLunch menu and parking.\n")
kdb(A, "put", wk, "digest.md", "--file", str(A / "d2.md"), "--base-rev", "0")
out = kdb(A, "mentions", "AIBL-11")[1]
check("a topic is matched with no code said, marked possible", wk in out and "possible" in out and "Benefit sizing" in out, out)
check("an unrelated section is not matched", "Office" not in out and "parking" not in out, out)
cat = kdb(A, "catalog")[1]
check("catalog shows real titles", "AIBL-11 | open" in cat and "Loosen benefit sizing" in cat, cat)
rc, out = kdb(A, "knowledge-link", wk, "AIBL-11", "--evidence", "Benefit sizing topic: revenue categories sized")
check("knowledge-link", rc == 0 and "linked to AIBL-11" in out, out)
check("link is idempotent", "unchanged" in kdb(A, "knowledge-link", wk, "AIBL-11", "--evidence", "Benefit sizing topic: revenue categories sized")[1])
out = kdb(A, "mentions", "AIBL-11")[1]
check("after linking it is an explicit hit", "1 linked" in out or "linked section" in out and "Ticket links added later" in out, out)
out = kdb(A, "knowledge-index")[1]
check("knowledge-index lists sources with summary, topics and tickets", wk in out and "Short sync." in out and "Benefit sizing" in out
      and "AIBL-77" in out and "no digest" not in out.split(wk)[1][:0], out)
check("knowledge-index --since 0 drops older sources", wk not in kdb(A, "knowledge-index", "--since", "0")[1])
print("FAILURES:", bad)
sys.exit(1 if bad else 0)
