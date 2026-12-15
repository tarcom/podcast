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
- **DR's nye platform (api.drtv-platform.dr.dk, fra ca. 2026-12-05) giver kun video til en
  logget ind bruger.** Det anonyme token, scriptet brugte før, findes ikke dér. HTPC er derfor
  logget ind på DR: drtv_login.sh/.mjs gemmer et refresh-token fra login.dr.dk i drtv_login.json,
  og dr_konto() fornyer det (DR udsteder et nyt ved hver fornyelse) og veksler det til et
  konto-token hos DR TV. Det fornyes mindst én gang i døgnet, også når der intet er at hente.
  Mangler loginet, eller afviser DR det, kommer der én mail, og login-vinduet åbnes på HTPC's
  skærm (log ind over RustDesk).
- Stream-adressen slås op i DR's API (dr_stream): afsnittets UUID fra afsnitssiden, så
  /account/items/<uuid>/videos. yt-dlp henter kun HLS-streamen; dens eget DR-modul kender ikke
  den nye platform (yt-dlp 2026.12.12).
- Nøglen for et afsnit (drtv_id) er DR's nummer, hvis linket slutter på et
  (…/episode/deadline_-nej-til-palantir_637632), ellers sidste del af stien
  (…/episode/deadline-xdb7w, den nye platforms stier). Samme regel i api/drtv.php, App.tsx og
  tv-helper.
"""
import json
import os
import re
import shutil
import signal
import smtplib
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path

API = "https://aogj.com/podcast/api/index.php"
DEV = "allan-main"
UA = "AllDKPodcasts/1.0"  # simply/one.com's WAF afviser urllib's egen user-agent
DISK = "/5TB_DISK"
TORRENTS = Path(DISK) / "Torrents"
TMP = Path(DISK) / ".drtv-tmp"  # samme disk, så flytningen er et rename; uden for Torrents
HER = Path(__file__).resolve().parent
STATE = HER / "drtv_hentet.json"
LOGIN = HER / "drtv_login.json"                  # refresh-tokenet fra login.dr.dk (600, gitignoreret)
LOGIN_STATUS = HER / "drtv_login_status.json"    # hvornår loginet manglede, og om der er sendt mail
GMAIL = Path("~/.gmail-tasks").expanduser()      # GMAIL_USER + GMAIL_APP_PASSWORD
YTDLP = Path(sys.executable).parent / "yt-dlp"
DAGE = 7
MAX_FORSOEG = 6
MIN_FRI = 50 * 10**9  # oprydning.py holder 500 GB fri; det her er kun nødbremsen
HOLD_I_LIVE = 20 * 3600  # forny loginet mindst så ofte, også uden noget at hente (fx i juleferien)
VINDUE_IGEN = 12 * 3600  # åbn login-vinduet igen højst hver 12. time; CarCrawler2 lukker al
                         # Chrome på HTPC kl. 5.58 (pkill -x chrome i run_extension.sh)
# DR TV's nye platform (dr.dk/drtv's env.CLIENT_SERVICE_URL) og DR's login (OIDC)
DR_API = "https://api.drtv-platform.dr.dk/api"
DR_OIDC_TOKEN = "https://login.dr.dk/oidc/token"
DR_KLIENT = "283ba39a2cf31d3b81e922b8"  # dr.dk/drtv's env.CLIENT_OIDC_CLIENT_ID (offentlig klient)
DR_FAELLES = {"device": "web_browser", "ff": "idp,ldp,rpt", "lang": "da", "segments": "drtv,optedout",
              "sub": "Registered", "geoLocation": "dk", "isDeviceAbroad": "false"}

LOGIN_MAIL = """\
HTPC kan ikke hente DR TV-afsnit (Deadline, Debatten osv.) til Torrents, fordi DR-loginet \
mangler eller er udløbet ({tid}).

Sådan logger du ind igen:
1. Forbind til HTPC med RustDesk (fra BOOK6 eller telefonen).
2. På HTPC's skærm står Chrome med DR TV. Står den der ikke, så åbn Aktiviteter og start
   «Log ind på DR TV».
3. Tryk Log ind og log ind med DR-kontoen.
4. Vinduet lukker selv, når loginet er gemt, og HTPC henter de manglende afsnit med det samme.

Log ikke ind fra telefonens browser. Loginet skal laves i Chrome på HTPC.

Afsnit fra de sidste {dage} dage bliver hentet, når loginet virker igen.

DR svarede: {grund}
"""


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


def laes_json(p, std):
    try:
        return json.loads(p.read_text())
    except FileNotFoundError:
        return std


def skriv_json(p, d, privat=False):
    # tick.py læser drtv_hentet.json samtidig, så filerne skrives hele eller slet ikke
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if privat else 0o664)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(d, ensure_ascii=False, indent=1))
    os.replace(tmp, p)


def laes_state():
    return laes_json(STATE, {})


def gem_state(state):
    skriv_json(STATE, state)


def drtv_id(link):
    """Afsnittets nøgle ud fra linket: DR's nummer (…_637632) eller stien (deadline-xdb7w)."""
    m = re.search(r"/drtv/episode/([A-Za-z0-9_-]+)", link or "")
    if not m:
        return None
    n = re.search(r"_(\d+)$", m.group(1))
    return n.group(1) if n else m.group(1).lower()


def mappenavn(titel, udgivet):
    """'Deadline: Drenge der hader piger' -> 'Deadline.2026-10-28.Drenge.der.hader.piger'"""
    program, _, rest = titel.partition(": ")
    s = " ".join(x for x in (program, f"{datetime.fromtimestamp(udgivet):%Y-%m-%d}", rest) if x)
    s = re.sub(r'[\\/:*?"<>|]', "", s)  # ikke tilladt i Windows/SMB
    s = re.sub(r"[\s.]+", ".", s.strip())
    return s[:150].strip(".")


# ---------------------------------------------------------------------------- DR-login

class LoginMangler(Exception):
    """DR-loginet mangler, eller login.dr.dk afviser refresh-tokenet. Kræver et nyt login."""


def dr_json(url, data=None, form=False, headers=None):
    h = {"Accept": "application/json", "User-Agent": UA, **(headers or {})}
    body = None
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            body = json.dumps(data).encode()
            h["Content-Type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=h), timeout=60) as r:
        return json.load(r)


_konto = None


def dr_konto(ny=False):
    """Konto-token til DR TV's video-API. Fornyer DR-loginet og gemmer det nye refresh-token,
    før noget andet sker: det gamle er ugyldigt, så snart login.dr.dk har svaret."""
    global _konto
    if _konto and not ny:
        return _konto
    login = laes_json(LOGIN, None)
    if not login or not login.get("refresh_token"):
        raise LoginMangler("intet DR-login på HTPC (drtv_login.json)")
    try:
        t = dr_json(DR_OIDC_TOKEN, {"grant_type": "refresh_token", "client_id": DR_KLIENT,
                                    "refresh_token": login["refresh_token"]}, form=True)
    except urllib.error.HTTPError as e:
        tekst = e.read()[:300].decode("utf-8", "replace")
        if e.code in (400, 401):
            raise LoginMangler(f"login.dr.dk: HTTP {e.code} {tekst}") from None
        raise RuntimeError(f"login.dr.dk: HTTP {e.code} {tekst}") from None
    if t.get("refresh_token"):
        login["refresh_token"] = t["refresh_token"]
    login["fornyet"] = int(time.time())
    skriv_json(LOGIN, login, privat=True)
    try:
        svar = dr_json(f"{DR_API}/authorization/exchange",
                       {"accessToken": t["access_token"], "identityToken": t.get("id_token"),
                        "scopes": ["Catalog"], "device": "web_browser", "optout": True})
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"DR TV /authorization/exchange: HTTP {e.code} "
                           f"{e.read()[:300].decode('utf-8', 'replace')}") from None
    # DR svarer med en liste af {Token, TokenType, Expires, IsRefreshable}. Kommer der kun ét
    # token, bruger DR's egen webapp det både som UserAccount og UserProfile; det gør vi også.
    tokens = svar if isinstance(svar, list) else (svar.get("tokens") or [])
    tokens = [(x.get("TokenType") or x.get("type"), x.get("Token") or x.get("value"))
              for x in tokens if isinstance(x, dict)]
    _konto = next((v for typ, v in tokens if typ == "UserAccount" and v), None)
    if not _konto and len(tokens) == 1:
        _konto = tokens[0][1]
    if not _konto:
        raise RuntimeError(f"DR TV gav intet konto-token: {str(svar)[:300]}")
    return _konto


def send_mail(emne, tekst):
    k = {}
    for linje in GMAIL.read_text(encoding="utf-8").splitlines():
        linje = linje.strip()
        if "=" in linje and not linje.startswith("#"):
            a, b = linje.split("=", 1)
            k[a.strip()] = b.strip()
    msg = EmailMessage()
    msg["From"] = formataddr(("HTPC (DR TV)", k["GMAIL_USER"]))
    msg["To"] = k["GMAIL_USER"]
    msg["Subject"] = emne
    msg.set_content(tekst)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as s:
        s.login(k["GMAIL_USER"], k["GMAIL_APP_PASSWORD"])
        s.send_message(msg)
    log(f"mail sendt: {emne}")


def aabn_login_vindue():
    """drtv_login.sh i skrivebordssessionen (systemd --user); det faste enhedsnavn giver højst
    ét login-vindue ad gangen."""
    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    if subprocess.run(["systemctl", "--user", "is-active", "-q", "drtv-login"], env=env).returncode == 0:
        return  # vinduet står der stadig
    r = subprocess.run(["systemd-run", "--user", "--collect", "--unit=drtv-login", str(HER / "drtv_login.sh")],
                       env=env, capture_output=True, text=True)
    if r.returncode == 0:
        log("login-vinduet til DR TV er åbnet på HTPC's skærm")
    else:
        log(f"kunne ikke åbne login-vinduet: {(r.stderr or r.stdout).strip()}")


def login_mangler(grund):
    """Én log-linje og én mail pr. gang, loginet forsvinder. Login-vinduet åbnes igen højst hver
    12. time, hvis det er blevet lukket uden login."""
    st = laes_json(LOGIN_STATUS, {})
    nu = int(time.time())
    if not st.get("siden"):
        st["siden"] = nu
        log(f"FEJL: DR-loginet mangler, henter ikke: {grund}")
    if nu - st.get("vindue", 0) > VINDUE_IGEN:
        aabn_login_vindue()
        st["vindue"] = nu
    if not st.get("mail"):
        try:
            send_mail("DR TV: HTPC skal logges ind på DR igen",
                      LOGIN_MAIL.format(tid=f"{datetime.fromtimestamp(st['siden']):%d/%m %H:%M}",
                                        dage=DAGE, grund=grund))
            st["mail"] = nu
        except Exception as e:  # noqa: BLE001
            log(f"mailen kunne ikke sendes: {e!r}")
    skriv_json(LOGIN_STATUS, st)


def login_ok():
    if LOGIN_STATUS.exists():
        LOGIN_STATUS.unlink()
        log("DR-loginet virker igen")


# ---------------------------------------------------------------------------- video

def dr_item(sti):
    """Afsnittets UUID på DR's nye platform, slået op på afsnitssiden (/episode/…)."""
    q = urllib.parse.urlencode({**DR_FAELLES, "path": sti, "item_detail_expand": "all",
                                "max_list_prefetch": "1"})
    item = dr_json(f"{DR_API}/page?{q}").get("item") or {}
    if item.get("type") != "episode" or not item.get("id"):
        raise RuntimeError(f"DR kender ikke afsnittet {sti}")
    return item["id"]


def dr_stream(sti):
    """HLS-adressen til afsnittets almindelige udgave (ikke oplæste undertekster, tegnsprog osv.)."""
    item = dr_item(sti)
    q = urllib.parse.urlencode({**DR_FAELLES, "delivery": "stream", "resolution": "HD-1080"})
    for forsoeg in (1, 2):
        try:
            streams = dr_json(f"{DR_API}/account/items/{item}/videos?{q}",
                              headers={"authorization": f"Bearer {dr_konto(ny=forsoeg == 2)}"})
            break
        except urllib.error.HTTPError as e:
            if e.code == 401 and forsoeg == 1:
                continue  # konto-tokenet er udløbet under en lang kørsel: forny og prøv igen
            raise RuntimeError(f"DR TV videos: HTTP {e.code} "
                               f"{e.read()[:300].decode('utf-8', 'replace')}") from None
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


def hent(sti, ep_id, navn):
    url = dr_stream(sti)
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


def mappe_findes(state, navn):
    """Afsnittet ligger allerede i Torrents under en anden nøgle (DR har skiftet stien, som ved
    flytningen til den nye platform). Så bruges den mappe; tidspunktet er det oprindelige, så
    tick.py ikke sender afsnittet til appen en gang til."""
    maal = TORRENTS / navn
    if not maal.is_dir():
        return None
    for post in state.values():
        if post.get("mappe") == navn:
            return {k: post[k] for k in ("titel", "mappe", "hentet", "size") if k in post}
    return {"mappe": navn, "hentet": int(maal.stat().st_mtime),
            "size": sum(f.stat().st_size for f in maal.iterdir() if f.is_file())}


def main():
    if not os.path.ismount(DISK) or not TORRENTS.is_dir():
        log(f"FEJL: {DISK} er ikke monteret")
        return
    TMP.mkdir(exist_ok=True)
    state = laes_state()
    nu = time.time()
    # Hold DR-loginet i live, også når der i lang tid intet er at hente
    try:
        if nu - int(laes_json(LOGIN, {}).get("fornyet") or 0) > HOLD_I_LIVE:
            dr_konto()
        login_ok()
    except LoginMangler as e:
        login_mangler(str(e))
        return
    favoritter = [f for f in call("favorites.list", deviceId=DEV)["items"]
                  if f.get("added_via") == "drtv"]
    for fav in favoritter:
        afsnit = call("episodes.feed", deviceId=DEV, id=fav["feed_id"]).get("items") or []
        for ep in sorted(afsnit, key=lambda e: int(e.get("published_at") or 0)):
            udgivet = int(ep.get("published_at") or 0)
            link = ep.get("link_url") or ""
            ep_id = drtv_id(link)
            if not ep_id or not nu - DAGE * 86400 < udgivet <= nu:
                continue
            post = state.get(ep_id, {})
            if post.get("mappe") or post.get("forsoeg", 0) >= MAX_FORSOEG:
                continue
            navn = mappenavn(ep["title"], udgivet)
            fundet = mappe_findes(state, navn)
            if fundet:
                state[ep_id] = {**fundet, "titel": ep["title"]}
                gem_state(state)
                log(f"findes allerede: {navn} (ny nøgle {ep_id})")
                continue
            s = os.statvfs(DISK)
            if s.f_bavail * s.f_frsize < MIN_FRI:
                log("FEJL: under 50 GB fri på disken — henter ikke")
                return
            try:
                maal, stoerrelse = hent(urllib.parse.urlparse(link).path.removeprefix("/drtv"), ep_id, navn)
            except IkkeKlar:
                continue  # tæller ikke som et forsøg; næste kørsel er om en halv time
            except LoginMangler as e:
                login_mangler(str(e))  # tæller heller ikke; afsnittene hentes, når loginet virker
                return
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
    login_ok()


if __name__ == "__main__":
    if "--tjek-login" in sys.argv:
        # drtv_login.sh: virker det nye login? Exit 0/1.
        try:
            dr_konto()
            login_ok()
            log("DR-loginet virker")
        except Exception as e:  # noqa: BLE001
            log(f"FEJL: DR-loginet virker ikke: {e!r}")
            sys.exit(1)
        sys.exit(0)
    try:
        main()
    except Exception as e:
        log(f"FEJL: {e!r}")
