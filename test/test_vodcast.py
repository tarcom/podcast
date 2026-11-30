# -*- coding: utf-8 -*-
"""Test af vodcasts (api/video.php + scraper/vodcast.py) mod engangsbasen podcast_toer på HTPC,
ikke mod aogj.com. Se CLAUDE.md (afsnittet om drpodcast.nu) for hvordan basen oprettes.

Kør på HTPC:  scraper/.venv/bin/python test/test_vodcast.py

En kopi af api/ serveres med `php -S` og en config.php, der bruger den rigtige men peger databasen
på podcast_toer. Fire af Allans rigtige podcasts og deres cachede afsnit hentes fra den live app
og lægges ind; så kører vodcast.py mod den lokale kopi (og det rigtige YouTube). Testen kræver:
de kendte vodcasts får de rigtige videoer, en podcast uden video får ingen, "Forkert video"
skjuler videoen og får den aldrig tilbage, nøglen tjekkes, og en kørsel nummer to ændrer intet.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROD = Path(__file__).resolve().parent.parent
PORT = 8574
LOKAL = f"http://127.0.0.1:{PORT}/index.php"
LIVE = "https://aogj.com/podcast/api/index.php"
DEV = "allan-main"  # lokal base, så det er ikke Allans rigtige data
STORE_PENGE, STENO, MACRO, GENSTART = 5046712, 8075582, 6431466, 270399
FEEDS = [STORE_PENGE, STENO, MACRO, GENSTART]
UA = {"User-Agent": "AllDKPodcasts/1.0", "Content-Type": "application/json"}

fejl = 0


def kraev(ok, besked):
    global fejl
    print(("  ok: " if ok else "  FEJL: ") + besked, flush=True)
    if not ok:
        fejl += 1


def kald(base, action, body=None, **params):
    params["action"] = action
    req = urllib.request.Request(base + "?" + urllib.parse.urlencode(params),
                                 data=json.dumps(body).encode() if body is not None else None,
                                 method="POST" if body is not None else "GET", headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


SEED_PHP = r"""<?php
$d = json_decode(stream_get_contents(STDIN), true);
$pdo = new PDO('mysql:host=127.0.0.1;dbname=podcast_toer;charset=utf8mb4', 'podtest', 'podtest',
               [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION]);
$fav = $pdo->prepare('INSERT INTO podcast_favorites (device_id, feed_id, title, image, author, language, feed_url, added_via, priority, last_fetched)
                      VALUES (:dev, :feed, :title, :image, :author, :language, :url, :via, :prio, NOW())');
$ep = $pdo->prepare('INSERT INTO podcast_episodes (feed_id, episode_id, title, description, published_at, audio_url, link_url, image, duration_sec)
                     VALUES (:feed, :ep, :title, "", :pub, :audio, :link, :image, :dur)');
foreach ($d['favoritter'] as $f) {
    $fav->execute(['dev' => $d['dev'], 'feed' => $f['feed_id'], 'title' => $f['title'], 'image' => $f['image'] ?? '',
                   'author' => $f['author'] ?? '', 'language' => $f['language'] ?? '', 'url' => $f['feed_url'] ?? '',
                   'via' => $f['added_via'] ?? 'search', 'prio' => (int) ($f['priority'] ?? 0)]);
}
foreach ($d['afsnit'] as $e) {
    $ep->execute(['feed' => $e['feed_id'], 'ep' => $e['episode_id'], 'title' => $e['title'], 'pub' => $e['published_at'],
                  'audio' => $e['audio_url'] ?: null, 'link' => $e['link_url'] ?: null, 'image' => $e['image'] ?: null,
                  'dur' => (int) $e['duration_sec']]);
}
echo count($d['favoritter']) . ' favoritter, ' . count($d['afsnit']) . " afsnit\n";
"""

SQL = r"""<?php
$pdo = new PDO('mysql:host=127.0.0.1;dbname=podcast_toer;charset=utf8mb4', 'podtest', 'podtest',
               [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION, PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC]);
$sql = stream_get_contents(STDIN);
if (str_starts_with(trim($sql), 'SELECT')) { echo json_encode($pdo->query($sql)->fetchAll()); } else { $pdo->exec($sql); echo '[]'; }
"""


def php(kode, stdin=""):
    r = subprocess.run(["php", "-r", "?>" + kode], input=stdin, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr or r.stdout)
    return r.stdout


def sql(s):
    return json.loads(php(SQL, s) or "[]")


def vodcast(tmp):
    env = dict(os.environ, PODCAST_API=LOKAL, VODCAST_STATE=str(tmp / "vodcast.json"))
    r = subprocess.run([str(ROD / "scraper" / ".venv" / "bin" / "python"), "vodcast.py"], cwd=ROD / "scraper",
                       env=env, capture_output=True, text=True, timeout=900)
    kraev(r.returncode == 0, f"vodcast.py kørte (exit {r.returncode}) {r.stderr[-400:]}")
    return r.stdout


def videoer(feed):
    _, d = kald(LOKAL, "episodes.feed", deviceId=DEV, id=feed)
    return {int(e["episode_id"]): (e.get("video_id"), e["title"]) for e in d.get("items", [])}


def main():
    tmp = Path(tempfile.mkdtemp(prefix="vodcast-test-"))
    api = tmp / "api"
    api.mkdir()
    for f in (ROD / "api").glob("*.php"):
        if f.name != "config.php":
            shutil.copy(f, api / f.name)
    (api / "config.php").write_text(
        "<?php\n$c = require '" + str(ROD / "api" / "config.php") + "';\n"
        "$c['database'] = ['host' => '127.0.0.1', 'port' => 3306, 'name' => 'podcast_toer', 'user' => 'podtest',\n"
        "                  'password' => 'podtest', 'charset' => 'utf8mb4'];\nreturn $c;\n")
    server = subprocess.Popen(["php", "-S", f"127.0.0.1:{PORT}", "-t", str(api)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1)
        print("Forbereder engangsbasen")
        sql("DROP TABLE IF EXISTS podcast_videos, podcast_episode_state, podcast_episodes, podcast_favorites")
        s, d = kald(LOKAL, "migrate")
        kraev(s == 200 and d.get("status"), "migrate opretter tabellerne (også podcast_videos)")
        s, d = kald(LOKAL, "migrate")
        kraev(s == 200 and d.get("status"), "migrate kan køres igen")

        _, favs = kald(LIVE, "favorites.list", deviceId="allan-main")
        favs = [f for f in favs["items"] if int(f["feed_id"]) in FEEDS]
        afsnit = []
        for f in FEEDS:
            _, d = kald(LIVE, "episodes.feed", deviceId="allan-main", id=f)
            afsnit += d["items"]
        print("  " + php(SEED_PHP, json.dumps({"dev": DEV, "favoritter": favs, "afsnit": afsnit})).strip())

        print("Første kørsel")
        ud = vodcast(tmp)
        print("\n".join("    " + l for l in ud.splitlines()))
        steno = videoer(STENO)
        skralde = next((k for k, (_, t) in steno.items() if "Skraldegate" in t), None)
        kraev(skralde is not None and steno[skralde][0] == "m5iQlg9fUuw",
              "Steno & Rosenvold: 'Skraldegate …' fik videoen m5iQlg9fUuw")
        sp = videoer(STORE_PENGE)
        told = next((v for v, t in sp.values() if t == "Trumps nye toldbombe"), None)
        kraev(told == "ZiYrEFZlT_I", "Store Penge: 'Trumps nye toldbombe' fik videoen ZiYrEFZlT_I")
        mm = videoer(MACRO)
        signal = next((v for v, t in mm.values() if t.startswith("The Economy Is Sending a Surprising Signal")), None)
        kraev(signal == "by_7k0EZpdE", "Macro Mondays: fælles video fra Real Vision (fundet ved søgning på afsnittet)")
        kraev(not any(v for v, _ in videoer(GENSTART).values()), "Genstart (ingen video) fik ingen")
        alle = [v for f in FEEDS for v, _ in videoer(f).values() if v]
        kraev(len(alle) == len(set(alle)), f"ingen video er brugt to gange ({len(alle)} i alt)")
        kraev(all(re.fullmatch(r"[A-Za-z0-9_-]{11}", v) for v in alle), "alle video-id'er har YouTubes form")
        _, ny = kald(LOKAL, "episodes.newest", deviceId=DEV)
        kraev(any(e.get("video_id") == "m5iQlg9fUuw" for e in ny["items"]), "køen (episodes.newest) sender video_id med")

        print("Forkert video")
        s, d = kald(LOKAL, "video.reject", {"deviceId": DEV, "feedId": STENO, "episodeId": skralde})
        kraev(s == 200 and d.get("updated") == 1, "video.reject markerer den")
        kraev(videoer(STENO)[skralde][0] is None, "den afviste video er væk fra afsnittet")
        ud = vodcast(tmp)
        kraev(videoer(STENO)[skralde][0] is None, "og kommer ikke igen, når vodcast.py kører")
        st = json.loads((tmp / "vodcast.json").read_text())
        kraev("m5iQlg9fUuw" in st.get("afvist", {}).get(str(skralde), []), "vodcast.py husker den afviste")
        r = sql(f"SELECT afvist, video_id FROM podcast_videos WHERE feed_id = {STENO} AND episode_id = {skralde}")
        kraev(r == [{"afvist": 1, "video_id": "m5iQlg9fUuw"}], "rækken står stadig som afvist")

        print("Nøgle og indhold")
        s, _ = kald(LOKAL, "video.ingest", {"key": "forkert", "videos": []})
        kraev(s == 403, "forkert nøgle afvises (403)")
        sys.path.insert(0, str(ROD / "scraper"))
        from tick import ingest_key
        s, d = kald(LOKAL, "video.ingest", {"key": ingest_key(), "videos": [
            {"feedId": STENO, "episodeId": 1, "videoId": "ikke et id"},
            {"feedId": 0, "episodeId": 2, "videoId": "m5iQlg9fUuw"}]})
        kraev(s == 200 and d.get("added") == [], "ugyldige video-id'er og feeds ignoreres")
        s, d = kald(LOKAL, "video.ingest", {"key": ingest_key(), "videos": [
            {"feedId": STORE_PENGE, "episodeId": next(k for k, (v, _) in videoer(STORE_PENGE).items() if v == told),
             "videoId": told}]})
        kraev(s == 200 and d.get("added") == [] and d.get("afviste") == [], "en kendt video sendt igen ændrer intet")

        print("Tredje kørsel")
        foer = sql("SELECT feed_id, episode_id, video_id, afvist FROM podcast_videos ORDER BY feed_id, episode_id")
        ud = vodcast(tmp)
        efter = sql("SELECT feed_id, episode_id, video_id, afvist FROM podcast_videos ORDER BY feed_id, episode_id")
        kraev(foer == efter, "en kørsel uden nye afsnit ændrer intet")
        kraev("->" not in ud, "og logger ingen nye par")
    finally:
        server.terminate()
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{'ALT OK' if not fejl else f'{fejl} FEJL'}")
    sys.exit(1 if fejl else 0)


if __name__ == "__main__":
    main()
