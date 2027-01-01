"""Step 11 inbox storage security check: READ-ONLY inspection of the database file. Changes nothing.

Reports, and fails closed when it cannot tell:
  * the database is a local file outside the repository;
  * SQLite integrity_check is "ok";
  * nobody broad can read it: on Windows the ACL from `icacls` (read-only) must not list Everyone, Users or Authenticated Users;
    on other systems the file mode must not give group or other any access;
  * a person has stated the disk is encrypted (STEP11_INBOX_DISK_ENCRYPTED=yes). The application cannot verify that and does not
    encrypt: this is a statement, not a proof.
It is a checklist for a person, not a guarantee. `python step11_inbox.py check-security` prints it.
"""
import os
import re
import subprocess
import sys

import step11_inbox as ib

BROAD = {"everyone", "builtin\\users", "nt authority\\authenticated users", "users", "authenticated users"}


def _icacls(path):
    r = subprocess.run(["icacls", path], capture_output=True, text=True, timeout=15, shell=False)
    if r.returncode != 0:
        raise OSError("icacls failed")
    return r.stdout


def parse_icacls(text, path):
    """The principals named in icacls output (file name stripped from the first line)."""
    names = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith(path):
            line = line[len(path):].strip()
        m = re.match(r"^(.+?):\((?:[A-Z,()\-]+)\)", line)
        if m:
            names.append(m.group(1).strip())
    return names


def check(db_path, env=None, runner=None, system=None):
    env = env if env is not None else os.environ
    system = system or sys.platform
    rep = {"notes": []}
    try:
        path = ib.check_local_path(db_path)
        rep["path_ok"] = os.path.isfile(path)
    except ib.InboxError as e:
        return {"ok": False, "path_ok": False, "notes": [str(e)]}
    if not rep["path_ok"]:
        return {"ok": False, "path_ok": False, "notes": ["the database file does not exist"]}
    try:
        store = ib.InboxStore(path, readonly=True)
        try:
            rep["integrity"] = store.status()["integrity"]
        finally:
            store.close()
    except Exception as e:
        rep["integrity"] = "unreadable: %s" % type(e).__name__
    rep["broad_access"], rep["access_checked"] = [], False
    if system.startswith("win"):
        try:
            names = parse_icacls((runner or _icacls)(path), path)
            rep["access_checked"] = bool(names)
            rep["principals"] = names
            rep["broad_access"] = [n for n in names if n.strip().lower() in BROAD]
        except Exception as e:
            rep["notes"].append("the access list could not be read (%s): a person must check the file's permissions" % type(e).__name__)
    else:
        mode = os.stat(path).st_mode & 0o777
        rep["access_checked"], rep["mode"] = True, oct(mode)
        rep["broad_access"] = ["group/other mode %s" % oct(mode)] if mode & 0o077 else []
    rep["encrypted_disk_stated"] = (env.get("STEP11_INBOX_DISK_ENCRYPTED") or "").strip().lower() == "yes"
    if not rep["encrypted_disk_stated"]:
        rep["notes"].append("no statement that the disk is encrypted (STEP11_INBOX_DISK_ENCRYPTED=yes); the application does not encrypt")
    if rep["broad_access"]:
        rep["notes"].append("too many people can read the file: remove %s" % ", ".join(rep["broad_access"]))
    rep["ok"] = bool(rep["path_ok"] and rep["integrity"] == "ok" and rep["access_checked"] and not rep["broad_access"] and rep["encrypted_disk_stated"])
    return rep
