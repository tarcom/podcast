# -*- coding: utf-8 -*-
"""HTPC-cron hvert 10. minut (run_tick.sh). To ting, hver for sig:

1. Opdatér ALLE feeds på serveren, så køen er frisk, før appen overhovedet åbnes. Appen
   tjekker stadig selv ved åbning (den skal virke uden denne cron), men finder så som regel
   intet forældet. episodes.refresh tager højst 8 feeds pr. kald, så vi kalder til den er tom.
2. Send de torrents, qBittorrent har gjort færdige de sidste 7 dage, til torrent.ingest. Det
   er idempotent (nøglen er torrentens hash), så der sendes det samme hver gang — det der er
   nyt, er det serveren svarer med i `added`.
3. Send de DR TV-afsnit, drtv_hent.py har lagt i Torrents de sidste 7 dage, samme vej. De står
   i appen som torrents med navnet på mappen; "hashen" er sha1('drtv:' + DR's afsnits-id).
4. Ryd dubletter i afsnits-cachen (episodes.dedupe): samme lyd-URL under to id'er, som Podcast
   Index-fallbacken lavede, når et RSS fejlede. Fallbacken er rettet 2026-11-16; det her er
   sikkerhedsnettet, og det skriver kun i loggen, når det har fjernet noget.

Kun standardbiblioteket. Skriver kun til loggen når der skete noget, eller noget fejlede.
"""
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

# PODCAST_API: test/test_vodcast.py peger den på en lokal kopi af API'et mod engangsbasen.
API = os.environ.get("PODCAST_API", "https://aogj.com/podcast/api/index.php")
DEV = "allan-main"
UA = "AllDKPodcasts/1.0"  # simply/one.com's WAF afviser urllib's egen user-agent
QBT = "http://localhost:8080/api/v2/torrents/info?filter=completed"  # WebUI\LocalHostAuth=false
CONFIG = Path(__file__).resolve().parent.parent / "api" / "config.php"
MAX_AGE = 300          # 5 min (serverens minimum): 540 sprang feeds over, som appen havde hentet 8 min. før
PER_CALL = 8           # = PODCAST_MAX_REFRESH_PER_CALL i podcast_store.php
TORRENT_DAYS = 7
DRTV_STATE = Path(__file__).resolve().parent / "drtv_hentet.json"  # skrives af drtv_hent.py
TORRENTS = Path("/5TB_DISK/Torrents")


def log(msg):
    print(f"{datetime.now():%Y-%m-%d %H:%M} {msg}", flush=True)


def call(action, body=None, **params):
    params["action"] = action
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        API + "?" + urllib.parse.urlencode(params), data=data,
        method="POST" if body is not None else "GET",
        headers={"User-Agent": UA, "Content-Type": "application/json"})
    for forsoeg in range(4):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            # Varnish foran one.com svarer 429 ved mange kald i træk
            if e.code != 429 or forsoeg == 3:
                # API'et lægger årsagen i `details` — uden den er en 500 umulig at fejlsøge
                raise RuntimeError(f"{action}: HTTP {e.code} {e.read()[:300]!r}") from None
            time.sleep(5)


def refresh_feeds():
    feeds = inserted = 0
    for _ in range(10):
        res = call("episodes.refresh", deviceId=DEV, maxAge=MAX_AGE)
        feeds += int(res.get("feeds", 0))
        inserted += int(res.get("inserted", 0))
        if int(res.get("feeds", 0)) < PER_CALL:
            break
        time.sleep(1)
    if inserted:
        log(f"feeds: {inserted} nye afsnit ({feeds} feeds tjekket)")


def ingest_key():
    m = re.search(r"'ingest_key'\s*=>\s*'([0-9a-f]{32,})'", CONFIG.read_text())
    if not m:
        raise RuntimeError(f"ingen ingest_key i {CONFIG}")
    return m.group(1)


def send_torrents():
    with urllib.request.urlopen(QBT, timeout=20) as r:
        alle = json.load(r)
    graense = time.time() - TORRENT_DAYS * 86400
    nye = [
        {"hash": t.get("infohash_v1") or t["hash"], "name": t["name"],
         "size": int(t.get("size") or t.get("total_size") or 0),
         "completedAt": int(t["completion_on"])}
        for t in alle
        if int(t.get("completion_on") or 0) > graense and int(t.get("amount_left") or 0) == 0
    ]
    if not nye:
        return
    res = call("torrent.ingest", {"key": ingest_key(), "torrents": nye})
    for navn in res.get("added", []):
        log(f"torrent: {navn}")


def send_drtv():
    if not DRTV_STATE.exists():
        return
    graense = time.time() - TORRENT_DAYS * 86400
    nye = [
        {"hash": hashlib.sha1(f"drtv:{ep_id}".encode()).hexdigest(), "name": p["mappe"],
         "size": int(p.get("size") or 0), "completedAt": int(p["hentet"])}
        for ep_id, p in json.loads(DRTV_STATE.read_text()).items()
        if p.get("mappe") and int(p["hentet"]) > graense and (TORRENTS / p["mappe"]).is_dir()
    ]
    if not nye:
        return
    res = call("torrent.ingest", {"key": ingest_key(), "torrents": nye})
    for navn in res.get("added", []):
        log(f"drtv: {navn}")


def dedupe():
    res = call("episodes.dedupe", {"key": ingest_key()})
    if int(res.get("removed", 0)):
        log(f"dubletter: {res['removed']} afsnit fjernet, {res.get('movedState', 0)} lyttetilstande flyttet")


if __name__ == "__main__":
    for opgave in (refresh_feeds, send_torrents, send_drtv, dedupe):
        try:
            opgave()
        except Exception as e:  # den ene må ikke vælte den anden
            log(f"{opgave.__name__} FEJL: {e!r}")
