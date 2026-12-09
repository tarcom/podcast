# -*- coding: utf-8 -*-
"""HTPC-cron hver halve time (run_drtv.sh): henter nye afsnit af de DR TV-programmer, der følges i
appen, som video til /5TB_DISK/Torrents/<Program>.<dato>.<titel>/. Så ligger de mellem
torrents i Kodi, og tick.py sender dem til appens 🧲 Torrent.

- Programmerne er favoritterne med added_via 'drtv' (Debatten, Deadline, Kommissionen …).
  Robinson er Viaplay og kopibeskyttet, så den kommer ikke med.
- Afsnitslisten er appens egen cache (episodes.feed), som tick.py holder frisk hvert 10. min.
- Kun afsnit udgivet de sidste DAGE dage. Hentede står i drtv_hentet.json, så et afsnit,
  oprydning.py har slettet, ikke hentes igen; et afsnit der fejler, opgives efter MAX_FORSOEG.
- Bedste opløsning (DR's egne programmer er uden DRM, op til 1080p50), ingen undertekster.
  Hentes i /5TB_DISK/.drtv-tmp og flyttes først ind i Torrents, når filen er færdig, så hverken
  Kodi eller appen ser en halv fil.
- Stream-adressen slås op i DR's API med afsnittets nummer fra linket (dr_stream), og yt-dlp
  henter kun HLS-streamen. yt-dlp's eget DR-modul læser id'et på DR-siden, og det er et UUID
  siden ca. 2026-10-30, som API'et afviser med 400 (yt-dlp issue #17979 / PR #17980).
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

API = "https://aogj.com/podcast/api/index.php"
DEV = "allan-main"
UA = "AllDKPodcasts/1.0"  # simply/one.com's WAF afviser urllib's egen user-agent
DISK = "/5TB_DISK"
TORRENTS = Path(DISK) / "Torrents"
TMP = Path(DISK) / ".drtv-tmp"  # samme disk, så flytningen er et rename; uden for Torrents
STATE = Path(__file__).resolve().parent / "drtv_hentet.json"
YTDLP = Path(sys.executable).parent / "yt-dlp"
DAGE = 7
MAX_FORSOEG = 6
MIN_FRI = 50 * 10**9  # oprydning.py holder 500 GB fri; det her er kun nødbremsen
# DR's egne API'er, de samme som yt-dlp's DR-modul bruger
DR_TOKEN = "https://isl.dr-massive.com/api/authorization/anonymous-sso"
DR_VIDEOS = "https://production.dr-massive.com/api/account/items/{}/videos"


def log(msg):
    print(f"{datetime.now():%Y-%m-%d %H:%M} {msg}", flush=True)


def call(action, **params):
    params["action"] = action
    req = urllib.request.Request(API + "?" + urllib.parse.urlencode(params),
                                 headers={"User-Agent": UA})
    for forsoeg in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            # Varnish foran one.com svarer 429 ved mange kald i træk
            if e.code != 429 or forsoeg == 3:
                raise RuntimeError(f"{action}: HTTP {e.code} {e.read()[:300]!r}") from None
            time.sleep(5)


def laes_state():
    try:
        return json.loads(STATE.read_text())
    except FileNotFoundError:
        return {}


def gem_state(state):
    # tick.py læser filen samtidig, så den skrives hel eller slet ikke
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    os.replace(tmp, STATE)


def drtv_id(link):
    m = re.search(r"/drtv/episode/[^?#]*_(\d+)", link or "")
    return m.group(1) if m else None


def mappenavn(titel, udgivet):
    """'Deadline: Drenge der hader piger' -> 'Deadline.2026-10-28.Drenge.der.hader.piger'"""
    program, _, rest = titel.partition(": ")
    s = " ".join(x for x in (program, f"{datetime.fromtimestamp(udgivet):%Y-%m-%d}", rest) if x)
    s = re.sub(r'[\\/:*?"<>|]', "", s)  # ikke tilladt i Windows/SMB
    s = re.sub(r"[\s.]+", ".", s.strip())
    return s[:150].strip(".")


def dr_json(url, **kw):
    with urllib.request.urlopen(urllib.request.Request(url, **kw), timeout=60) as r:
        return json.load(r)


def dr_stream(ep_id):
    """HLS-adressen til afsnittets almindelige udgave, slået op med DR's numeriske afsnits-id."""
    q = urllib.parse.urlencode({"device": "phone_android", "lang": "da", "supportFallbackToken": "true"})
    tokens = dr_json(f"{DR_TOKEN}?{q}", headers={"content-type": "application/json"},
                     data=json.dumps({"deviceId": str(uuid.uuid4()), "scopes": ["Catalog"],
                                      "optout": True}).encode())
    token = next(t["value"] for t in tokens if t.get("type") == "UserAccount")
    q = urllib.parse.urlencode({"delivery": "stream", "device": "web_browser", "ff": "idp,ldp,rpt",
                                "lang": "da", "resolution": "HD-1080", "sub": "Anonymous"})
    streams = dr_json(f"{DR_VIDEOS.format(ep_id)}?{q}", headers={"authorization": f"Bearer {token}"})
    # Kun StandardVideo: de andre udgaver er med oplæste undertekster, tegnsprog eller synstolkning
    for s in streams:
        if s.get("accessService") == "StandardVideo" and s.get("url"):
            return s["url"]
    raise RuntimeError(f"ingen StandardVideo hos DR: {[s.get('accessService') for s in streams]}")


class IkkeKlar(Exception):
    """DR har kun live-arkivet, og det vokser stadig. Prøv igen ved næste kørsel."""


def live_arkiv_slut(url):
    """Slut-tiden på DR's live-arkiv (master-archive.m3u8?...&endTime=), ellers None.

    Lige efter udsendelsen giver DR kun et vindue på 6 timer i live-arkivet. yt-dlp henter det
    som en live-stream, til endTime er nået, og ramte derfor timeouten på 3 timer hver gang,
    før det rigtige afsnit (VOD) blev hentet ved næste kørsel."""
    if "/hls/live/" not in url:
        return None
    m = re.search(r"[?&]endTime=(\d+)", url)
    return int(m.group(1)) if m else None


def koer(cmd, timeout):
    """subprocess.run med egen procesgruppe: ved timeout stoppes også ffmpeg, som yt-dlp har
    startet. Ellers blev ffmpeg ved med at skrive i en slettet fil (24/11-9/12 2026, 9 GB)."""
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    try:
        ud, fejl = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        raise
    return subprocess.CompletedProcess(cmd, p.returncode, ud, fejl)


def hent(ep_id, navn):
    url = dr_stream(ep_id)
    slut = live_arkiv_slut(url)
    if slut and slut > time.time():
        raise IkkeKlar()
    arbejde = TMP / navn
    shutil.rmtree(arbejde, ignore_errors=True)
    arbejde.mkdir(parents=True)
    r = koer(
        [str(YTDLP), "--quiet", "--no-warnings", "--no-progress",
         # Skulle et lydspor i streamen være oplæste undertekster ("SpokenSubtitles"), skal det ikke med
         "-f", "bv*[format_id!*=SpokenSubtitles]+ba[format_id!*=SpokenSubtitles]"
               "/b[format_id!*=SpokenSubtitles]",
         "--merge-output-format", "mp4",
         "--no-write-subs", "--no-embed-subs",  # ingen undertekster (Allans valg)
         "--concurrent-fragments", "4", "--retries", "10", "--fragment-retries", "10",
         "-o", str(arbejde / f"{navn}.%(ext)s"), url],
        timeout=3 * 3600)
    videoer = [f for f in arbejde.iterdir() if f.suffix in (".mp4", ".mkv")]
    if r.returncode != 0 or not videoer:
        shutil.rmtree(arbejde, ignore_errors=True)
        raise RuntimeError((r.stderr or r.stdout).strip()[-400:] or f"yt-dlp exit {r.returncode}")
    maal = TORRENTS / navn
    if maal.exists():
        maal = TORRENTS / f"{navn}.{ep_id}"
    os.rename(arbejde, maal)
    return maal, sum(f.stat().st_size for f in maal.iterdir())


def main():
    if not os.path.ismount(DISK) or not TORRENTS.is_dir():
        log(f"FEJL: {DISK} er ikke monteret")
        return
    TMP.mkdir(exist_ok=True)
    state = laes_state()
    nu = time.time()
    favoritter = [f for f in call("favorites.list", deviceId=DEV)["items"]
                  if f.get("added_via") == "drtv"]
    for fav in favoritter:
        afsnit = call("episodes.feed", deviceId=DEV, id=fav["feed_id"]).get("items") or []
        for ep in sorted(afsnit, key=lambda e: int(e.get("published_at") or 0)):
            udgivet = int(ep.get("published_at") or 0)
            ep_id = drtv_id(ep.get("link_url"))
            if not ep_id or not nu - DAGE * 86400 < udgivet <= nu:
                continue
            post = state.get(ep_id, {})
            if post.get("mappe") or post.get("forsoeg", 0) >= MAX_FORSOEG:
                continue
            s = os.statvfs(DISK)
            if s.f_bavail * s.f_frsize < MIN_FRI:
                log("FEJL: under 50 GB fri på disken — henter ikke")
                return
            try:
                maal, stoerrelse = hent(ep_id, mappenavn(ep["title"], udgivet))
            except IkkeKlar:
                continue  # tæller ikke som et forsøg; næste kørsel er om en halv time
            except Exception as e:
                post.update(titel=ep["title"], forsoeg=post.get("forsoeg", 0) + 1)
                state[ep_id] = post
                gem_state(state)
                log(f"FEJL {ep['title']} (forsøg {post['forsoeg']}/{MAX_FORSOEG}): {e}")
                continue
            state[ep_id] = {"titel": ep["title"], "mappe": maal.name,
                            "hentet": int(time.time()), "size": stoerrelse}
            gem_state(state)
            log(f"hentet: {maal.name} ({stoerrelse / 1e9:.1f} GB)")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"FEJL: {e!r}")
