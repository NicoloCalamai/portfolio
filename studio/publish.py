"""Pubblicazione: commit dei contenuti e del sito generato, con messaggio fisso, e push.

Cloudflare Pages ripubblica il sito a ogni push sul branch collegato (main). Lo studio tocca solo content/ e site/:
eventuali altre modifiche nel repo non vengono mai incluse nel commit.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

COMMIT_MESSAGE = "Nuovo upload"
PATHS = ["content", "site"]
LIVE_BRANCH = "main"


def git(root: Path, *args: str) -> subprocess.CompletedProcess:
    # i messaggi di git sono in UTF-8 anche su Windows (dove Python leggerebbe con la codifica di sistema)
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")


def status(root: Path) -> dict:
    branch = git(root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    changes = [l for l in git(root, "status", "--porcelain", "--", *PATHS).stdout.splitlines() if l.strip()]
    upstream = git(root, "rev-parse", "--abbrev-ref", "@{u}")
    ahead = None
    if upstream.returncode == 0:
        ahead = int(git(root, "rev-list", "--count", "@{u}..HEAD").stdout.strip() or 0)
    remote = git(root, "remote").stdout.split()
    return {
        "branch": branch,
        "live": branch == LIVE_BRANCH,
        "changes": len(changes),
        "contentChanges": len([l for l in changes if l[3:].startswith("content")]),
        "ahead": ahead,
        "hasRemote": bool(remote),
        "upstream": upstream.stdout.strip() if upstream.returncode == 0 else None,
    }


def publish(root: Path) -> dict:
    log: list[str] = []

    def run(*args):
        r = git(root, *args)
        log.append(f"$ git {' '.join(args)}")
        out = (r.stdout + r.stderr).strip()
        if out:
            log.append(out)
        return r

    st = status(root)
    if st["changes"]:
        run("add", "-A", "--", *PATHS)
        r = run("commit", "-m", COMMIT_MESSAGE, "--", *PATHS)
        if r.returncode != 0:
            return {"ok": False, "error": "Non sono riuscito a creare il commit.", "log": log}
    elif not st["ahead"]:
        return {"ok": True, "nothing": True, "message": "Non c'è niente di nuovo da pubblicare.", "log": log}

    if not st["hasRemote"]:
        return {"ok": False, "error": "Il repository non è collegato a GitHub (manca il remote).", "log": log}

    if st["upstream"]:
        r = run("pull", "--rebase", "--autostash")
        if r.returncode != 0:
            run("rebase", "--abort")
            return {"ok": False, "log": log, "error":
                    "Online ci sono modifiche nuove che non riesco a unire in automatico con le tue. "
                    "Le tue modifiche sono salve in locale (commit «Nuovo upload»): chiedi aiuto prima di riprovare."}
        r = run("push")
    else:
        r = run("push", "-u", "origin", st["branch"])
    if r.returncode != 0:
        return {"ok": False, "log": log, "error":
                "Il push non è riuscito: controlla la connessione e l'accesso a GitHub. Le modifiche sono salve in locale."}
    sha = git(root, "rev-parse", "--short", "HEAD").stdout.strip()
    msg = "Pubblicato! Il sito online si aggiorna entro un paio di minuti." if st["live"] else \
        f"Inviato sul branch «{st['branch']}»: il sito online cambia solo con il branch {LIVE_BRANCH}."
    return {"ok": True, "message": msg, "commit": sha, "log": log}


def pull(root: Path) -> dict:
    """Scarica le modifiche fatte altrove (es. da un altro computer) prima di lavorare."""
    st = status(root)
    if not st["upstream"]:
        return {"ok": True, "message": "Nessun branch online da cui aggiornare.", "log": []}
    r = git(root, "pull", "--rebase", "--autostash")
    log = [f"$ git pull --rebase --autostash", (r.stdout + r.stderr).strip()]
    if r.returncode != 0:
        git(root, "rebase", "--abort")
        return {"ok": False, "error": "Aggiornamento non riuscito: ci sono modifiche in conflitto.", "log": log}
    return {"ok": True, "message": "Aggiornato.", "log": log}
