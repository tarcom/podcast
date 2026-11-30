# -*- coding: utf-8 -*-
"""HTPC-cron hver halve time (run_vodcast.sh): finder YouTube-udgaven (vodcasten) af de nyeste
podcastafsnit, så appen kan tilbyde "Se video" ved siden af "Afspil".

Feedsene linker næsten aldrig til videoen (målt 2026-11-28: 2 af 30 favoritter), så:

1. Hver podcast får én YouTube-kanal. Den findes ved at søge på podcastens navn + titlen på dens
   nyeste afsnit (yt-dlp `ytsearch`); kanalen bag et hit, der passer på titel OG længde, er
   podcastens. Findes ingen, prøves igen efter SOEG_IGEN med de dengang nyeste afsnit
   (YouTubes søgning svarer en sjælden gang tomt).
   `vodcast_kanaler.json` (i git) kan låse en kanal eller "ingen" for en podcast, hvis søgningen
   tager fejl.
2. Kanalens nyeste videoer (yt-dlp --flat-playlist: titel, længde og en cirka-dato) holdes op mod
   podcastens afsnit fra de sidste DAGE dage, der ikke har en video endnu. Titlen skal ligne,
   længden skal passe, og datoen må ikke være langt fra (se `passer`).
3. Parrene sendes til video.ingest (samme nøgle som torrent.ingest). Serveren husker dem; en
   video, der er meldt forkert i appen (video.reject), sendes aldrig igen for det afsnit.

`--proev`: vis hvad der ville blive parret, uden at sende noget.
Kun standardbiblioteket + yt-dlp fra .venv (samme som drtv_hent.py).
"""
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

from tick import DEV, call, ingest_key, log

HER = Path(__file__).resolve().parent
YTDLP = str(HER / ".venv" / "bin" / "yt-dlp")
STATE = Path(os.environ.get("VODCAST_STATE", HER / "vodcast.json"))  # gitignoreret: kanaler, afviste, søgte
LAAST = HER / "vodcast_kanaler.json"    # i git: {"<feed_id>": "UC…" | "ingen"}
DAGE = 21                               # afsnit ældre end det parres ikke
KANAL_VIDEOER = 60                      # så mange af kanalens nyeste videoer ses igennem
SOEG_IGEN = 86400                       # en podcast uden kanal søges igen efter et døgn
IKKE_PODCAST = {"drtv", "viaplay", "podimo"}

# Ord der ikke siger noget om, hvilket afsnit det er.
STOP = {
    "og", "i", "på", "med", "til", "om", "af", "er", "en", "et", "det", "de", "at", "den", "for",
    "the", "a", "an", "of", "to", "and", "in", "is", "with", "w", "on", "at", "vs",
    "ep", "afsnit", "episode", "podcast", "del", "part", "full", "video", "vodcast",
}


def ord_i(tekst):
    t = unicodedata.normalize("NFKC", tekst or "").lower()
    t = re.sub(r"[^\w\s]", " ", t)  # \w tager æøå med
    return {w for w in t.split() if w not in STOP and (len(w) > 1 or w.isdigit())}


def titel_score(ep_titel, video_titel, podcast):
    """Hvor stor en del af afsnittets ord står i videoens titel (0-1)? Podcastens eget navn tæller
    ikke ("Signe Moldes Roadshow: …"). Et fælles afsnitsnummer ("Afsnit 244" / "#244") tæller
    som et godt hit, fordi nogle podcasts kun har nummeret som titel."""
    a = ord_i(ep_titel) - ord_i(podcast)
    b = ord_i(video_titel)
    if not a:
        return 0.0
    score = len(a & b) / len(a)
    tal = {w for w in a if w.isdigit() and len(w) >= 2}
    if tal & b:
        score = max(score, 0.7)
    return score


def laengde_ok(ep_sek, video_sek, slip=0.12):
    """Lyden kan have reklamer sat ind (Omny, Acast), så der er luft: 3 min. eller 12 %."""
    if not ep_sek or not video_sek:
        return None
    return abs(ep_sek - video_sek) <= max(180, slip * ep_sek)


def dato_ok(ep_ts, video_ts, nu):
    """YouTube-listen giver kun en cirka-dato ("for 2 uger siden"), og jo ældre videoen er, jo
    grovere er den. Så: 4 døgn eller 30 % af videoens alder."""
    if not ep_ts or not video_ts:
        return True
    return abs(ep_ts - video_ts) <= max(4 * 86400, 0.3 * max(0, nu - video_ts))


def passer(ep, video, podcast, nu):
    """Score (0-1) for at videoen ER afsnittet, eller 0, hvis den ikke er det."""
    vd = int(video.get("duration") or 0)
    ed = int(ep.get("duration_sec") or 0)
    if vd and vd < 300 and ed >= 600:
        return 0.0  # shorts, klip og teasere
    if not dato_ok(int(ep.get("published_at") or 0), video.get("timestamp"), nu):
        return 0.0
    s = titel_score(ep.get("title", ""), video.get("title", ""), podcast)
    lok = laengde_ok(ed, vd)
    if lok and s >= 0.6:
        return s
    if lok is None and s >= 0.85:
        return s  # ingen længde at gå efter: kræv næsten samme titel
    if s >= 0.9 and laengde_ok(ed, vd, slip=0.3):
        return s * 0.95  # samme titel, men længden er skævere (mange reklamer i lyden)
    return 0.0


def ytdlp(*args, timeout=180):
    r = subprocess.run([YTDLP, "--flat-playlist", "-J", "--no-warnings", *args],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"yt-dlp {args[-1]}: {r.stderr.strip()[-300:]}")
    return json.loads(r.stdout).get("entries") or []


_lister = {}


def kanal_videoer(kanal):
    """Kanalens nyeste videoer, højst én gang pr. kørsel (B.T.'s kanal bruges af to podcasts)."""
    if kanal not in _lister:
        _lister[kanal] = [v for v in ytdlp("--playlist-end", str(KANAL_VIDEOER),
                                           "--extractor-args", "youtubetab:approximate_date",
                                           f"https://www.youtube.com/channel/{kanal}/videos") if v.get("id")]
    return _lister[kanal]


def video_kanal(video_id):
    """Kanalen bag én video. Søgeresultatet har ingen kanal, når to kanaler har lagt videoen op
    sammen ("Real Vision and The Geopolitical Edge" — Macro Mondays), så den slås op for sig."""
    r = subprocess.run([YTDLP, "-J", "--no-warnings", "--skip-download", "--no-playlist",
                        f"https://www.youtube.com/watch?v={video_id}"],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return None, ""
    d = json.loads(r.stdout)
    return d.get("channel_id"), d.get("channel") or ""


def i_kendte(fav, afsnit, kendte, nu):
    """Ligger podcasten på en kanal, vi allerede kender? B.T. Valgkamp ligger på B.T.'s kanal ligesom
    Borgerlig Tabloid, og YouTubes søgning svarer ikke ens fra gang til gang."""
    for kanal, navn in kendte.items():
        try:
            videoer = kanal_videoer(kanal)
        except Exception:
            continue
        for ep in afsnit[:3]:
            for v in videoer:
                if passer(ep, v, fav["title"], nu) >= 0.8:
                    return {"id": kanal, "navn": navn, "fundet": int(nu), "via": f"{v['id']} {v.get('title', '')[:80]}"}
    return None


def soeg_kanal(fav, afsnit, nu):
    """Søg på podcastens navn + titlen på et af de to nyeste afsnit. Kanalen bag det bedste hit,
    der passer på titel og længde, er podcastens."""
    for ep in afsnit[:2]:
        q = f"{fav['title']} {ep['title']}"[:150]
        bedst = None
        for v in ytdlp(f"ytsearch10:{q}", timeout=120):
            s = passer(ep, v, fav["title"], nu)
            if s >= 0.7 and laengde_ok(int(ep.get("duration_sec") or 0), int(v.get("duration") or 0)) is not False:
                if not bedst or s > bedst[0]:
                    bedst = (s, v)
        if not bedst:
            continue
        v = bedst[1]
        kanal, navn = v.get("channel_id"), v.get("channel") or ""
        if not kanal:
            kanal, navn = video_kanal(v["id"])
        if kanal:
            return {"id": kanal, "navn": navn, "fundet": int(nu), "via": f"{v['id']} {v.get('title', '')[:80]}"}
    return None


def laes(sti, standard):
    try:
        return json.loads(sti.read_text())
    except (FileNotFoundError, ValueError):
        return standard


def find_kanaler(behov, kanaler, laast, nu):
    """Kanal til de podcasts, der ikke har én (eller hvis "ingen" er over SOEG_IGEN gammel). I tre
    runder, så en kanal, søgningen finder til én podcast, også kan bruges af en anden i samme
    kørsel: kendte kanaler, så søgning, så de kendte igen."""
    def kendte():
        k = {x["id"]: x.get("navn", "") for x in kanaler.values() if x.get("id")}
        k.update({x: "" for x in laast.values() if x != "ingen" and x not in k})
        return k

    def fandt(fav, k):
        kanaler[str(fav["feed_id"])] = k
        log(f"vodcast: {fav['title']} er kanalen {k['navn'] or k['id']} ({k['id']})")

    rest = []
    for fav, afsnit in behov:
        k = i_kendte(fav, afsnit, kendte(), nu)
        if k:
            fandt(fav, k)
        else:
            rest.append((fav, afsnit))
    stadig = []
    for fav, afsnit in rest:
        try:
            k = soeg_kanal(fav, afsnit, nu)
        except Exception as e:
            log(f"vodcast: søgning efter {fav['title']} fejlede: {e}")
            continue  # prøv igen næste gang
        if k:
            fandt(fav, k)
        else:
            stadig.append((fav, afsnit))
    for fav, afsnit in stadig:
        k = i_kendte(fav, afsnit, kendte(), nu)
        if k:
            fandt(fav, k)
        else:
            kanaler[str(fav["feed_id"])] = {"ingen": int(nu)}


def par(fav, afsnit, videoer, afvist, nu):
    """Afsnit uden video ↔ kanalens videoer. Grådigt efter score, så én video aldrig bliver to afsnit."""
    kandidater = []
    for e in afsnit:
        if e.get("video_id"):
            continue
        nej = set(afvist.get(str(e["episode_id"]), []))
        for v in videoer:
            if v["id"] in nej:
                continue
            s = passer(e, v, fav["title"], nu)
            if s:
                kandidater.append((s, e, v))
    brugt_ep, brugt_v, ud = set(), set(), []
    for s, e, v in sorted(kandidater, key=lambda x: -x[0]):
        if e["episode_id"] in brugt_ep or v["id"] in brugt_v:
            continue
        brugt_ep.add(e["episode_id"])
        brugt_v.add(v["id"])
        ud.append({"feedId": int(fav["feed_id"]), "episodeId": int(e["episode_id"]),
                   "videoId": v["id"], "durationSec": int(v.get("duration") or 0),
                   "title": v.get("title", ""), "_podcast": fav["title"], "_ep": e["title"],
                   "_score": round(s, 2)})
    return ud


def soeg_afsnit(fav, e, kanal, afvist, nu):
    """Sidste udvej for et afsnit, kanalens liste ikke havde: Real Vision (Macro Mondays) lægger
    så mange videoer op, at KANAL_VIDEOER ikke rækker en uge tilbage. Søg på afsnittet selv, og
    tag kun et hit fra podcastens egen kanal (eller en fælles video uden kanal, hvis titlen er
    næsten den samme)."""
    nej = set(afvist.get(str(e["episode_id"]), []))
    bedst = None
    for v in ytdlp(f"ytsearch6:{fav['title']} {e['title']}"[:160], timeout=120):
        if v["id"] in nej or v.get("channel_id") not in (kanal, None):
            continue
        s = passer(e, v, fav["title"], nu)
        if s >= (0.8 if v.get("channel_id") else 0.9) and (not bedst or s > bedst[0]):
            bedst = (s, v)
    if not bedst:
        return None
    s, v = bedst
    return {"feedId": int(fav["feed_id"]), "episodeId": int(e["episode_id"]),
            "videoId": v["id"], "durationSec": int(v.get("duration") or 0),
            "title": v.get("title", ""), "_podcast": fav["title"], "_ep": e["title"],
            "_score": round(s, 2)}


def main(proev=False):
    nu = time.time()
    state = laes(STATE, {})
    kanaler = state.setdefault("kanaler", {})
    afvist = state.setdefault("afvist", {})  # {episode_id: [video_id, …]}
    # {episode_id: [tidspunkter]}: hvornår afsnittet er søgt op for sig (soeg_afsnit), højst to
    # gange, med et døgn imellem. Ryddes, når afsnittet er ældre end DAGE.
    soegt = {k: v for k, v in state.get("soegt", {}).items() if nu - v[0] < (DAGE + 2) * 86400}
    state["soegt"] = soegt
    laast = {k: v for k, v in laes(LAAST, {}).items() if not k.startswith("_")}
    favoritter = [f for f in call("favorites.list", deviceId=DEV)["items"]
                  if f.get("added_via") not in IKKE_PODCAST and int(f["feed_id"]) > 0]

    data = []  # (fav, nyeste afsnit med lyd fra de sidste DAGE dage)
    for fav in favoritter:
        alle = call("episodes.feed", deviceId=DEV, id=fav["feed_id"]).get("items") or []
        afsnit = sorted((e for e in alle if e.get("audio_url")
                         and nu - DAGE * 86400 < int(e.get("published_at") or 0) <= nu + 600),
                        key=lambda e: -int(e["published_at"]))
        if afsnit:
            data.append((fav, afsnit))

    def skal_soeges(fid):
        k = kanaler.get(fid)
        return fid not in laast and (not k or (k.get("ingen") and nu - k["ingen"] > SOEG_IGEN))

    find_kanaler([(f, a) for f, a in data if skal_soeges(str(f["feed_id"]))], kanaler, laast, nu)

    nye = []
    for fav, afsnit in data:
        fid = str(fav["feed_id"])
        kanal = laast.get(fid) or (kanaler.get(fid) or {}).get("id")
        if not kanal or kanal == "ingen" or all(e.get("video_id") for e in afsnit):
            continue
        try:
            videoer = kanal_videoer(kanal)
        except Exception as e:
            log(f"vodcast: kanalen {kanal} ({fav['title']}) fejlede: {e}")
            continue
        fundne = par(fav, afsnit, videoer, afvist, nu)
        nye += fundne
        brugt = {n["videoId"] for n in fundne}
        parret = {n["episodeId"] for n in fundne}
        for e in afsnit:
            eid = str(e["episode_id"])
            tider = soegt.get(eid, [])
            # Først når afsnittet er et par timer gammelt (videoen kommer ofte lidt efter lyden),
            # og så igen et døgn senere. Ikke mere: de fleste afsnit findes i kanalens liste.
            if (e.get("video_id") or int(eid) in parret or len(tider) >= 2
                    or nu - int(e["published_at"]) < 3 * 3600 or (tider and nu - tider[-1] < 86400)):
                continue
            soegt[eid] = tider + [int(nu)]
            try:
                n = soeg_afsnit(fav, e, kanal, afvist, nu)
            except Exception as ex:
                log(f"vodcast: søgning efter {fav['title']}: {e['title']} fejlede: {ex}")
                continue
            if n and n["videoId"] not in brugt:
                brugt.add(n["videoId"])
                nye.append(n)

    if proev:
        for n in nye:
            print(f"{n['_score']:.2f}  {n['_podcast'][:24]:24}  {n['_ep'][:55]:55} -> {n['videoId']} {n['title'][:60]}")
        print(json.dumps({k: v for k, v in kanaler.items() if v.get("id")}, ensure_ascii=False, indent=1))
        return
    if nye:
        res = call("video.ingest", {"key": ingest_key(),
                                    "videos": [{k: v for k, v in n.items() if not k.startswith("_")} for n in nye]})
        for x in res.get("afviste", []):
            liste = afvist.setdefault(str(x["episodeId"]), [])
            if x["videoId"] not in liste:
                liste.append(x["videoId"])
        tilfoejet = {int(x) for x in res.get("added", [])}
        for n in nye:
            if n["episodeId"] in tilfoejet:
                log(f"vodcast: {n['_podcast']}: {n['_ep']} -> {n['videoId']}")
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(proev="--proev" in sys.argv)
