# CLAUDE.md — All DK Podcasts (tidl. NordPod)

**Visningsnavn er nu "All DK Podcasts"** (h1/manifest/title omdøbt 2026-07-27). Interne navne
(cache `nordpod-vN`, repo `podcast`, denne fil) er uændrede for ikke at bryde ting.

Reklame-light podcast-app, kun til Allan (ingen login endnu). **Live på https://aogj.com/podcast/**
(one.com, PHP + delt `aogj_com`-MySQL). Se `README.md` for fuld arkitektur — her kun de ting der
er lette at snuble over.

## Stak
- Frontend: **React + TS + Vite 8 + PWA**, deployet under `base=/podcast/`.
- Backend: tynde PHP-endpoints i `api/` der proxyer **Podcast Index** (åbent API) + MySQL.
- Data: 3 tabeller præfikset `podcast_` i den delte `aogj_com`-DB (favoritter / episode-cache /
  pr-device hørt-tilstand). Kun-favoritter-model; hørt = grå + driver "næste uhørte" i Kø-fanen.

## Gotchas
- **Vite 8 kræver Node 20+.** Migreringen til den nye HTPC (2026-08-04) tog **hverken node eller
  nvm med** — maskinen havde slet ingen node, så `deploy.sh web` kunne ikke bygge. Rettet
  2026-08-10: **`nodejs` 22.22 + `npm` fra Ubuntu 26.04's apt** (`sudo apt install nodejs npm`).
  Ingen nvm længere, ingen `nvm use`. Det medbragte `node_modules` (installeret under node 20)
  virkede uændret under node 22 — rolldowns binding er N-API og skulle ikke geninstalleres.
- **`api/config.php`** (Podcast Index-nøgler + MySQL-creds) er **gitignored** og findes i
  `~/podcast/api/` her på HTPC og på serveren. **`deploy.sh api` uploader den med — og
  overskriver dermed serverens kopi med den lokale.** Samme MySQL som resten af aogj.com, men
  siden one.coms flytning 2026-09-29 er det **host `localhost`, bruger/db `cqbm4ow1y_aogj_com`**
  (kodeordet er uændret). Den gamle `aogj.com.mysql`/`aogj_com` giver `Access denied`. Serverens
  kopi blev rettet ved flytningen, den lokale ikke, så `deploy.sh api` tog appen ned 2026-10-02
  (alle kald svarede 500) i nogle minutter. Den lokale er rettet nu. Ret altid begge, hvis noget
  skifter.
- **Refresh ved åbning + HTPC-cron hvert 10. min.** Frontenden henter cachen først og kalder
  `episodes.refresh` bagefter (se afsnittet om kø-load nedenfor), også når appen kommer frem
  igen efter mindst 2 min. i baggrunden. Siden 2026-10-02 opdaterer `scraper/tick.py` på HTPC
  desuden **alle** feeds hvert 10. min. (`episodes.refresh&maxAge=300`), så cachen som regel
  allerede er frisk, når appen åbnes. Appen skal stadig virke uden cron'en — den er en
  genvej, ikke en forudsætning. Se afsnittet om torrents.
- **PWA-stier er hardcodet til `/podcast/`** i `web/public/sw.js` + `manifest.webmanifest` (de
  path-rewrites IKKE af Vite). Cache-navn bumpes ved shell-ændringer (nu **`nordpod-v18`**).
  Lyd-cachen **`nordpod-audio-v1`** er en anden cache og skal blive stående — se afsnittet om
  offline-download.
- **Installerbarhed (fixet 2026-07-27):** `web/index.html` manglede `<link rel="manifest">` (Vite
  injicerer det IKKE selv — intet PWA-plugin), så Chrome tilbød kun "Opret genvej", ikke "Installér".
  Nu tilføjet (+ `theme-color` + `apple-touch-icon`) som **root-relative** stier (`/manifest.webmanifest`)
  så Vite prefixer `/podcast/`. **Cache-fælde:** SW cachede den gamle index.html cache-first → en
  ren shell-ændring slår ikke igennem uden cache-bump; derfor er HTML + manifest nu **netværk-først**
  i sw.js (øvrige hashede assets cache-first). one.com serverer `.webmanifest` uden Content-Type —
  Chrome installerer alligevel (MIME blokerer ikke, kun DevTools-warning).
- **Podimo/DR:** kun offentlige feeds (dem Podcast Index kender). Eksklusivt Podimo-indhold er
  bevidst fravalgt (kræver grå selvhostet converter). Afsnit uden lydfil → "åbn hos udbyder"-link.
- Deploy = FTP only (`.ftp-credentials`, delt med de andre aogj.com-projekter). Kør
  `?action=migrate` én gang efter første deploy for at oprette tabeller.

## 2026-12-14: DR TV's nye platform — ny vært, nye afsnitsnøgler og DR-login på HTPC

**Fra ca. 5/12 kom intet nyt fra DR TV** (Deadline, Debatten …), hverken i køen eller i Torrents.
DR flyttede til en ny platform, og to ting gik i stykker:

- **Ny API-vært: `api.drtv-platform.dr.dk/api`** (dr.dk/drtv's `env.CLIENT_SERVICE_URL`). Den gamle
  `prod95-cdn.dr-massive.com` svarer stadig 200, men står stille på 3.-5. december, så det
  så ud, som om DR intet havde sendt. Tjek værten i sidens HTML, hvis det sker igen.
- **Nye afsnit har ingen nummer i stien** (`/episode/deadline-xdb7w`), og `id` er et UUID. Nøglen
  for et afsnit er derfor **DR's nummer, hvis stien slutter på `_<tal>`, ellers sidste del af
  stien** (`deadline-xdb7w`), samme regel fire steder: `drtv_key()` i `api/drtv.php`,
  `drtv_id()` i `scraper/drtv_hent.py`, `drtvNummer()` i `App.tsx` og `/api/find?drtv=` i
  `tv-helper` (repoet `tv`). Gamle afsnit beholder deres nummer og dermed episode_id og
  hørt-tilstand. **Skifter DR et afsnits sti** (Signe Moldes Roadshow 5/12 blev til
  `/episode/00212717030`), genbruger `drtv_refresh_feed()` id'et ved samme titel og tidspunkt,
  og `drtv_hent.py` henter det ikke igen, når mappen findes i Torrents (`mappe_findes`).
- **Video kræver et DR-login.** For en anonym bruger står alle afsnit som "Coming Soon Offer"
  (`sub=Anonymous2`), og det anonyme token fra `isl.dr-massive.com` virker ikke på den nye vært.
  Med `sub=Registered` er de "Free Offer / Available". HTPC er derfor logget ind på DR:
  - **`scraper/drtv_login.sh` + `drtv_login.mjs`** åbner DR TV i Chrome på HTPC's skærm (egen
    profil `~/.config/drtv-chrome`, DevTools på 127.0.0.1:9341). **Allan logger selv ind over
    RustDesk**; scriptet læser kun DR-appens `localStorage['oidc.tokens']`, fjerner loginet fra
    profilen, lukker vinduet og gemmer refresh-tokenet i **`scraper/drtv_login.json`** (600,
    gitignoreret, køretidstilstand, ikke i `hemmeligheder.sh`). Genvej: «Log ind på DR TV» under
    Aktiviteter, eller `systemd-run --user --collect --unit=drtv-login ~/podcast/scraper/drtv_login.sh`.
  - **`dr_konto()` i `drtv_hent.py`** fornyer tokenet hos `login.dr.dk/oidc/token` (klient
    `283ba39a2cf31d3b81e922b8` = sidens `CLIENT_OIDC_CLIENT_ID`, offentlig, ingen hemmelighed),
    **gemmer det nye refresh-token straks** (DR udsteder et nyt hver gang) og veksler så med
    `POST /authorization/exchange` til et `UserAccount`-token til `/account/items/<uuid>/videos`.
    Svaret er en liste af `{Token, TokenType, Expires, IsRefreshable}` (aflæst i DR's webapp,
    modul 2197); kommer der kun ét token, bruger DR's app det som begge typer, og det gør vi også.
    Det fornyes mindst hver 20. time, også uden noget at hente, så det ikke dør i en pause.
    **Kun `drtv_hent.py` må forny det** (under `/tmp/drtv_hent.lock`); to, der fornyer samme
    token, kan ugyldiggøre det.
  - **Mangler loginet, eller afviser login.dr.dk det:** én log-linje og én mail, og login-vinduet
    åbnes (`drtv_login_status.json` husker det; slettes, når loginet virker igen). **Vinduet åbnes
    igen højst hver 12. time** (`VINDUE_IGEN`), hvis det er lukket uden login: CarCrawler2's
    `run_extension.sh` lukker al Chrome på HTPC kl. 5.58 (`pkill -x chrome`). Afsnittene tæller
    ikke som fejlede forsøg og hentes, når loginet er tilbage (inden for `DAGE`).
  - **Afprøvet 2026-12-15:** login, fornyelse, veksling og hentning virker (Deadline 7.-14/12 og
    Debatten 10/12 hentet lige efter loginet; 7/12 med `d.DAGE = 14` i hånden). Hvor længe DR
    lader et refresh-token leve, vides ikke; dør det, kommer mailen.
  - Device-login (kode på telefonen) var pænere, men DR's webklient må ikke bruge det
    (`unauthorized_client`).

## 2026-12-02 (eftermiddag): "Afspil på …", Hele huset og Store Penge

- **"Afspil på …" viser ikke længere Telefonen** (den orange Afspil-knap er telefonen), og
  **Tv'et i stuen kun for et afsnit, der er en video** (`harVideofil` i `App.tsx`: DR TV/Viaplay
  eller en fil, der ender på .mp4/.m4v/.mov/.webm/.mkv). Et lydafsnit hører til Hele huset eller
  en højttaler. YouTube-udgaven tæller ikke, for tv'et får afsnittets egen fil. Køkkenets Home
  Mini og Leas værelse er skjult i `tv-helper` (`CAST_SKJULT`). Test: `test/test_maal.py` (6
  tjek, åbner kun listen).
- **Hele huset spiller nu alle afsnit:** Music Assistant henter dem gennem tv-helpers `/lyd/…`
  (som Kodi), fordi Buzzsprout (Thornborgs dagbog) svarede 403 til MA's ffmpeg. Et afsnit
  erstatter MA's kø; før blev det lagt foran playlisten, som spillede videre, når afsnittet var
  slut (Store Penge fra 1942 s af 1979 s: 36 sekunder, så musik). Spol virker (afprøvet: 30 %
  og tilbage til 0 på Thornborg og Store Penge, tiden tæller videre).
- **Skyderen i styringen spoler kun én gang**, når den slippes: Android sender både touchend og
  et efterlignet mouseup, og Hele huset genstartede afspilningen ved hvert spol.
- **Store Penge har ingen video** (`5046712: "ingen"` i `scraper/vodcast_kanaler.json`): deres
  YouTube-videoer viser kun et stillbillede. De 7 videoer, der var parret, er afvist med
  `video.reject`.

## 2026-12-02: fanen Lyd er Hele huset og spaen

- **Fanen Lyd viser det samme som panelet i `sonos-tray` på BOOK6** (Allans ønske): kortet
  **Hele huset** og kortet **Spaen**. Kortene for Sonos-grupperne og HEOS-radioen (2026-11-17) er
  væk, for Hele huset gør det samme; `lydStatus`/`sonosKommando`/`radioKommando` i `lib/tv.ts`
  bruges ikke længere.
- **Hele huset** er `/api/hus` i `tv-helper` (projektet `tv`; Music Assistant spiller radio og
  YouTube-playlister i takt i køkkenet og stuen): ▶/⏸, ⏮ ⏭ på en playliste (står altid i
  layoutet, usynlige ellers, så intet flytter sig), − og + lægger alle rum på samme lydstyrke ± 2,
  kanalerne, playlisterne og rummene med afkrydsning (med), lydløs og lydstyrke. Under Stuen
  ligger balancen (kun AirPlay, aldrig tv'et), som sendes først, når skyderen slippes, fordi
  Music Assistant genstarter afspilningen ved hver ændring. Rummenes skydere sender kun den
  nyeste værdi, ét kald ad gangen. Alle tal er på Sonos' skala; `tv-helper` oversætter til
  Denon'ens.
- **Spaen** er uændret, men tilstanden kommer fra `GET /api/spa` (ny i `tv-helper`) i stedet for
  `/api/lyd`, som også spurgte Sonos og Denon'ens radio. Fanen spørger `/api/hus` og `/api/spa`
  hvert 3. sekund (hvert sekund, mens et tryk venter).
- **Android:** `AndroidHost.tvKald` tillader alle stier under `/api/`, så ingen ny app-version.
- **Test:** `test/test_lyd.py` er skrevet om: 16 tjek med kun lydløse handlinger (Stue (Sonos) ±2
  og lydløs til og fra, når den ikke spiller). Selenium findes kun i `scraper/.venv`:
  `scraper/.venv/bin/python test/testproxy.py &` og `scraper/.venv/bin/python test/test_lyd.py`.

## 2026-11-30 (eftermiddag): fanen Stuen er fjernet

Allans valg. Film og serier ses fra **Kodi på tv'et** (`kodi-lg`, disken over NFS/SMB), og
fjernbetjeningen findes stadig som **aogj.com/tv** (projektet `tv`). Tv-tjenesten startede kun tre
gange noget på tv'et fra 18/11 til 30/11 (journalen for `tv-helper`), og fanen fyldte i bundmenuen.
Bundmenuen har nu fem faner: Kø, Favoritter, Hentet, Udforsk og Lyd.

- **Tilbage og uændret:** "Afspil på …" for podcasts (tv'et og Google Home-højttalerne) med
  styringen (`FjernSpiller`), "Afspil på tv'et"/"på telefonen" for torrents og DR TV fra HTPC, og
  fanen Lyd. De bruger `lib/tv.ts` direkte. Væk: `Stuen.tsx`, dens CSS, `tvListe`, `tvTaend`,
  `tvKontrol`, `tvDato`, `tvStr`, `TvPost` og seks ikoner, der kun blev brugt dér.
- **En video fra disken på tv'et** åbnede før Stuen som fjernbetjening; nu kommer kun beskeden
  ("Sendt til tv'et"), og den styres med tv'ets egen fjernbetjening. Knappen "Stuen" i styringen af
  en podcast på tv'et er også væk.
- **Hvornår siden spørger HTPC om tv'et** (`maaSpoergeTv()`): i Android-app'en altid (kaldene går
  gennem app'en, ingen dialog); i en browser først, når tv'et har været brugt på enheden, fordi
  Chrome spørger om lov til lokalnetværket. Før var det "når Stuen har været åbnet". Nøglen hedder
  stadig `stuenBrugt`, så enheder, der har sagt ja, beholder det, og den sættes nu af "Afspil på …"
  og "Afspil på tv'et" (`tvErBrugt()`).
- **Test:** `test_web.py` 23/23 (fem faner og ingen Stuen; Lyd tegnes i stedet for Stuens liste),
  `test_video_web.py` 27/27. Android-testen `resten` afprøver broen til HTPC direkte med
  `AndroidHost.tvKald` (`/api/status` og `/api/maal`) i stedet for gennem fanen; ikke kørt endnu.

## 2026-11-30: Vodcasts — se eller hør (YouTube-udgaven af afsnittene)

Mange af favoritterne udgiver også afsnittene som video på YouTube. Findes videoen, står der
**▶ Video** i køen, **Se video** i afsnittets pop-up og i den store afspiller, og videoen spiller i
YouTubes egen afspiller **inde i appen** (`web/src/Video.tsx`, IFrame API). Allans valg: i appen,
ikke YouTube-app'en og ikke tv'et.

- **HTPC finder videoerne:** `scraper/vodcast.py` (cron `10,40 * * * *` via `run_vodcast.sh`, log
  `scraper/vodcast.log`, `flock`; yt-dlp fra samme `.venv`, som `run_drtv.sh` opdaterer). Feedsene
  linker næsten aldrig til videoen, så hver podcast får en **kanal**: først de kanaler, andre
  podcasts har (B.T. Valgkamp = B.T. ligesom Borgerlig Tabloid), så `ytsearch` på podcastens navn +
  det nyeste afsnit, så de kendte igen. **`scraper/vodcast_kanaler.json` (i git) låser kanalen** (eller
  `"ingen"`) — de fundne pr. 30/11 står der. Fundne kanaler og afviste videoer ligger i
  `scraper/vodcast.json` (gitignoreret). Uden kanal søges der igen efter et døgn (YouTubes søgning
  svarer en sjælden gang tomt).
- **Parringen:** kanalens 60 nyeste videoer (`--flat-playlist` med
  `youtubetab:approximate_date`) mod afsnit fra de sidste 21 dage uden video: titlen (andelen af
  afsnittets ord i videoens titel; et fælles afsnitsnummer tæller), længden (3 min. eller 12 %, eller
  30 % ved næsten samme titel) og datoen (4 døgn eller 30 % af videoens alder, fordi datoen er en
  cirka-dato). Grådigt, så én video aldrig bliver to afsnit. **Finder listen ikke et afsnit, søges
  det op for sig** (højst to gange, tidligst 3 timer efter udgivelsen og igen et døgn senere): Real
  Vision (Macro Mondays) lægger så meget op, at 60 videoer ikke rækker en uge tilbage. En video lagt
  op af to kanaler sammen har ingen kanal i søgeresultatet; den slås op for sig (`video_kanal`).
- **Serveren:** `api/video.php`, tabellen `podcast_videos` (feed_id, episode_id, video_id,
  duration_sec, title, afvist). `video.ingest` (POST, ingest-nøglen fra `torrent.ingest`) svarer med
  `added` (episode-id'er) og `afviste`. `episodes.newest` og `episodes.feed` sender `video_id`,
  `video_duration_sec` og `state_duration_sec` med. **"Er det den forkerte video?"** i appen kalder
  `video.reject`: videoen skjules for afsnittet på **alle enheder** og tages aldrig imod igen
  (vodcast.py husker den). Tryk den derfor aldrig til ende i en test.
- **Lyd og video deler plads og "hørt"** (`podcast_episode_state`). "Se video" stopper lyden og
  starter, hvor man slap; **🎧 Lyt i stedet** fortsætter som lyd fra samme sted; ✕ og tilbage-knappen
  gemmer pladsen (står samme afsnit i lydafspilleren, flyttes den dertil); set færdig = hørt, og
  lydafspilleren med samme afsnit lukkes. Telefonen på tværs (`max-height: 540px`): kun videoen, ✕ i
  hjørnet.
- **TO TIDSLINJER — det vigtigste:** lydfilen har ofte reklamer sat ind, som videoen ikke har (Store
  Penge 26/11: lydfilen 1961 sek., feedet siger 1867, videoen 1868). **Pladsen gemmes altid i lydens
  tid**, og `Video.tsx` regner forholdsmæssigt om efter de to længder (`tilVideo`/`tilLyd`), så
  starten og slutningen altid passer. Lydens længde er afspillerens egen (`el.duration`), ellers
  `state_duration_sec` (længden, da pladsen blev gemt), ellers feedets. Uden omregningen startede en
  video "fra 32:20" i en 31 minutter lang video, og **YouTube ignorerer et `start` efter videoens
  slutning og begynder forfra**. Derfor sættes `start` kun, når videoens længde er kendt; ellers spoles
  der, så snart YouTube kender den (`retStart`, i onReady eller ved første afspilning).
- **Android 3.4** (`podcast-android`): YouTubes knap til fuld skærm virker (WebChromeClient) og slås
  derfor kun til fra 3.4 (`kanFuldskaerm`, ellers `fs=0`); `AndroidHost.holdSkaerm` holder skærmen
  tændt, mens videoen spiller. I en browser bruges Screen Wake Lock.
- **Deploy af API'et — rækkefølgen:** køen joiner `podcast_videos`, så tabellen skal findes, før
  `podcast_store.php` lægges op: `video.php`, `index.php`, `?action=migrate`, så `podcast_store.php`
  (gjort sådan 30/11). **one.coms opcache er forskellig fra PHP-proces til PHP-proces** i et minuts
  tid efter en upload: ét svar har det nye felt, det næste ikke.
- **Hvad der har video pr. 30/11** (30 afsnit fra første kørsel): All-In, B.T. Valgkamp, Borgerlig
  Tabloid, Investeringspodcasten, Macro Mondays, Steno & Rosenvold, Store Penge, Thorborgs Dagbog
  og Adfærd (låst; ingen nye afsnit i vinduet). Bagstivs kanal har ikke lagt noget op i et år
  (`"ingen"`). Store Penges "video" er coveret med undertekster — det er det, Ekstra Bladet udgiver.
- **Test:** `scraper/.venv/bin/python test/test_vodcast.py` på HTPC (22 tjek mod engangsbasen
  `podcast_toer` med en lokal `php -S` og det rigtige YouTube; `PODCAST_API` og `VODCAST_STATE`
  peger tick/vodcast andre steder hen). `python test/test_video_web.py` på BOOK6 mod testproxyen (27
  tjek: kø, pop-up, afspil, gem plads, lyt i stedet, se fra afspilleren, omregning, på tværs, ✕,
  tilbage-knappen, set færdig); **`PORT=8573 UDEN=video_duration_sec`** mod en testproxy startet med
  samme to variabler afprøver vejen uden kendt videolængde (`UDEN` fjerner felter fra API'ets svar).
  YouTube tager ikke imod spole-kommandoer udefra (postMessage), så "set færdig" testes ved at spole
  lyden til de sidste 20 sek. og trykke "Se video". `test_web.py` 27/27 uændret.

## 2026-11-24 (aften): Android-app'en spiller selv lyden (3.3)

Et opkald på gåturen 24/11 satte lyden på pause, og bagefter kom den først igen, da app'en blev
åbnet: siden (WebView'ens proces) sov under opkaldet. Fra Android-app'en 3.3 spiller app'en lyden
med ExoPlayer (`podcast-android/.../Lyd.kt`), og **`web/src/lib/nativlyd.ts`** gør `<audio>` til
en fjernbetjening af den: `installerNativLyd(el)` (fra `audioRefCb` i `App.tsx`) erstatter
elementets `src`, `play()`, `pause()`, `currentTime`, `paused`, `duration`, `readyState`,
`networkState`, `error`, `buffered` og `playbackRate`, sender kommandoer med `AndroidHost.lyd(json)`
og laver app'ens tilstand (`window.__dkPodLyd`) om til elementets egne hændelser. Resten af
afspilleren i `App.tsx` er uændret, og i en browser eller med en ældre app sker der intet.

- `nativAfsnit()` (i `playEpisode` og ved genskabelse) fortæller app'en afsnittets titel, billede og
  id'er: notifikationen, og app'en gemmer selv positionen (`state.set`). `nativSove()` lægger
  sove-timeren i app'en. Begge holder, selvom siden sover.
- `erNativ(el)`: sidens vagt og den forebyggende genindlæsning efter 30 min. pause er slået fra dér,
  for app'en prøver selv igen i ca. 10 min. og har op til 10 min. lyd hentet foran.
- **Hentede afsnit** (service workerens cache `nordpod-audio-v1`) spiller siden selv som før
  (`__dkPodModus = 'web'`), fordi app'en ikke kan læse cachen.
- Indlæses siden igen, mens app'en spiller (sidens proces døde), overtager den afsnittet
  (`AndroidHost.lydTilstand()`) i stedet for at starte forfra.
- Loggen får `lyd:nativ`, `lyd:modus` og fra app'en `n:lyd-kilde`, `n:lyd-fejl`, `n:lyd-genoptag`,
  `n:fokus` (opkald: `tabt` true/false), `n:lyd-noisy`, `n:lyd-sove`, `n:lyd-slut`, `n:modus`.
- Test: `podcast-android/test/test_android.py nativ` (28) og `hentet` (15); browseren uændret
  (`test_web.py` 27, `test_genoptag.py` 33).

## 2026-11-24 (eftermiddag): log over afspilningen — "hvad gik galt?"

Telefonens egen log rakte kun en time tilbage, så det, der gik galt i bilen, var væk. Nu logger
siden og Android-app'en (fra 3.2) selv, og loggen gemmes **et år** på aogj.com.

- **Se loggen:** `python3 scraper/podcastlog.py` her på HTPC: de sidste 7 dage, en linje pr. dag
  (sider, lyttetid, afsnit, fejl, udfald, genindlæsninger, opgivet, pop-ups) og under den lydens
  fejl, hvad der blev hentet forfra og om det lykkedes, ventetid på data, hvor afspil kom fra,
  Android-kommandoer pr. afsender og hvorfor processerne døde. `--tidslinje` viser hver hændelse
  (dansk tid), `--kun-galt` kun fejl, udfald, genstarter o.l., `--fra "2026-11-24 09:30" --til
  "2026-11-24 10:15"` en periode, `--type n:` kun app'ens egne, `--enhed claude-test` testenes.
- **Serveren:** `api/logg.php`, tabellen `podcast_log` (`?action=migrate`). `log.add` (POST) er åben
  som resten; hver hændelse har enhedens eget id, så et bundt sendt to gange gemmes én gang.
  `log.list` kræver ingest-nøglen i headeren `X-Log-Key` (loggen viser, hvornår der lyttes). Ældre
  end 365 dage ryddes af sig selv. `ts` er enhedens ur (ms), `received_at` serverens (UTC).
- **Siden:** `web/src/lib/logg.ts`. En kø i localStorage (`podcast_logg`, højst 2000), der sendes i
  bundter på 200 tyve sekunder efter en hændelse, straks på `online`/`dkpod:forgrund` og med
  `sendBeacon` ved skjul/baggrund/lukning. Hændelser fra et hul i dækningen når altså frem bagefter
  (`off=1`). Hver hændelse har `skjult`/`bg`/`off`-flag, og `net` (wifi, cellular, 4g …), når nettet
  skifter. `window.__dkPodLogSend()` sender med det samme (testene).
- **Typerne:** `start` (siden indlæst: build, app-version, `sw`, `sidenMin`), `genskabt`, `afsnit`,
  `afspil`/`pause` med `kilde` (ui, ms = notifikation/låseskærm/bil, koe, tv), `spol`, `luk`,
  `sove`, `fjern`, `synk`, `ny-udgave`, `lyt` (hvert 5. min. mens der spilles), lydens egne
  `lyd:play`/`lyd:spiller` (med `ventetMs`)/`lyd:pause`/`lyd:venter`/`lyd:stalled`/
  `lyd:metadata`/`lyd:slut`/`lyd:fejl` (kode, besked, host, `kurs`: proev-igen, paa-pause, kan-ikke),
  `genindlaes` (`hvorfor`: doed, haenger, lang-pause, fejl, online, vagt), `opgivet`, og `online`,
  `offline`, `synlig`, `skjult`, `forgrund`, `baggrund`, `lukket`. Lydens felter: `ep`, `pos`,
  `rs` (readyState), `ns` (networkState), `err`, `buf` (sek. hentet foran).
- **Android 3.2** (`podcast-android/.../Logg.kt`): `n:proces`, `n:aktivitet`, `n:service`,
  `n:webview` (`efterNedbrud`), `n:renderer` (sidens proces døde), `n:swipe`, `n:forgrund`,
  `n:kommando` (`cmd` og `pkg` = afsender: bluetooth = bilen, systemui = notifikationen/låseskærmen),
  `n:tast` (medie-taster), `n:luk`, `n:nyt-afsnit` og `n:afslut` (Android 11+: hvorfor processerne
  døde, som `dumpsys activity exit-info`, på det tidspunkt de døde). Siden henter dem med
  `AndroidHost.loggHent()`, og app'en siger til med `dkpod:logg`.
- **Test:** `test/test_genoptag.py` tjek 6 (33 tjek i alt): udfaldene står i loggen med grund, også
  dem fra offline-tiden. `podcast-android/test/test_android.py logg` (24): app'ens hændelser når
  serveren, også efter at sidens proces er dræbt.

## 2026-11-24: afspilleren kommer i gang igen, når lyden er faldet ud

Allan i Teslaen: afspilningen stoppede, og afspil hjalp ikke (den stod stille), heller ikke når
app'en var swipet væk og åbnet igen. Kun "Luk" (stop) i notifikationen og så afsnittet forfra.

- **Årsagen:** et `<audio>`, der har fået en netværksfejl, kommer **aldrig** i gang igen med
  `play()`. Fejlen kommer, når dækningen er væk i over ca. 30 sek. (så længe prøver Chromium selv),
  eller når CDN-adressen er udløbet (libsyns `Expires` er ca. 2 timer; uden service worker henter
  Chromium videre fra den omdirigerede adresse). Afprøvet i Chrome mod en testserver: `play()` og
  pause + `play()` står stille, en ny indlæsning af kilden spiller med det samme. `resume()` kaldte
  kun `play()`, og et tryk på afsnittet i køen er også `resume()`. Fejlen åbnede desuden pop-up'en
  "kunne ikke afspilles", som skjuler ▶. Swipe væk hjalp ikke, fordi siden og afspilleren med vilje
  overlever det (Android-app'en fra 3.0). En forbindelse kan også **hænge uden fejl** (set i
  emulatorens flytilstand).
- **Rettelsen (kun web, `App.tsx`):** `genindlaes()` henter lyden forfra fra afsnittets egen adresse
  (og dermed omdirigeringen på ny) og fortsætter på samme sted. `resume()` gør det, når elementet
  er i fejl (`lydDoed`), venter på data siden et `waiting` (`haenger`), eller har stået på pause i
  over 30 min. med net. En fejl på et afsnit, der har spillet i denne omgang (`lydVirkede`), eller
  uden net, er forbindelsen og ikke afsnittet: ingen pop-up, men nye forsøg efter 1, 2, 4, 8, 15, 30
  og så hvert 45. sek., straks på `online`, i op til 10 min. Så står den på pause med en besked, så den
  ikke begynder at spille længe efter, man er steget ud. **Vagten** henter forfra, når lyden har
  ventet på data i over 15 sek., mens den skulle spille (i emulatoren hang også den første nye
  hentning efter flytilstand; vagten fik den i gang). Har man selv trykket pause, prøver den ikke.
  Et afsnit, der fejler ved første indlæsning (har aldrig spillet), giver stadig pop-up'en.
- **Test:** `test/test_genoptag.py` (19 tjek, 6-8 min.): hul i dækningen, offline, pause + afspil,
  et afsnit der aldrig har virket, og vagten, med Chrome DevTools-protokollen og service workeren
  sprunget over. I Android-app'en: `podcast-android/test/test_android.py genoptag` med flytilstand i
  emulatoren, og med service workeren (siden fra localhost gennem `adb reverse`).

## 2026-11-17 (eftermiddag): fanen Lyd, torrent → tv, udgivelsesdatoer

- **Fanen Lyd** (`Lyd.tsx`, sjette fane): Allans genveje fra BOOK6 (`sonos-tray`) på telefonen.
  **Sonos** gennem `tv-helper` → `sonos_helper` (et kort pr. gruppe med cover, ▶/⏸, −/+ = alle rum
  på samme lydstyrke ±2, forrige/næste; rum til og fra gruppen; favoritter og playlister) og
  **radioen på Denon'en** med HEOS (▶/■, egen −/+, kanalerne DR P1-P8). Radio-logikken er flyttet
  fra `sonos-tray` til `tv-helper` (`/api/radio`); se `tv/README.md`. Fanen spørger hvert 3.
  sekund, kun mens den er åben og app'en fremme. `test/test_lyd.py`: 16 tjek med kun lydløse
  handlinger (rum ud/ind, lydstyrke op og tilbage); radioens start/stop er afprøvet mod en falsk
  Denon (`tv/htpc/test_radio.py`), fordi den rigtige spillede i stuen.
- **Spaen** er fanens tredje kort: den gamle Sonos-forstærker (S1) ved udespaen, styret direkte
  af `tv-helper` (`/api/spa`), aldrig gennem `sonos_helper`, så husets S2-Sonos ikke kan rammes.
  Forstærkerens egne favoritter (DR P4 Nordjylland først), lydstyrke og **"Sluk efter"** (30 min-
  4 t, forvalg 2 t): forstærkerens egen sleep-timer, som HTPC altid sætter, også når musikken er
  startet fra den gamle S1-app. `test_lyd.py` (21 tjek) rører kun ting, der ikke spiller.
- **"Afspil på tv'et" for en torrent fejlede** ("Kunne ikke starte afspilningen"): pop-up'en
  sendte torrentens *mappe* (`fund.sti`) i stedet for videoen (`fund.afspil`), og `tv-helper`
  svarede "ukendt fil". Telefonen brugte filens adresse og virkede. Rettet begge steder: siden
  sender videoen, og `tv-helper` spiller en mappe med én video. Fejlteksten fra tv'et vises nu.
- **Udgivelsesdatoerne passer** (tjekket 17/11, 29 RSS-feeds, 44 afsnit fra 10 døgn): alle findes
  i appen med præcis kildens tidspunkt. **DR er særlig:** DR's offentlige RSS ligger 3-4 døgn efter
  DR Lyd, og appen tager de fulde afsnit fra DR Lyd (via drpodcast.nu), så Genstart osv. står med
  DR Lyd's dato og kommer **dage før** andre podcast-apps. DR's "TEASER"-afsnit erstattes af det
  fulde afsnit på samme tidspunkt. **Hvor hurtigt:** almindelige podcasts når appen efter median
  10 min. (cron hvert 10. min.). Et DR-afsnit står som "kun i DR Lyd" inden for en time
  (`run_dr.sh` kl. :17) og kan afspilles, når drpodcast.nu har det, typisk 2-3 timer efter DR's
  angivne tidspunkt (Akkurat med Clement søndag 15/11: på DR Lyd kl. ca. 15, afspillelig ca. 18).
- **Ønsket til senere, ikke bygget:** torrents uden for huset (kræver en tunnel som Tailscale).
- **Soveværelsets tv** (en ProSonic) er droppet: det er helt væk fra nettet, når det er slukket.

## 2026-11-17: Afspil på …, video fra HTPC, notifikationer, selvopdatering

Udløst af en lang liste fra Allan. Alt afprøvet, også på det rigtige tv og en rigtig højttaler
(med lov).

- **Køen:** podcastens navn står på **sin egen linje over titlen** (`.ep-pod`) — billedet på et
  afsnit er ofte ikke podcastens, så det var svært at se, hvad det var. **Mærkaterne knækker ikke
  længere midt i** ("#11 / i DK", "DR / TV", "Fortsætter" stod på to linjer): `.ep-meta` er en
  flex-række, mærkaterne `nowrap`, og CSS'en rammer kun `.ep-text > span`, ikke alle spans.
  **Udbyderen** (Omny, Simplecast, Acast …) vises **kun**, når afsnittet ikke kan spilles her og
  skal ses/høres hos den (DR TV, Viaplay, Podimo) — `showSource` i `EpisodeItem`.
- **"Hent uhørte til offline"** (5/10/20) ligger nu under **Hentet**, ikke øverst i køen.
- **Torrent står nederst i Favoritter**, også uden koden (så er kortet låst, og et tryk beder om
  koden i køen). Stjernerne gælder alle torrents og dermed filteret. Det er det eneste i køen,
  der ikke er en favorit — DR TV-videoerne (nedenfor) hører til deres programmer.
- **DR TV-dubletter:** `tick.py` sender de DR TV-afsnit, HTPC har hentet som video, som
  "torrents" (`hash = sha1('drtv:' + DR's nummer)`), så de stod to gange. `torrents.list` sender
  nu `hash`, og web-app'en skjuler torrents, hvis hash matcher et DR TV-afsnit i køen
  (`drHashes`, `crypto.subtle`).
- **Video fra HTPC** (torrents og DR TV): pop-up'en slår filen op på HTPC (`tv-helper`
  `/api/find?navn=` eller `?drtv=`) og har **"Afspil på tv'et"** og **"Afspil på telefonen"**. I
  Android-app'en (3.1) åbner telefonens egen afspiller `http://192.168.1.85:8097/fil/<sti>`
  (`AndroidHost.aabnVideo`); i en browser er det et rigtigt link ("Afspil her"). En sæsonpakke
  viser afsnittene som en liste. **Kun hjemme** — ude er der kun DR TV's eget link (torrents slet
  ikke; det ville kræve en tunnel som Tailscale, og det er Allans valg). Erstatter
  `playTorrentOnTv`, der hentede hele Torrents-listen og ledte på navnet.
- **"Afspil på …"** (`Fjern.tsx`): i den store afspiller og i afsnittets pop-up, kun når HTPC kan
  nås. Telefonen, **tv'et i stuen** og **Google Home-højttalerne** (soveværelset, køkkenet, Leas
  værelse) fra `tv-helper` `/api/maal`. Et tryk på afsnittet spiller stadig straks på telefonen.
  Mens det spiller et andet sted, ligger en blå **bjælke** over mini-afspilleren (pause direkte);
  et tryk åbner **styringen**: tid, spoling, ±, lydstyrke, **"Fortsæt på telefonen"** (stopper
  dér og spiller videre her fra samme sekund) og stop. `TvSession` har fået `maal`/`maalNavn`, og
  `followTvSession` læser `fjern` fra `/api/status` (samme form for Kodi og en højttaler); en
  højttaler, der spiller færdig, markerer afsnittet hørt.
- **Tv'et i stuen får podcast-lyden gennem HTPC** (`/lyd/…` i `tv-helper`): Kodi hang i over to
  minutter på DR's lydadresser og startede forfra. Nu: tv'et slukket hele natten → lyd ved 2:00
  efter 21 s. Se `tv/README.md`.
- **Notifikationer om nye afsnit med ★★★** (Android 3.1, WorkManager hvert kvarter): nyt endpoint
  **`episodes.notify`** (`deviceId`, `minPriority` 0-2, `days`) med de uhørte afsnit fra de seneste
  døgn, uden beskrivelser. Et tryk på notifikationen åbner afsnittet (`AndroidHost.ventendeAfsnit`
  + `dkpod:afsnit`), "▶ Afspil" spiller det.
- **App'en opdaterer sig selv** (3.1): `app/version.json` ved siden af APK'en; **`./deploy.sh app
  <apk> <versionCode> <versionName> "<nyt>"`** lægger begge op (APK'en først). Banneret til ældre
  app'er sammenligner nu hele versionen (`LATEST_APK = '3.1.0'`).
- **Test:** `test/test_nyt.py` (31 tjek: alt ovenfor, også hele vejen med højttaleren i
  soveværelset — lydstyrken højst 5 % og lagt tilbage bagefter, `test/lydstyrke.py`) og
  `test_web.py` (27, en timing-fejl rettet: ✕ blev trykket, mens afspilleren gled op). Android:
  `podcast-android/test/test_android.py ny` (21).

## 2026-11-16: afspilleren bliver, køen opdaterer sig, Stuen er en fane

Udløst af tre ting fra Allan: (1) "kan det passe at den nogle gange ikke er opdateret?",
(2) i Android-app'en forsvandt afspilleren fra notifikationen, når han pausede, og (3) filtrene
skulle huskes pr. enhed. Desuden er fjernbetjeningen fra `tv` (aogj.com/tv) nu en fane.

### "Ikke opdateret" havde fire årsager
1. **Dubletter i køen.** Fejlede et feeds RSS en sjælden gang, indsatte Podcast Index-fallbacken
   i `podcast_refresh_feed()` alle afsnit igen under PI's egne id'er (de store, ~6,3e10). 128 par i
   cachen pr. 16/11, 17 af dem i køens 200 (Store Penge, Investeringspodcasten, All-In, Børsen
   investor). Hørte man det ene, stod det andet som uhørt — Allan havde markeret "Anthropic på
   børsen" som hørt to gange med 12 sekunders mellemrum. **Rettet:** fallbacken genbruger nu id'et
   fra cachen (lyd-URL, så titel+dato — samme nøgler som `rss_refresh_feed()`), og
   `podcast_dedupe_episodes()` / action **`episodes.dedupe`** (POST, ingest-nøglen) rydder op:
   ét afsnit pr. lyd-URL og titel, id'et med den nyeste lyttetilstand beholdes, tilstanden fra de
   andre flyttes over (nyeste position vinder; hørt på ét id = hørt). Kørt live: 128 fjernet,
   0 hørt-mærker eller positioner tabt (sammenlignet før/efter). `tick.py` kalder den hver gang
   som sikkerhedsnet. **Test:** `php test/test_dedupe.php` mod engangsbasen `podcast_toer`.
2. **Android-app'en hørte ikke, at den kom frem.** Chromium regner en WebView, der ikke hænger i
   et vindue, for *synlig*. Lukkede man app'en med tilbage-knappen, troede siden, den var synlig
   hele tiden — og når app'en blev åbnet igen, kom der intet `visibilitychange`, så køen blev
   ikke hentet. Nu tæller `visibilitychange`, `focus`, `pageshow`, `online` og app'ens eget
   signal **`dkpod:forgrund`** (fra `MainActivity.onResume`), og køen tjekkes hvert 5. minut,
   mens app'en er fremme (`refreshAll()`, højst hvert minut medmindre den tvinges).
   Overskriften viser **"opdateret kl. …"**.
3. **Gammel kode efter et deploy.** Service workeren opdaterer kun, når `sw.js` ændrer sig, og en
   side der aldrig lukkes (Android-app'en!) blev aldrig genindlæst. Hvert byg har nu et id
   (`__BUILD_ID__`, `vite.config.ts`), som også ligger i **`dist/version.json`**. Afviger det,
   genindlæses siden af sig selv, når den er skjult og intet spiller; ellers vises "Ny udgave —
   Genindlæs". `version.json` hentes med `?t=` og er netværk-kun i `sw.js`.
4. **Positionen fra en anden enhed.** En pauset afspiller kunne skrive sin gamle position oven i
   den, man havde lyttet videre til på pc'en (eller på tv'et). Nyt endpoint **`state.get`**
   (`deviceId`, `id` → position, played_at og `updated` som unix-sekunder); ved genoptag, ved
   forgrund og ved genskabelse sammenlignes serverens `updated` med hvornår *denne* enhed sidst
   skrev (`localAt`). Er serveren nyere, fortsættes dér ("Fortsætter fra 10:34, hvor du slap på
   en anden enhed"), og er afsnittet hørt færdigt andetsteds, lukkes afspilleren.

### Afspilleren
- **Genskabes efter genindlæsning** (`lib/nowplaying.ts`, localStorage `podcast_nowplaying`):
  afsnit, position og varighed, uden beskrivelsen. Står på pause; lyden indlæses kun som metadata.
  En fejl ved indlæsningen viser **ikke** link-out-pop-up'en, medmindre man selv har trykket
  afspil (`wantPlay`) — ellers larmede et genskabt afsnit uden dækning ved opstart.
- **Mini-afspiller** i bunden (cover, titel, −10/▶/+30, tynd fremdriftsbjælke) og **stor
  afspiller** (`Spiller.tsx`) ved tryk: stort cover, spoling med resttid, **hastighed** (1 → 1,2 →
  1,5 → 1,75 → 2 → 0,8×, huskes pr. enhed), **sove-timer** (15/30/45/60/90 min, så fra),
  "Afspil på …" (fra 17/11; før "På tv'et"), "Om afsnittet" og **✕ Luk afspilleren**.
- **Slut på afsnit lukker afspilleren** (`closePlayer(false)`), så et færdigt afsnit ikke bliver
  hængende i notifikationen. Stadig ingen auto-videre.
- `window.__dkPodLuk` = luk afspilleren — Android-app'ens notifikationsknap "Luk" kalder den.
  `closePlayer()` siger "luk" til app'en en gang til efter 600 ms: når `src` fjernes og `load()`
  kaldes, sender Chromium en sidste hændelse med den gamle `currentSrc`, og app-broen 3.0.0 viste
  så notifikationen igen (titel "All DK Podcasts"). 3.0.1 kigger på `src`-attributten.
- **`resume()` spiller med det samme** og spørger `state.get` bagefter (`syncFromServer(true)`
  spoler, hvis serveren er nyere). Før ventede afspilningen på svaret med en 1,5-sek.-timer som
  nødudgang, og i en side skjult i over 5 min. udskyder Chromium timere med op til et minut — så
  PLAY fra notifikationen eller bilen kunne hænge. Fundet i emulatoren.

### Filtrene huskes pr. enhed
`lib/prefs.ts` (localStorage `podcast_pref_*`): `starFilter`, `catFilter`, `rate`, `tvSession`,
`stuenBrugt`. Device-id'et er fælles (`allan-main`), så det kan ikke ligge på serveren. At en kø
åbner filtreret, ses på de tændte mærkater og på **"Viser N af M · X uhørte"**. 🧲 Torrent i et
gemt filter droppes på en enhed uden koden.

### Stuen (fanen, `Stuen.tsx` + `lib/tv.ts`) — FJERNET 2026-11-30, se øverst
Samme tjeneste som aogj.com/tv (`tv-helper` på HTPC, port 8097, projektet `tv`): status, alt på
disken nyeste øverst, mapper, søgning, tænd/sluk (sluk kræver to tryk), og når noget spiller:
spol, pause, stop, undertekster, lydspor og Denon'ens lydstyrke. **Virker kun hjemme.**
- **I Chrome** henter siden direkte fra `http://192.168.1.85:8097` og kræver tilladelsen *enheder
  på dit lokale netværk* (den samme, aogj.com/tv bruger). Siden spørger først HTPC, når Stuen har
  været åbnet på enheden (`stuenBrugt`), så Chrome-dialogen ikke dukker op for en, der aldrig
  bruger den.
- **I Android-app'en** går kaldene gennem app'en (`AndroidHost.tvKald` → `window.__dkPodTvSvar`),
  fordi en WebView ikke må kalde http fra https. Se `podcast-android/README.md`.
- **Torrent → tv:** pop-up'en for en torrent har "Afspil på tv'et". Torrenten findes i
  `Torrents` på navnet fra qBittorrent (`rawName`, nyt felt fra `torrents.list`); en sæsonpakke
  åbnes som mappe i Stuen.
- **Podcast → tv:** "På tv'et" i den store afspiller og i afsnittets pop-up sender lyd-URL'en og
  positionen til `tv-helper` (`POST /api/afspil {url, titel, start, meta}`). Kodi spiller den
  på tv'et (tv og Denon tændes). Mens app'en er fremme, poller den status hvert 15. sek.
  (`TvSession`) og gemmer positionen på afsnittet; er det spillet over 97 %, markeres det hørt.
  Den lokale afspiller pauses først. **Afprøvning tænder det rigtige tv i stuen — spørg først.**
  (Afprøvet med lov 17/11: lyden går nu gennem HTPC, se afsnittet om 17/11.)

### Udseende
CSS-variabler og **mørkt tema** (`prefers-color-scheme`; i Android-app'en følger WebView'en app'ens
tema, som følger telefonen). På mobil (≤ 720 px) ligger fanerne som **bundmenu** med ikoner
(`ikoner.tsx`, egne SVG'er — ingen ikon-pakke), toppen er kompakt, og mini-afspilleren ligger
lige over menuen. Korte beskeder vises som en "toast" nederst. Androids tilbage-knap lukker det
øverste først (`lib/back.ts`: `pushBack()` → `window.__dkPodTilbage()`).

### Test uden at røre Allans data
`test/testproxy.py` serverer `web/dist` på `http://localhost:8572/podcast/` og sender
`/podcast/api/*` til aogj.com med `allan-main` byttet ud med `claude-test`.
`test/seed_testenhed.py` giver test-enheden fire af de rigtige favoritter (`remove` fjerner dem
igen). `test/test_web.py` (Selenium, headless Chrome, mobil-skærm) afprøver kø, mørkt tema,
filtre der huskes, afspilning, hastighed, sove-timer, genskabelse, "fortsæt hvor en anden enhed
slap", ny udgave, ✕, Favoritter og Stuen (kun læsning) — 27 tjek, alle grønne 16/11. Emulatoren
kan pege på samme proxy (`10.0.2.2:8572`), se `podcast-android/README.md`. Lint (`npm run lint`)
er ren — også de tre fejl, der lå i forvejen.

## Nyere tilføjelser (2026-07-26)
- **Kø grupperet pr. dag** (`groupByDay`/`dayLabel` i App.tsx): "I dag"/"I går"/ugedag (<7 dage)/
  fuld dato. Køen viser **kun uhørte**. Cover-**billede** som thumbnail (klik = afspil) i stedet for
  play-symbol (`.ep-thumb`). (Køen viser i dag også hørte afsnit, og knappen "✓ ryd herunder" er
  fjernet igen — se afsnittene nedenfor. Backendens `state.setMany` står stadig, ubrugt.)
- **"Læs mere"-modaler:** afsnit-modal (fuld `description`/show notes + billede + dato/tid/varighed +
  Afspil/Markér) og podcast-modal udvidet med cover/forfatter/kategorier/beskrivelse. Beskrivelser
  renderes med `dangerouslySetInnerHTML` (RSS-HTML; personlig app, lav risiko). Podcast-info hentes
  via `getPodcast` (action=`podcast`); `normalizePodcast` læser nu også `description`+`categories`.
- **Media Session API** (App.tsx useEffect på `current`): metadata (titel/podcast/artwork) +
  play/pause/seek±/next på låseskærm/notifikation → ordentlig **baggrundslytning** på Android.
- **Installerbar:** manglede før — havde kun ét SVG-ikon. Nu **PNG 192/512 + maskable-512**
  (`web/public/icon-*.png`, genereret fra `icon.svg` med headless-Chrome-render) i manifest;
  SW-cache bumpet **v2→v3** + PNG'er i APP_SHELL. (Android Chrome vil have PNG for install-prompt.)
- **PWA-verifikation:** app'en er single-user via `localStorage['podcast_device_id']`. En frisk
  browser har ingen favoritter → tom kø. For at teste kø-UI: seed en throwaway-device via API
  (`favorites.add` med feeds fra `search`), sæt localStorage i Selenium, reload. Husk at fjerne
  test-favoritterne bagefter (`favorites.remove`).

## Afspiller: progress bar + spol-knapper (2026-07-28)
- **Player-footeren** (`App.tsx` `<footer className="player">`) er nu **to rækker** (CSS: `.player`
  er `flex-direction: column`): øverst en **progress bar** (`.player-bar`: `mm:ss` · trækbar
  `<input type=range class=pseek>` · total `t:mm:ss`), nederst **kontrol-rækken**
  (`.player-controls`): **↺10 (spol 10 sek. tilbage)**, ▶/❚❚, **↻30 (spol 30 sek. frem)**, titel.
  Spol-knapperne er til hurtigt at hoppe over reklamer.
- **State:** `curTime`/`dur`/`seeking` i App. `onTimeUpdate` sætter `curTime` (ikke mens man
  trækker) + `dur`; `onLoadedMetadata` sætter `dur`; `playEpisode` initialiserer fra
  `positionSec`/`durationSec`. `skip(delta)` clamper til [0, duration]. Slideren opdaterer visning
  på `onChange` og sætter `audio.currentTime` først på `onMouseUp`/`onTouchEnd` (`onSeekInput`/
  `onSeekCommit`) så scrub ikke spammer seeks. `fmtClock()` formaterer sekunder → mm:ss/t:mm:ss.
- **Media Session** (låseskærm) opdateret til samme 10/30 sek + en `seekto`-handler (træk på
  notifikationens tidslinje). **SW-cache bumpet `nordpod-v4`→`v5`** (shell-ændring). Deploy: `web`.
- **PWA hang på gammelt JS (fixet s.d. i `main.tsx`):** brugeren så ikke de nye knapper efter deploy.
  Årsag: en **installeret PWA lukkes sjældent helt ned** — SW'en aktiverede godt nok den nye version
  (`skipWaiting`+`claim`), men **siden genindlæses aldrig**, så det gamle bundle blev hængende.
  Fix: `main.tsx` kalder nu `reg.update()` ved opstart **og** hver gang app'en kommer i forgrunden
  (`visibilitychange`), og genindlæser **én gang** på `controllerchange` (gardet med `hadController`
  så den allerførste registrering ikke trigger et reload). **Fremover slår deploys altså igennem af
  sig selv** ved næste gang app'en åbnes — cache-bump alene er ikke nok.
- **Verifikationstrick:** `device_id` er fast `allan-main`, så man kan indlæse den **live** side i
  Selenium (`scraper/.venv`) og se Allans rigtige kø — klik `.ep-thumb:not(.link)` for at afspille,
  og aflæs/klik `footer.player`. Brugt til at bevise at spol-knapperne virkede (+30/−10 på
  `audio.currentTime`) mens brugerens egen enhed viste gammelt UI.

## Fremdrift pr. afsnit i køen (2026-07-28)
- Hvert afsnit man er **i gang med** viser en tynd fremdriftsbjælke + "**X min tilbage**"
  (`EpisodeItem`: `.ep-progress`/`.ep-progress-fill`/`.ep-left`). Vises kun når `pos > 30 sek` og
  `pos < 99%` af varigheden, og ikke når afsnittet er hørt — ellers ville hver række støje.
- **Bevidst IKKE en trækbar slider pr. række:** i en scrollende liste rammer man den ved et uheld
  og flytter afspilningen. Fremdrift = visning i listen; seek sker i afspilleren nederst.
- **Live-opdatering:** `liveTime`-prop sendes kun til det afsnit der er `current` (så bjælken
  bevæger sig uden at re-rendere hele listen). `onTimeUpdate` patcher desuden `queue`/`detailEpisodes`
  med `positionSec` i samme 8-sek.-throttle som backend-gemningen, så bjælken forbliver korrekt
  når afsnittet ikke længere er `current`. Data fandtes i forvejen (`st.position_sec` joines i
  `podcast_newest_episodes`), så **ingen backend-ændring** var nødvendig.
- **NB ved test:** Selenium-tests mod live-siden skriver i Allans **rigtige** lytte-position
  (`allan-main`). Afspil helst et afsnit han er færdig med, eller nulstil bagefter via `state.set`.
  **Og omvendt:** hvis en position ændrer sig "af sig selv" under fejlsøgning, er det sandsynligvis
  Allan der lytter på telefonen samtidig — tjek ved at sample `position_sec` to gange med ~45 sek.
  mellemrum; vokser den i realtid, er det ægte lytning, ikke en efterladt testbrowser.

## "Fortsætter"-sektion (2026-07-28)
- Øverst i Kø-fanen vises **▶ Fortsætter** med de afsnit man er midt i (`.daygroup.continuing`,
  lys grøn boks). De **fjernes fra dag-grupperne** så de ikke optræder to gange.
- Fælles kriterie `isInProgress(pos, total, heard)` (>30 sek. inde, <99% færdig, ikke hørt) bruges
  af **både** sektionen og fremdriftsbjælken, så de aldrig kommer ud af trit.
- Sorteret **senest lyttet først** via `st.updated_at`. Kolonnen fandtes allerede i skemaet men blev
  ikke selekteret — nu med i `podcast_newest_episodes`/`podcast_feed_episodes` → `updatedAt` på
  `EpisodeRow`.
- **Migrations-faldgrube (vigtig):** `CREATE TABLE IF NOT EXISTS` tilføjer **ikke** nye kolonner til
  en tabel der allerede findes, så en kolonne tilføjet senere i skemaet mangler måske i den live DB.
  `?action=migrate` har derfor nu en **idempotent ALTER-liste** (`$alters`) der try/catch'er hver
  kolonne og returnerer `columnsAdded`. Kør den efter skemaændringer. (Her returnerede den `[]` =
  `updated_at` fandtes allerede.)

## RSS er nu PRIMÆR kilde for ALLE feeds (2026-07-29)
**Problem:** "Store Penge" havde et nyt afsnit (28/7) i Castbox, men ikke i app'en. **Årsag: ikke en
bug i app'en — Podcast Index sakker bagud.** PI er en *crawler*; `/episodes/byfeedid` for feedet
returnerede stadig 23/7 som nyeste, mens feedets eget RSS havde 28/7-afsnittet. En sammenligning af
alle 19 rigtige favoritter (cache vs. RSS) viste **3 feeds bagud**: Store Penge (5 dage),
**Børsen investor** og **Sådan investerer jeg** (7 dage). Resten var ajour — så det er sporadisk
crawl-lag, ikke systematisk nedbrud.
**Fix:** DR-allowlisten (`PODCAST_DIRECT_RSS_HOSTS`) er droppet. `podcast_feed_prefers_rss()`
returnerer nu true for **ethvert http(s) `feed_url`** → alle feeds læses direkte fra RSS, og
**Podcast Index bruges kun som fallback** hvis RSS-hentningen fejler (og til søgning/opdagelse,
som før). Sammen med den eksisterende DR-erfaring er reglen nu: *PI finder podcasts, RSS leverer
afsnit.*
- **`RSS_MAX_EPISODES = 60`** (ny) — kun de nyeste 60 importeres, samme dybde som PI leverede.
  **Vigtigt hvorfor:** feedene har 300-400 afsnit (Investeringspodcasten 427, Store Penge 312);
  tog vi dem alle, ville **køen** (som viser *uhørte*) blive oversvømmet af flere hundrede gamle
  afsnit. `rss_fetch_episodes()` sorterer derfor nyeste-først **før** den skærer (feeds kan ikke
  antages sorteret).
- **Teaser-prune er nu vindue-begrænset:** kun cachede afsnit **nyere end det ældste importerede**
  kan slettes. Ellers ville `$max`-afkortningen få gamle afsnit til at ligne "fjernet fra feedet".
- **episode_id bevares nu via `audio_url` først, titel+dato som fallback.** Hørt-tilstand hænger på
  `episode_id`, så id-churn = alt Allan har hørt dukker op igen som uhørt. `audio_url` er den
  stabile nøgle (PI gemte præcis feedets enclosure-URL). **Titel+dato-fallbacken er ikke pynt:**
  **art19**-feeds (`Casper 3080 Tikøb`, `Casper ringer til Frank`) hænger et per-kald-token på
  lyd-URL'en (`?rss_browser=BAhJIg` vs. `BAhJIh`), så audio-match giver 0 der — titel+dato reddede
  alle 10 afsnit.
- **Verificeret med en tør-kørsel FØR deploy** (hent RSS + app-cache for hver favorit og simulér
  matchningen): forudsagde 8 nye afsnit og **0 id-churn**. Live-resultatet blev **7 inserted /
  846 reused / 0 mistede id'er**. Gør det samme igen ved fremtidige ændringer i id-matchningen.
- **`feed_url` backfilles** (`podcast_backfill_feed_url`): nogle gamle favoritter blev gemt uden
  (fx `Genstart`), og uden den kan RSS ikke læses. Hentes fra PI's `/podcasts/byfeedid` én gang og
  gemmes på favoritten.
- **Podimo-favoritter springes eksplicit over** i `podcast_refresh_feed` (deres `feed_url` er en
  HTML-showside, ikke et RSS — de fyldes af HTPC-scraperen). Før virkede det ved et tilfælde fordi
  allowlisten kun matchede DR.
- **Ydelse målt:** alle 19 feeds hentet+parset på **3,8 s** i alt (max 8 pr. request → ~1,5 s).
  Ingen grund til at ændre `PODCAST_STALE_SECONDS` (30 min).
- **Tør-kørsel-faldgrube (Python):** `email.utils.parsedate_to_datetime` behandler RFC-2822-`-0000`
  som *naiv* tid, så `.timestamp()` fortolker den i lokal tid → alle art19-datoer var 2 timer
  forkerte og "matchede ikke". PHP's `strtotime` gør det rigtigt. Sæt `tzinfo=utc` når du
  simulerer serverens datoer i Python.

## DR: læs RSS DIREKTE, ikke via Podcast Index (2026-07-28)
**Problem:** "Ubegribeligt" viste 60 poster i app'en som alle var **smagsprøver på 33-40 sek**
(også de to uden "TEASER:" i titlen). Årsag: app'en henter afsnit fra **Podcast Index**, og PI's
afsnitsdata for feedet var teasere fra 2025-26 — mens **DR's eget RSS samtidig indeholdt 78 rigtige,
fulde 57-min-afsnit** (2022-2024). PI's feed-metadata sagde endda `episodeCount: 78`, så det var
kun PI's *afsnitsliste* der var gal.
**Fix:** `api/rssfeed.php` + `PODCAST_DIRECT_RSS_HOSTS` (`api.dr.dk`, `dr.dk`) i `podcast_store.php`:
for DR-feeds parses RSS'et selv (`rss_fetch_episodes`), og PI bruges kun som fallback hvis RSS
fejler. Ny action **`feed.refreshRss&id=<feedId>`** tvinger en genindlæsning.
- **Kritisk detalje — bevar `episode_id`:** hørt-tilstand og lytteposition hænger på `episode_id`.
  Nye id'er ville nulstille alt. `rss_refresh_feed` slår derfor eksisterende afsnit op på
  **titel+published_at** og genbruger id'et; ellers `rss_stable_id()` = `crc32(guid) & 0x7FFFFFFF`
  (deterministisk). Verificeret: 2. kørsel gav `reused:78, inserted:0`.
- **Teaser-oprydning er bevidst konservativ:** der slettes kun cachede afsnit der **både** mangler i
  RSS'et **og** er **≤120 sek** (`RSS_TEASER_MAX_SEC`). Så ægte gamle afsnit, som et kort RSS ikke
  når tilbage til, slettes aldrig.
- **Resultat:** Ubegribeligt 78 ind / 60 teasere ud · Brinkmanns briks 237 ind / **41 teasere ud** ·
  Sara & Monopolet 254 ind. Lyd verificeret (`audio/mpeg`, 82 MB, HTTP 200 efter 302-redirect).
- **DR's 2026-sæson er IKKE i noget RSS** — kun i DR Lyd. Se næste afsnit.

## DR: fulde afsnit via drpodcast.nu (2026-09-14)
**DR-sæsonerne fra 2025-26 er ikke længere link-out — de afspilles i app'en.** Det løser det, der
stod som uløst i afsnittet "DR Lyd: 2026-sæsonen" nedenfor: DR lægger kun en 40-sek. smagsprøve i
sit offentlige RSS, og lyd-URL'en kunne ikke skaffes fra DR Lyd (`api.dr.dk/radio/v4` giver 401 og
kræver en `x-apikey`, DR kalder serverside).

**[drpodcast.nu](https://drpodcast.nu/) genudgiver DR's feeds med de rigtige afsnit** — 677 shows,
ét feed pr. slug på `https://drpodcast.nu/<slug>/feed.xml`. Sitet **hoster ikke lyd**:
enclosure-URL'erne peger på DR's egen `api.dr.dk/radio/v1/assetlinks/...`, som svarer 302 til DR's
Akamai-CDN. Lyden hentes altså stadig fra DR; spejlet leverer kun den henvisning, DR har fjernet
fra sit eget feed.

- **`api/drpodcast.php`** er hele integrationen. `drpodcast_is_dr_feed()` genkender DR-podcasts
  (ikke DR TV), `drpodcast_slug_for()` finder showets slug, og `drpodcast_refresh()` henter det.
- **Slug'en gættes først ud fra DR's filnavn** (`ubegribeligt.xml` → `ubegribeligt`) og ellers på
  **normaliseret titel** via `chart_norm()`. Begge dele er nødvendige: Sara & Monopolet hedder
  `mads-monopolet-podcast.xml` hos DR og `sara-og-monopolet` på spejlet.
- **Forsiden parses for `data-slug`/`data-title`** (der er intet JSON-API) og caches et døgn i
  `podcast_chart_cache` under nøglen `drpodcast` — samme generiske tabel som hitlisterne, så
  ingen migrering var nødvendig.
- **`feed_url` på favoritten skiftes ALDRIG.** Spejlet vælges ved hentning i
  `podcast_refresh_feed()` (og i `feed.refreshRss`), og fejler det, læses DR's eget feed som før.
  Spejlet er en privat tjeneste, der genudgiver noget DR bevidst har trukket tilbage — den kan
  forsvinde, og så skal app'en bare falde tilbage til den tilstand den havde.

### Titel-fallback i `rss_refresh_feed` — uden den ville hørt-tilstand blive nulstillet
**Genstart er forskudt:** DR forsinker udgivelsen i sit eget RSS, så de samme afsnit står med
datoer 3-4 døgn senere end på spejlet (målt 2026-09-14: 801 af 887 fælles titler afveg, typisk
72-96 timer). Id-genbruget hang på lyd-URL og på titel+dato, og **ingen af delene matcher** ved et
kildeskift. `rss_refresh_feed()` har derfor nu **titel alene** som sidste udvej — kun for titler
der er entydige på *begge* sider, og kun hvis id'et ikke allerede er brugt i samme kørsel, så to
afsnit aldrig kan smelte sammen.

### Målt, før og efter (afspillelige afsnit i cachen)
Tørkørsel mod en kopi af produktionens cache (`test/toerkoersel_drpodcast.php`), derefter bekræftet
live med `feed.refreshRss`:

| Show | Før | Efter |
|---|---|---|
| Ubegribeligt | 80 | **138** |
| Sara & Monopolet | 192 | **200** |
| Brinkmanns briks | 187 | **200** |
| Genstart | 102 | **105** |
| Akkurat med Clement | 62 | 62 |
| Hjerteflimmer for voksne | 60 | 60 |

Ingen afsnit mistede sit `episode_id`. De to 40-sek. teasere pr. show blev ryddet som de skal,
og **link-out-rækkerne blev afspillelige med samme id** (Ubegribeligt 29, Brinkmann 13, Sara 10),
så selv manuelt satte hørt-mærker overlevede. `scrape_dr.py` fandt bagefter **0 nye link-outs** —
alt i DR Lyd er nu dækket af et afspilleligt afsnit. "Nanoteknologi", som var selve
eksempel-afsnittet på problemet, ligger nu i appen med 3443 sek. lyd.

**`scrape_dr.py` kører stadig** (cron `17 * * * *`). Den laver ingen nye link-outs, men dens
`prunedRedundant` er sikkerhedsnettet, hvis spejlet et øjeblik ikke dækker et afsnit. Sluk den
ikke uden at have et andet sikkerhedsnet.

### Test
`test/hent_produktion.py` henter Allans rigtige DR-favoritter og deres cachede afsnit fra den live
app til `/tmp/produktion.json`; `test/toerkoersel_drpodcast.php` seeder en engangs-MariaDB med dem,
kører den nye kode, simulerer `dr.ingest`'s oprydning og kræver at intet rigtigt afsnit mister sit
id, at antallet af afspillelige afsnit stiger, og at der ikke står link-out-dubletter tilbage.
Kør den før enhver ændring i kildevalget — den er billig og fanger præcis det, der gør ondt.

Engangsbasen ligger på HTPC's MariaDB og oprettes sådan her, hvis den er væk:

```bash
sudo mariadb -e "CREATE DATABASE IF NOT EXISTS podcast_toer;
  CREATE USER IF NOT EXISTS podtest@localhost IDENTIFIED BY 'podtest';
  GRANT ALL ON podcast_toer.* TO podtest@localhost; FLUSH PRIVILEGES;"
```

`test/test_viaplay.php` bruger den samme base.

## DR Lyd: 2026-sæsonen (undersøgt 2026-07-28)
**Overhalet 2026-09-14 — se afsnittet om drpodcast.nu ovenfor.** Afsnittene herunder er stadig
rigtige om DR's egne endpoints, men konklusionen "2026-sæsonen er realistisk link-out" holder
ikke længere.

DR lægger kun en **40-sek teaser** i det offentlige feed; det fulde afsnit (57 min) ligger i DR Lyd.
Fx teaser "Nanoteknologi" (40 s, 25/6-2026) ↔ rigtigt afsnit "Nanoteknologi" (**57 min**, samme dato).
- **Afsnitsdata kan hentes uden login:** show-siden (`https://www.dr.dk/lyd/special-radio/
  ubegribeligt-3455554599000`) har `__NEXT_DATA__` → `props.pageProps.episodesGroups[].items` med
  `productionNumber`, `slug`, `durationMilliseconds`, `hasAudioAssets`, `presentationUrl`,
  `learnId` (25 afsnit i 2026-gruppen).
- **Lyd-URL kunne IKKE skaffes:** `api.dr.dk/radio/v4/...` giver **401** (kræver `x-apikey`),
  nøglen er **ikke** i browser-bundlen (DR kalder serverside), ingen mp3/m3u8 i sidens HTML
  (kun live-radio-streams), og et afspilnings-klik i headless gav ingen asset-URL. **`login.dr.dk`
  indlæses på siden** → peger på krav om DR-konto. Derfor er 2026-sæsonen realistisk **link-out**,
  som Podimo — ikke afspilning i app'en. (DR's egen show-beskrivelse siger da også "Hør alle afsnit
  i DR Lyd".)
- **BYGGET: `scraper/scrape_dr.py`** (+ `run_dr.sh`, cron **`17 * * * *`**, log `scrape_dr.log`).
  **Kræver INGEN browser** — modsat Podimo-scraperen: `__NEXT_DATA__` ligger i server-HTML'en, så
  ren `requests` er nok. Flow: favoritter → behold `dr.dk`-feeds → DR Lyd-sidens URL fra Podcast
  Index' `link`-felt (`?action=podcast`) → parse `episodesGroups[].items` (kun `hasAudioAssets`) →
  POST `?action=dr.ingest`.
- **`dr.ingest`** gemmer dem som link-out (`audio_url` NULL, `link_url` = `presentationUrl`) på det
  **eksisterende** DR-feed, så de står sammen med RSS-afsnittene. `episode_id = rss_stable_id(
  productionNumber)` (deterministisk, kolliderer ikke med PI's meget større id'er).
- **Dublet-reglen er DATO, ikke titel (vigtig lære):** første forsøg matchede på titel og fandt
  **nul** dubletter — DR Lyd og RSS navngiver afsnit forskelligt (fx "Sara & Monopolet 27. juni" vs.
  dagens tema), så der blev lavet 24 + 16 overflødige link-outs for Sara/Brinkmann, hvis RSS
  **allerede er aktuelt**. Nu springes et afsnit over hvis der findes et **afspilleligt** afsnit
  samme **udgivelsesdag**, og endpointet **rydder selv op** i tidligere link-outs der nu er dækket
  (`prunedRedundant`). Efter fix: Ubegribeligt 78 afspillelige + 25 link-out (2026), Sara 194+6,
  Brinkmann 191+9 — **0 overflødige**.
- **Kun indeværende år:** serie-siden leverer kun det aktuelle års gruppe udfyldt (øvrige år loades
  først ved klik), hvilket er rigeligt til "hvad er nyt".

## Sonos-afspilning (undersøgt 2026-07-28 — IKKE bygget, bruger sagde "ikke nu")
Spørgsmål: kan app'en streame til Sonos? **Ja, men aldrig direkte fra browseren.** Tre uafhængige
blokeringer: (1) **Sonos understøtter ikke Google Cast**, så Chromes cast-knap finder dem aldrig;
(2) **AirPlay 2** findes på Move 2 + Amp, men kun fra Apple-enheder — Allan er på Pixel;
(3) app'en kører **HTTPS** og Sonos styres over **HTTP på en lokal IP** → browseren blokerer det som
mixed content, og Sonos sender heller ingen CORS-headere. Gælder også på eget WiFi.
**Det der gør det muligt:** Sonos afspiller fint en almindelig **HTTPS-lyd-URL**, og afsnittenes
`audio_url` er præcis det (verificeret: DR-lyd = `audio/mpeg`, 82 MB, HTTP 200).
**Skitseret løsning** (samme mønster som deal-radar/Podimo — *HTPC er motoren, aogj.com er
postkassen*): app → POST "afspil <audio_url> i <rum>" til aogj.com → HTPC poller hvert par sekunder
→ SOAP `SetAVTransportURI` + `Play` mod `http://<sonos-ip>:1400/MediaRenderer/AVTransport/Control`
(se det eksisterende `sonos_random_track` shell_command i HA's `configuration.yaml` som SOAP-skabelon).
Virker også uden for hjemmet. Forsinkelse = polling-intervallet.
**Forbehold:** Podimo- og DR-link-out-afsnit har **ingen `audio_url`** og kan derfor ikke sendes til
Sonos. Højttaler-IP'er er DHCP → find dem ved at scanne TCP 1400 (se workspace-`CLAUDE.md`).

## Popularitet / hitlister (2026-07-28)
**Konklusion på "kan vi vise downloadtal?": NEJ til ægte downloadtal.** De er private hos
hosting-udbyderen (Podtrac/Acast/Libsyn m.fl.) og udstilles intet offentligt sted. Undersøgt og
afvist: **Podcast Index har INGEN popularitetsfelter** (feed-objektet har kun `priority` =
crawl-prioritet, ikke popularitet — verificeret på et rigtigt feed). **Spotify** har *ingen*
`popularity` på episode-objektet og kræver bruger-OAuth → droppet.
**Valgt løsning: Apples danske hitlister** — gratis, ingen API-nøgle, dansk:
- `https://rss.marketingtools.apple.com/api/v2/dk/podcasts/top/50/podcasts.json` → **top 50 podcasts**
  (max er 50; `top/100` og `/200` fejler). Felter: `name`, `artistName`, `id` (= iTunes-id), `artworkUrl100`.
- `.../top/25/podcast-episodes.json` → **"Trending Episodes"**, 25 afsnit. **NB:** listen har
  **hverken `collectionId` eller `collectionName`** (kun `name` + `artistName`), så afsnit kan
  **kun matches på titel**.
- **Backend `api/charts.php`** + action **`charts`** (`?force=1` forbigår cache). Cacher i tabellen
  `podcast_chart_cache` i **6 timer** (Apple opdaterer ~dagligt). Falder tilbage til **stale cache**
  hvis Apple er nede — hellere gamle tal end ingen.
- **Matchning:** `chart_norm()` (PHP) og `chartNorm()` (App.tsx) **skal holdes identiske** —
  lowercase, fjern emoji + tegnsætning, kollaps whitespace. Serveren sender en færdig `norm`-nøgle.
  Podcasts matches på iTunes-id hvis kendt, ellers normaliseret titel (vi gemmer p.t. ikke
  `itunes_id` på favoritter — titel-match er nok i praksis).
- **UI:** 🔥 `#N i DK`-chip (`.hot`) på afsnit i køen; `#N i DK`-chip (`.rank`) på podcast-kort
  (Favoritter + Udforsk); og **"🇩🇰 Mest populære i Danmark lige nu"** — hele top-50-listen i
  **Udforsk** (klik = søg podcasten frem i Podcast Index så den kan følges). Hitlisten er bevidst
  **fejl-tolerant**: slår `getCharts()` fejl, vises intet, og resten af app'en er upåvirket.
- **Realistisk dækning:** kun 3 af Allans 22 favoritter lå i top-50, og 3 afsnit i køen var trending.
  Det er forventet — det er et *highlight*, ikke et tal på alt. Der findes ingen gratis kilde til
  et popularitetstal for **enhver** podcast (Listen Notes' "Listen Score" kræver betalt API-nøgle).

## Castbox-feature-vurdering (2026-07-28)
Allan bruger til dagligt **Castbox**; vi gennemgik dens features. **Besluttet/bygget:** spol ±10/30,
fremdrift i kø, Fortsætter-sektion, **offline download** (se eget afsnit nedenfor).
**Endnu ikke besluttet:** afspilningshastighed, sleep timer, auto-spring-intro pr. podcast,
volume boost. **Vurderet uegnet:** in-audio-søgning (kræver transskribering), CarPlay/Watch/Alexa/
FM-radio (kan ikke i en PWA). Cross-device sync **har** vi allerede (fast `allan-main`).

## Offline-download (BYGGET 2026-08-17)
Bygget til en køretur til Nordkapp uden mobildækning hele vejen. `web/src/lib/downloads.ts` +
`web/src/lib/offline.ts` + ny **Hentet**-fane. Ingen backend-ændring — deploy kun `web`.

**Lyden hentes med `fetch(url, {mode:'no-cors'})` og lægges i Cache API; service workeren
serverer den, så `<audio src=afsnittets rigtige URL>` virker uændret uden dækning.**
Tre målinger afgjorde designet — gentag dem før du laver om på det:
- **CORS findes stort set ikke på lyd-CDN'erne.** Målt i rigtig Chrome fra `aogj.com`-origin
  (2026-08-17): kun **3 af 7** værter i Allans kø tillader en læsbar fetch — `api.dr.dk`,
  `traffic.omny.fm`, `api.spreaker.com`. `media.pod.space`, `www.buzzsprout.com` og **begge**
  `simplecastaudio`-værter fejler med "TypeError: Failed to fetch". Den gamle note om at 5 af 6
  sendte CORS var **forkert** (den så kun på første hop; ACAO mangler på det hop hvor bytes
  leveres, bl.a. fordi CloudFront cacher svaret uden `Vary: Origin`). **Kan ikke ses med curl.**
- **Den læsbare Blob-vej blev afprøvet og FRAVALGT.** Man kan godt hente en Blob fra de tre
  CORS-værter og få procentvis fremdrift, men et `Response` man selv bygger i JS er ikke
  byte-range-dueligt: `audio.seekable` blev **[0,0]** og spoling var umulig. Derfor ingen
  download-procent — kun spinner pr. afsnit og "N af M" ved bulk.
- **Opaque virker derimod perfekt, på alle værter.** Verificeret ende-til-ende: varighed korrekt,
  `seekable` = hele filen, spoling til slutningen lander rigtigt og afspilningen kører videre —
  også med netværket slået fra. Chrome er **spolbar ca. 250 ms** efter start (den skal læse filen
  ind fra cachen først); mål på `seekable`, ikke på et fast `setTimeout`, hvis du tester det.

Faldgruber der er håndteret, og som du ikke må rulle tilbage:
- **`AUDIO_CACHE` ('nordpod-audio-v1') skal stå i `KEEP` i sw.js' activate-handler.** Den slettede
  før alt der ikke var det aktuelle `CACHE_NAME` — dvs. næste deploy ville have slettet alle
  hentede afsnit, værst tænkeligt midt på turen.
- **Hver download verificeres ved at afspille metadata før den tælles med.** Et opaque svar har
  **altid status 0**, så et 403 fra CDN'et ligner en vellykket hentning indtil man står uden
  dækning. Størrelsen kan ikke afsløre det: Chrome polstrer opaque svar tilfældigt — **samme
  fejlside målte 2, 7,2, 9,9 og 13,7 MB i fire forsøg**. Fejler kontrollen, slettes filen igen og
  afsnittet markeres ikke som hentet. Af samme grund vises **skønnet** størrelse pr. afsnit
  (≈1 MB/min), mens totalen kommer fra `navigator.storage.estimate()`.
- **App'en skal kunne ÅBNE offline, ikke bare afspille.** Alt indhold kom fra `api/index.php`, som
  er dødt uden net. Køen og favoritterne gemmes derfor som øjebliksbillede i localStorage og
  bruges som startværdi (lazy `useState`, ikke en effect — `react-hooks/set-state-in-effect`).
- **Lytning må ikke gå tabt.** `state.set` fejler offline, og hørt/position ligger kun på serveren,
  så to uger uden dækning ville nulstille alt. Alle skrivninger går gennem `saveStateResilient()`,
  som lægger dem i en udbakke (én post pr. afsnit, nyeste felt vinder) og sender dem på
  `online`-hændelsen. Derefter genhentes køen, så hørte afsnit forsvinder.
- (Auto-videre havde en offline-regel om kun at hoppe til hentede afsnit. Den er væk sammen med
  auto-videre selv, 2026-08-22 — app'en stopper nu altid efter et afsnit.)
- `navigator.storage.persist()` kaldes ved første download; uden den må Android smide filerne væk.

**Sådan testes det uden at deploye** (service workers kræver HTTPS *eller* localhost):
byg `web/dist`, og server det på `http://localhost:8572/podcast/` med en lille Python-proxy der
videresender `/podcast/api/*` til `https://aogj.com/podcast/api/index.php`. Så kører app'en med
rigtig SW + Cache API mod de rigtige data. Offline simuleres med **både** CDP
`Network.emulateNetworkConditions {offline:true}` **og** en override af `navigator.onLine` —
CDP alene ændrer ikke `navigator.onLine`, og app'en træffer beslutninger på den.
**NB:** `device_id` er hardkodet til `allan-main` (`lib/device.ts`), så en test kan ikke få sin
egen bruger — undgå at klikke hørt-knapper, eller ryd udbakken før forbindelsen kommer tilbage.

**`www.buzzsprout.com` afviser HTPC** (Cloudflare, 403) — dens afsnit kan hverken hentes eller
streames derfra, heller ikke i en rigtig browser. Det er **ikke** en fejl i app'en; på Allans
telefon virker de. Brug den som testtilfælde for fejlhåndteringen.

## Podimo-integration (BYGGET 2026-07-27)
Podimo er paywalled → Podcast Index kender dem ikke, og lyden er DRM-låst (kan ikke afspilles
in-app). Men **offentlige shows viser afsnitslisten uden login** (ikke alle — nogle er helt
eksklusive). Løsning = **link-out** (besked om nye afsnit + "↗ åbn hos Podimo").
- **one.com kan IKKE scrape Podimo** (JS + Cloudflare Turnstile). Derfor en **HTPC-scraper**:
  `scraper/scrape_podimo.py` (egen venv `scraper/.venv`, Selenium+requests), **cron hvert 30. min**
  (`scraper/run.sh` → `scrape.log`). Den henter `favorites.list?deviceId=allan-main`, filtrerer
  `added_via=='podimo'`, renderer hver show-side headless og POSTer afsnit til `podimo.ingest`.
- **Udtræk (robust):** Podimo indlejrer per-afsnit **`<script id="episodeSeo<uuid>" type=ld+json>`
  PodcastEpisode**-blokke → `name`/`datePublished`/`description`/`duration`(ISO PT#S)/`url`. Show-
  titel fra **`<h1>`** (ren; og:title har tagline + "| Eksklusivt på Podimo"), billede fra
  `og:image`, afsnits-artwork fra DOM-kortenes `img`. Kun de nyeste ~15 har ld+json (nok til "nyt").
- **Backend:** `podimo.add` (frontend: indsæt Podimo show-URL i "tilføj via URL"-boksen — App.tsx
  `addByUrl` router på `podimo.com/../shows/`) og `podimo.ingest` (scraper). **Syntetisk
  `feed_id = -crc32(slug)`** (negativ → kolliderer ikke med Podcast Index' positive id'er),
  **`episode_id = crc32(uuid)`** (episode_id-kolonnen er BIGINT, kan ikke rumme Podimos UUID).
  `audio_url` NULL + `link_url` = Podimo-episode-URL → frontendens eksisterende link-out-visning
  (`↗`). **Regex-delimiter:** brug `~...~` ikke `#...#` (mønstret har `#` i `[^/?#]`).
  On-open PI-refresh (`podcast_store.php`) springer `added_via='podimo'` over.
- Seedet+verificeret: Her Går Det Godt + Casper ringer til Frank (15 afsnit hver, link-out i køen).
  **Note:** Podimo-afsnit uden `audio_url` kan ikke afspilles — kun link-out.

## Link-out UX + kilde-mærkater (2026-07-27)
- **Kilde-mærkat** pr. afsnit (App.tsx `sourceOf`) — fra 17/11 kun på afsnit, der ikke kan spilles i app'en: udledt af lyd-/link-domænet (Podimo/DR/Acast/
  Omny/Megaphone/…). Vist som farvet chip (`.src`, Podimo lilla, DR blå).
- **VIGTIG Android-faldgrube:** i en **installeret PWA (standalone) på Android blokeres
  `window.open(url,'_blank')`** — derfor "skete der ikke noget" når man trykkede afspil på et
  Podimo/DR-afsnit uden in-app-lyd. Fix: tryk på et ikke-afspilleligt afsnit åbner nu en **pop-up
  (afsnit-modalen)** med en **ægte `<a href target=_blank>`-knap** ("↗ Åbn hos <udbyder>") — ægte
  ankre virker i standalone, JS-`window.open` gør ikke. Brug ALDRIG `window.open` til eksterne links.
- **Robusthed:** hvis et afsnit *har* `audio_url` men afspilningen fejler (`<audio> onError`, fx DR
  geo/app-only), sættes `playErrorId` og samme link-out-pop-up vises (i stedet for tavshed).

## Podimo (oprindelig undersøgelse 2026-07-26)
Bruger vil have Podimo-shows (fx "Casper ringer til Frank") i køen. Podimo er paywalled → Podcast
Index kender dem ikke. **Fund:** direkte HTTP giver **403** (bot-beskyttelse/Cloudflare Turnstile);
**Selenium (rigtig browser) kommer forbi**, MEN **udlogget viser show-siden ingen afsnitsliste** —
kun "Kun på Podimo/Prøv gratis". Så afsnit + datoer kræver **Allans Podimo-login** (som FB-flowet).
Lyden er DRM-låst → kan ikke afspilles i app'en; realistisk plan = **link-out** ("åbn hos Podimo",
som DR/paywall-afsnit allerede gør) så man kun får besked om nye afsnit. Afventer bruger-beslutning
(kræver login + er en selvstændig integration: "tilføj Podimo-show via URL" + Selenium-scraper +
gemme som `link_url`-afsnit uden `audio_url`).

## one.com serverer kun 2 samtidige PHP-kald (2026-08-10) — VIGTIGST
Det var **den egentlige** kilde til det ~1 sekund brugeren så. Målt i browseren mod den live side:

| samtidige kald | resultat |
|---|---|
| 1 | 13 ms |
| 2 | 17 ms |
| 3 | én af dem **1030 ms** |
| 4 | to af dem **~1015 ms** |

Hosten parkerer altså kald nr. 3+ i **præcis ét sekund**. Ventetiden ligger i TTFB, ikke i
connect/TLS, og forbindelsen er genbrugt — det er serverside. App'en fyrede før fire kald af på
mount (`favorites.list` + `episodes.newest` + `discover` + `charts`), så **ét tilfældigt af dem**
betalte sekundet; ramte det køen, stod siden tom imens.
- **Fix: `MAX_INFLIGHT = 2` i `web/src/lib/api.ts`.** Alle kald går gennem `apiGet`/`apiPost`/
  `apiDelete`, som er kø-styret af `limited()`. Det gælder derfor også modaler (`getPodcast` +
  `feedEpisodes` samtidig) — ikke kun opstarten.
- **FÆLDE ved fejlsøgning: det kan IKKE ses med curl.** Tre samtidige `curl` svarer alle på 40-80 ms,
  fordi hver får sin egen TCP-forbindelse. Grænsen viser sig kun fra en rigtig browser. Brug
  `performance.getEntriesByType('resource')` i Selenium og se på `responseStart - requestStart`.
- Gælder efter alt at dømme **hele aogj.com** (delt hosting), altså også `todo`, `fryser`,
  `superbits`, `bio`, `temp_sensors`. Hold antallet af parallelle API-kald på 2.

## Kø-load: cache først, feed-tjek bagefter (2026-08-10)
**Problem:** ved åbning viste køen "Alt er hørt 🎉" i ca. 1 sek., og derefter kom alt indholdet.
**Årsag — ikke databasen:** `episodes.newest` kaldte `podcast_refresh_stale_favorites()` **før**
den svarede, dvs. den hentede op til 8 forældede feeds' RSS over nettet (målt **0,15-0,38 sek. pr.
feed** med `feed.refreshRss` → 1-3 sek. i alt) inden den sendte den cache den allerede havde
liggende. Imens var `favorites.list` (~0,1 sek.) forlængst hjemme, så `favorites.length > 0 &&
unheardCount === 0` var sandt → tom-tilstanden blev tegnet. Selve SQL'en er ~80 ms.
**Fix, tre dele:**
- **Split af endpointet.** `episodes.newest` er nu **ren cache-læsning** (rører aldrig nettet).
  Refresh'en har fået sit eget `episodes.refresh`, som frontenden kalder **efter** at køen er
  tegnet. Det returnerer `feeds`/`inserted`/`changed`, og køen genhentes **kun** hvis `changed` —
  som regel er der intet nyt, og så koster baggrundstjekket ingen ekstra payload.
  `podcast_refresh_feed()` returnerer derfor nu et antal i stedet for `void`.
- **Tom-tilstanden må ikke gætte.** Ny `queueLoaded`-state: en tom kø betyder kun "alt er hørt"
  når vi rent faktisk **har** hentet den. Under load vises "Henter køen…", og over listen en
  spinner (`.feedcheck`) mens `episodes.refresh` arbejder — cachen står bag den imens.
- **Payload skåret ned.** Køen hentede alle 200 nyeste rækker med alt indhold: målt **132 af 200
  rækker hørte = 201 KB af 298 KB** (`description` alene er 49 %). Selve bortfiltreringen af hørte
  rækker er rullet tilbage 2026-08-21 — køen viser dem igen, se afsnittet nedenfor — men
  beskrivelsen udelades stadig for hørte afsnit.
  **FÆLDE fra dengang, hvis du genindfører en ydre forespørgsel:** den **skal** have sin
  egen `ORDER BY`. MariaDB bruger kun den indre `ORDER BY` til at afgøre hvilke rækker `LIMIT`
  beholder — rækkefølgen *ud af* en afledt tabel er udefineret. Køen kom blandet ud (9 brud på 65
  rækker), hvilket viste sig som **gentagne dag-overskrifter** ("Onsdag" efter "03. August").
  Tjek altid sorteringen efter et skema-/forespørgselsindgreb, ikke bare antallet af rækker.
- **`discover` udskudt:** Udforsk-listen (~0,7 sek. hos Podcast Index) hentes nu først når fanen
  åbnes, fra klik-handleren (ikke en effect — `react-hooks/set-state-in-effect` afviser det).
  Før kørte den på mount og var et af de fire kald der ramte 2-kalds-loftet ovenfor.
- **Målt resultat (Selenium mod live siden, kold browser):** afsnit på skærmen efter **~130 ms**
  mod **1143 ms** før. "Alt er hørt" blinker ikke længere forbi. SW-cache bumpet til `nordpod-v7`.

## "Fortsætter" ligger nu i kronologien (2026-08-10)
Sektionen øverst er **fjernet**. Afsnit man er i gang med bliver liggende i deres normale
dag-gruppe (det er kronologien der er pointen), og markeres i stedet på **selve rækken**:
`.episode.continuing` = samme lysegrønne flade som den gamle boks + en terracotta-kant, plus en
"▶ Fortsætter"-chip i meta-linjen. Fremdriftsbjælken og "X min tilbage" var der allerede og styres
af samme `isInProgress()`. Dag-grupperne filtrerer ikke længere in-progress-afsnit fra.

## Køen viser nu også HØRTE afsnit (2026-08-21)
Hørte afsnit forsvandt før ud af køen. Nu bliver de liggende på deres **kronologiske plads** og
markeres i stedet: `.episode.heard` (tonet ned, gråtonet cover, dæmpet titel) + et grønt
**"✓ Hørt"**-mærkat i meta-linjen. Dag-overskriften viser "**X af Y uhørte**" på dage hvor noget er
hørt. `groupByDay()` får hele køen — ikke `queue.filter(!playedAt)` som før.
- **`$unheardOnly` er væk fra `podcast_newest_episodes()`**; vinduet er igen "de 200 nyeste afsnit".
- **Men payload-lærdommen holder:** `description` sendes **kun for uhørte** rækker
  (`CASE WHEN st.played_at IS NULL THEN e.description ELSE NULL END`). Målt live efter deploy:
  200 rækker = **278 KB** mod 212 KB for de 118 uhørte alene — uden det trick ~360 KB.
- **"Læs mere" på et hørt afsnit henter teksten ved behov:** nyt endpoint **`episode.get`**
  (`&feedId=&id=` → `podcast_episode()`, PK-opslag), frontend `episodeDescription()` +
  `showEpisode()` i App.tsx. Svaret patches ind i `queue`/`detailEpisodes`, så det kun hentes én
  gang pr. afsnit; imens står der "Henter beskrivelse…". Offline fejler kaldet stille, og pop-up'en
  viser "Ingen beskrivelse."
- Alt andet regner stadig på `!playedAt`: uhørt-tælleren, fane-badget og bulk-hentning.
- Verificeret i rigtig Chrome mod den live side: 200 rækker, 82 hørte spredt **mellem** de uhørte,
  82 "Hørt"-mærkater, og beskrivelsen hentet efter klik på et hørt afsnit.

## Udforsk: søgetræffere ØVERST (2026-08-21)
Hitlisten (Apples top 50) lå altid før resultat-gitteret, så et søgeresultat landede ~3.100 px nede
på en telefon — man kunne ikke se hvad man havde fundet. Nu styrer **`searchedFor`** (hvad
`results` er et svar *på*; `''` = discover-listen) rækkefølgen:
- **Har man søgt:** træfferne står lige under søgefeltet med overskriften "N træffere for “…”" +
  **✕ Ryd søgning**, og hitlisten foldes sammen nedenunder (`<details class="charts charts-fold">`).
  Målt efter deploy: første kort på **y=380**, hitlisten på y=742, sidehøjde 943 px mod ~3.100 før.
- **Uden søgning:** som før — hitlisten øverst, discover-gitteret under.
- Alle indgange går gennem **`runSearchFor()`** (søgeknap/Enter, klik på hitlisten, "ryd"), så
  `searchedFor` aldrig kan komme ud af trit med `results`. Tom søgning = discover igen.
- Tomt resultat siger det nu ("Ingen podcasts matchede …") og foreslår "Alle sprog" hvis
  sprogfiltret står på **Kun dansk** — ellers ligner et bortfiltreret resultat en fejl.

## Bil og baggrund: Media Session udvidet (2026-08-22)
To klager: (1) afspilleren forsvinder fra notifikationsskuffen få minutter efter man pauser,
mens Castbox bliver stående i timevis; (2) i Teslaen kan man kun pause/afspille, ikke spole.

- **Bilens frem/tilbage er nu spol: `nexttrack` = +30 sek., `previoustrack` = −10 sek.**
  Biler sender kun AVRCP-kommandoer over Bluetooth, og **der findes ingen "spol 30 sek."-kommando**
  — rattet/skærmen sender "næste/forrige nummer". Derfor er de to knapper bundet til `skip()`
  ligesom ↻30/↺10 i appen. **Konsekvens:** man kan ikke længere springe til næste afsnit fra
  bilen. Vil man have springet tilbage, er det `nexttrack` → et "spil næste"-kald igen. `seekforward`/`seekbackward` (hold nede) peger på de samme ±30/−10.
- **`setPositionState()`** kaldes ved start/pause/spol/metadata (`syncPositionState()`), så bilens
  og låseskærmens tidslinje viser forløbet tid og varighed. `playbackState` sættes nu eksplicit —
  ellers ville keep-alive nedenfor få systemet til at tro der stadig afspilles.
- **Keep-alive: `web/src/lib/keepalive.ts`.** En PWA har ingen foreground service, så en pauset
  app er bare en baggrundsfane: Chrome fryser den, og Android kasserer den ved hukommelsespres.
  Modtrækket er at afspille **lydløs lyd** mens der er pauset — så regner Android app'en for
  "afspiller lyd" og lader den være. To ting må ikke ændres:
  - Lyden må **ikke** være `muted` eller have `volume = 0` — en dæmpet strøm tæller ikke som
    afspilning, og så holder trickget ingenting i live. WAV'en er tavs i stedet (8-bit PCM,
    værdien 128 = nul-udsving), bygget i kode så der ikke skal caches en ekstra fil.
  - Den **stopper af sig selv efter `LIMIT_MS`, og grænsen er ikke den samme to steder**:
    **2 timer i Teslas browser, 10 minutter alle andre steder.** Keep-alive holder lydfokus og
    en åben Bluetooth-kanal, så den må ikke køre i det uendelige — men prisen er vidt forskellig.
    På telefonen koster den batteri. I bilen er bilen selv lydkilden, og til gengæld er det dér,
    den betyder mest: Tesla lukker browseren når man forlader den, og er langsom til at hente
    siden frem igen. Kører der lyd, bliver browseren liggende i baggrunden — også med et andet
    vindue åbent ved siden af. Genkendes på `Tesla/<version>` sidst i user agent
    (`… Safari/537.36 Tesla/2021.36.5.5-…`); holder Tesla op med det, falder vi tilbage til de
    ti minutter, hvilket er den ufarlige vej at fejle på.
  Starter i `<audio onPause>` (kun når et afsnit er i gang og ikke er slut — afsnittets slutning
  er også en "pause"), stopper i `onPlay`. Verificeret i Chrome: den genererede WAV afspilles og
  looper, og `playbackState` skifter korrekt playing/paused.
- **Positionen gemmes nu med det samme** ved pause og når app'en ryger i baggrunden
  (`savePositionNow()` på `visibilitychange`/`pagehide`), ikke kun hvert 8. sekund. På `pagehide`
  bruges **`navigator.sendBeacon`** (`beaconState()` i offline.ts) — en axios-POST aflyses sammen
  med siden når Android dræber den. Fejler beacon'en, ryger skrivningen i udbakken.
- **Kan ikke testes herfra:** selve bilens knapper kræver en Bluetooth-enhed. Headless Chrome kan
  hverken sende AVRCP-kommandoer eller vise notifikationsskuffen — det skal afprøves på telefonen.
- **Telefonside (ikke kode):** Chrome skal stå til **Ubegrænset** batteriforbrug
  (Indstillinger → Apps → Chrome → Batteri), ellers dræber Android baggrundsprocessen uanset hvad
  app'en gør. Androids "medie-genoptagelse" (den chip der bliver liggende efter en app er lukket)
  kræver en `MediaBrowserService` og kan **ikke** lade sig gøre fra web.

## Ingen auto-videre: app'en stopper efter hvert afsnit (2026-08-22)
Bruger-beslutning: **app'en må aldrig selv starte det næste afsnit.** `onEnded` markerer afsnittet
hørt, pauser lyden, stopper keep-alive og rydder afspilleren — den leder ikke længere efter "næste
uhørte". Rul det ikke tilbage uden at spørge.

## DR TV som link-out (2026-08-22)
Debatten og Deadline (og alt andet i DRTV) kan nu følges som en podcast. Video kan **ikke**
afspilles i appen — afsnittene gemmes uden `audio_url` med `link_url` til dr.dk, så frontendens
eksisterende link-out-visning (↗ + pop-up) bruges uændret. `api/drtv.php` er hele integrationen.

- **API'et (sniffet i browseren, ingen login nødvendig):** vært **`prod95-cdn.dr-massive.com`**
  (fra DRTV-sidens egen `env.CLIENT_SERVICE_CDN_URL`). To endpoints er nok:
  `/api/v2/search?term=…` og `/api/page?path=/serie/<slug>_<id>`.
  **Tre fælder:** `sub` skal være **`Anonymous2`** (`Anonymous` giver 401); søgningen kræver en
  vilkårlig **`sessionId`** (UUID), ellers 400; og den gamle vært `production-cdn.dr-massive.com`
  svarer 401 på alt. Svaret er gzip'et — husk `CURLOPT_ENCODING => ''`.
- **Datoen ligger i `customFields.AvailableFrom`** (UTC ISO). Afsnittene har hverken
  `broadcastDate` eller `releaseDate`, så uden det felt ville alt lande i "Uden dato" i køen.
  Afsnit med en dato i fremtiden springes over.
- **Serie-siden svarer med den AKTUELLE sæson** i `item.episodes.items` (Debatten 19, Deadline 16).
  Det er "hvad er nyt", præcis som DR Lyd-integrationen — ingen paginering, ingen gamle sæsoner.
- **Id'er:** `feed_id = -crc32('drtv:' + show-sti)` (negativ som Podimos, kolliderer aldrig med
  Podcast Index' positive id'er) og `episode_id = rss_stable_id('drtv:' + DRTV's numeriske id)`
  (deterministisk → hørt-tilstand overlever en genindlæsning). Show-stien (`/serie/deadline_7111`)
  er nøglen, **ikke** sæson-stien, så søgning og "tilføj via URL" giver samme feed.
- **Opdatering kræver ingen scraper og ingen cron:** one.com kan selv nå dr-massive (verificeret
  live). `podcast_refresh_feed()` vælger DR TV-vejen ud fra **feed-URL'en** (`dr.dk/drtv`), ikke
  ud fra `added_via`, så en serie tilføjet via URL-boksen opfører sig som en fulgt fra søgningen.
- **Søgningen i Udforsk henter DR TV parallelt med Podcast Index** og lægger TV-træfferne
  **øverst** (få og præcise mod PI's snesevis). Fejler DR, vises kun podcastene.
- **Markering:** feed-objektet har `kind: 'tv'` → blåt **📺 TV**-mærkat på kortet (også i
  Favoritter, via `added_via='drtv'`), og hvert afsnit får et **📺 DR TV**-mærkat + "ses hos DR TV".
  Frontenden kender TV-afsnit på `link_url` (`/drtv/`), se `isTvEpisode()`.
- **`episodes.feed` accepterer nu negative feed-id'er** — før afviste den dem med 422, så hverken
  Podimo-shows eller TV-serier kunne åbnes fra Favoritter.
- **Bemærk sæson-hullet:** Debattens sæson sluttede 11. juni, så serien har ingen afsnit inden for
  køens vindue (de 200 nyeste) før den nye sæson går i gang. Afsnittene ligger der — de ses ved at
  åbne serien under Favoritter. Deadline sender dagligt og fylder derfor i køen med det samme.

## Viaplay/TV3 som link-out (2026-09-14)
**Robinson Ekspeditionen kører på TV3/Viaplay, ikke på DR** — derfor kunne DR TV-søgningen aldrig
finde den. `api/viaplay.php` er den fulde pendant til `drtv.php`, og serien ligger nu i køen som
link-out ved siden af Debatten og Deadline.

- **API'et kræver intet login:** `https://content.viaplay.dk/pc-dk/search?query=…` og
  `…/pc-dk/serier/<slug>`. Begge svarer 200 anonymt. Produkterne bærer et `notice` med
  "User must login to view content" — **det gælder afspilning**. Titler, datoer, resuméer,
  varigheder og billeder er offentlige, og det er alt en link-out skal bruge.
- **Kun den aktuelle sæson er fyldt ud.** Serie-siden har en `season-list`-blok pr. sæson, men
  kun den nyeste har `_embedded.viaplay:products`; de øvrige kræver
  `?seasonNumber=N&partial=1&blockId=…`. Samme "hvad er nyt"-model som DR TV.
- **Kommende afsnit ligger i `viaplay:upcomingProducts`**, ikke i `viaplay:products`, og har
  `content.duration` = null. De springes over på datoen, men bemærk at de ligger i et andet felt.
- **Datoen er `system.availability.start`** (UTC ISO) — der er intet `broadcastDate`. Robinsons
  afsnit 4 blev tilgængeligt `2026-09-13T22:00Z` = **mandag kl. 00:00 dansk tid**, hvilket passer
  med at serien sendes om mandagen.
- **`content.synopsis` er en STRENG**, ikke et objekt — `synopsis.brief` findes i skemaet, men er
  null. `viaplay_synopsis()` tager begge former.
- **Søgningen er løs i koblingen:** "robinson" gav Dexter, Loud House og I Spy. Da TV-træffere
  lægges **øverst** i Udforsk, kræver `viaplay_search()` at hvert søgeord faktisk står i seriens
  titel. Uden det filter larmer TV mere end det hjælper.
- **Id'er:** `feed_id = -crc32('viaplay:' + '/serier/<slug>')` (negativt som Podimos og DR TV's;
  præfikset gør at samme slug hos DR TV giver et andet id) og
  `episode_id = rss_stable_id('viaplay:' + system.guid)`.
- **Web-URL'en er `viaplay.dk`, ikke `content.viaplay.dk`.** `publicPath` er stien uden
  `/serier/`-præfikset. `viaplay_path_from_url()` normaliserer serie-, sæson- og afsnit-URL'er til
  **serie-stien**, så søgning og "tilføj via URL" giver samme feed.
- **`added_via = 'viaplay'`** er nu tilladt i `favorites.add` (allowlisten afviste den før og
  faldt tilbage til `'search'`, hvorefter TV-mærkatet forsvandt i Favoritter).

**Frontenden kender ikke længere TV på `/drtv/` alene.** `isTvEpisode()` matcher nu også
`viaplay.dk|com`, `sourceOf()` returnerer "Viaplay" (via `SOURCE_NAMES`) i stedet for det
hardkodede "DR TV", og teksterne "Se det hos DR TV" / "· ses hos DR TV" siger nu udbyderens navn.
`favoriteAsPodcast()` mærker både `added_via` 'drtv' og 'viaplay' samt feed-URL'en som fallback.
**SW-cachen er bumpet `nordpod-v12` → `v13`** (shell-ændring).

**Test:** `php test/test_viaplay.php` (kræver engangsbasen, se afsnittet om drpodcast.nu).
Den låser URL-normaliseringen, at feed-id'et ikke kolliderer med DR TV's, at søgestøjen
filtreres fra, at afsnittene er link-out uden `audio_url`, at kommende afsnit ikke slipper med,
at "Lignende serier"-blokkens produkter ikke slipper med, og at kørsel nummer to ikke laver nye
id'er.

## Torrents fra HTPC + feeds hvert 10. min. (2026-10-02)
Alt hvad qBittorrent på HTPC har gjort færdigt, vises i køen som kategorien **🧲 Torrent**
(ikke ⬇ — det er offline-hentning). Der skelnes ikke mellem RSS-filtrene og hånd-hentede; det
var et bevidst valg, fordi qBittorrent ikke gemmer hvilken regel en torrent kom fra.

- **Bag PIN-kode (5090), fordi resten af API'et er åbent** — device-id'et `allan-main` står i
  det offentlige JavaScript, så alt i køen kan læses af alle der kender adressen. Torrents
  ligger derfor i **deres egen tabel `podcast_torrents`** og kommer **kun** med fra
  `torrents.list` med headeren `X-Torrent-Token`. De kan ikke slippe med i `episodes.newest`
  eller `episodes.feed` (verificeret: 0 torrent-navne i den åbne kø). Appen fletter dem ind i
  køen selv (`fullQueue` i App.tsx), med syntetisk `feedId` -1 (`TORRENT_FEED_ID` begge steder).
- **Tokenet** = HMAC over `config.php`'s `torrent.secret`; enheden får det fra `torrent.unlock`
  og gemmer det i `localStorage['podcast_torrent_token']`. Koden tastes **én gang pr. enhed**
  (browser og Android-app'en hver for sig) ved at trykke på **🧲 Torrent 🔒**. Afviser serveren
  tokenet (401), glemmer appen det og viser 🔒 igen. **Ny PIN:** ny `pin_hash`
  (`password_hash`). **Log alle enheder ud:** ny `secret`. Begge i `api/config.php` på HTPC,
  derefter `./deploy.sh api`.
- **5 forkerte koder = 1 minuts pause for ALLE** (tabellen `podcast_pin_lock`, én fælles
  række) + 1 sek. ventetid pr. forkert forsøg. En firecifret kode kan ellers prøves igennem.
- **Aflevering:** `scraper/tick.py` (cron `*/10`, via `run_tick.sh`, log i `scraper/tick.log`)
  læser `http://localhost:8080/api/v2/torrents/info?filter=completed` — qBittorrent har
  `WebUI\LocalHostAuth=false`, så det kræver ingen login — og sender alt færdigt fra de sidste
  7 dage til `torrent.ingest`. Idempotent (nøglen er infohash'en); nyt står i svarets `added`
  og i loggen. `ingest_key` læses direkte ud af `api/config.php` med en regex, så nøglen kun
  står ét sted. Kræver at qBittorrent kører (GNOME-autostart, se HTPC-afsnittet i det store kort).
- **Visning:** navnet vises med mellemrum i stedet for punktummer (`torrentTitle()` i api.ts;
  `DDP5.1`/`v1.16` bevares), størrelse + "på HTPC", ingen ▶/↗ og intet link. ✓ hedder "Set"
  og gemmes i `podcast_episode_state` som et afsnit (`episode_id = rss_stable_id('torrent:'+hash)`).
- **Torrent har stjerner (1-3) men kan ikke fjernes.** (Fra 17/11 nederst og også uden koden.) Et fast kort øverst i Favoritter (kun med
  koden) med stjerner og uden Slet/Følg; et tryk på kortet viser torrents i køen. Ét fælles
  antal for alle torrents, gemt pr. enhed i **`podcast_torrent_prefs`** (priority 0-2) bag samme
  token (`torrent.setPriority`, `torrents.list` svarer med `priority`). **Ikke** en række i
  `podcast_favorites`: så ville den stå i det åbne `favorites.list`, blive forsøgt opdateret som
  et feed og kunne slettes. ★★/★★★ markerer uhørte torrents i køen som for podcasts.
- **Filtre:** kategorierne **🎙 Podcast · 📺 TV · 🧲 Torrent** kan tændes sammen (Podcast + TV =
  alt undtagen torrents) og kombineres med stjernerne; torrents tæller med Torrent-kortets
  stjerner (`starsOf()` i App.tsx).
- **Fundet af cron-'en: én for lang beskrivelse væltede hele `episodes.refresh`.** All-In's
  show notes er op til 92 KB; `podcast_episodes.description` er TEXT (64 KB), så rækken gav
  "Data too long for column" og kaldet 500. Feedet var allerede stemplet som hentet, så det
  fejlede stille hver gang, og **hele septembers All-In manglede** (38 afsnit kom ind ved
  rettelsen). Nu skæres alle beskrivelser med `fit_text()` (bootstrap.php, 65.000 bytes uden
  at kløve UTF-8) alle seks steder der skrives afsnit. Frontenden slugte fejlen, fordi
  feed-tjekket er best-effort — **cron'ens log (`scraper/tick.log`) er nu stedet at se den slags.**
- **`episodes.refresh` tager `maxAge`** (sek., klemt til 300-86400). Frontenden sender den ikke
  og får 30 min. som før; cron'en sender 300 og kalder igen, til der er færre end 8 feeds tilbage.
- **Afprøvet** med headless Chrome via test-proxyen (se stjerneafsnittet): uden kode ingen
  torrents og 🔒, forkert kode afvist, rigtig kode viser 28 torrents, ✓ Set frem og tilbage,
  Podcast + TV skjuler dem, tokenet huskes efter genindlæsning, og et ugyldigt token glemmes.

## DR TV som video i Torrents + oprydning på 5 TB-disken (2026-10-28)
De DR TV-programmer, der følges i appen (`added_via='drtv'`, i dag Debatten, Deadline,
Kommissionen, Verdenssituationen med Clement og Signe Moldes Roadshow), hentes som video til `/5TB_DISK/Torrents`. Hvert afsnit får sin egen mappe, ligesom en torrent,
og ligger derfor sammen med torrents i Kodi (`smb://htpc/5TB_DISK/Torrents/`, sorteret efter
dato) og i appens 🧲 Torrent. Robinson (Viaplay) er kopibeskyttet og kommer ikke med.

- **`scraper/drtv_hent.py`** (cron `20,50 * * * *` via `run_drtv.sh`, log `scraper/drtv.log`,
  `flock`): læser afsnitslisten fra appens egen cache (`episodes.feed`, som `tick.py` holder
  frisk) og henter i bedste kvalitet (DR's egne programmer er uden DRM: H.264
  op til 1080p50, ca. 1,6 GB for en halv time). Ingen undertekster (Allans valg). Kun afsnit fra de sidste 7 dage.
  **Stream-adressen slår scriptet selv op** (`dr_stream`) på DR's nye platform med HTPC's DR-login;
  se afsnittet om den nye platform (2026-12-14) øverst. yt-dlp får kun HLS-adressen. **yt-dlp's
  eget DR-modul virker ikke** (først UUID-id'et fra ca. 2026-10-30, så den nye platform).
  **API'et giver flere udgaver** (`accessService`); kun `StandardVideo` hentes, ikke oplæste
  undertekster, tegnsprog eller synstolkning. `-f` udelukker desuden et lydspor med "SpokenSubtitles"
  i navnet. "English" og "English_2" er DR's fejlmærkning af den danske lyd i 192/128 kbps; yt-dlp
  vælger 192.
  **Indhentning efter et nedbrud:** slet de fejlede poster i `drtv_hentet.json` og kør én gang med
  flere dage under samme lås:
  `flock -n /tmp/drtv_hent.lock .venv/bin/python -c "import drtv_hent as d; d.DAGE = 14; d.main()" >> drtv.log 2>&1`.
  **`pkill -f yt-dlp` over SSH dræber også SSH-sessionens egen shell**, fordi ordet står i
  kommandolinjen. Brug `pgrep -af` og `kill <pid>`.
  Afsnittene hentes i `/5TB_DISK/.drtv-tmp` og flyttes først ind, når de er færdige.
  Mappenavnet bliver `Deadline.2026-10-28.Drenge.der.hader.piger`.
- **`scraper/drtv_hentet.json`** (gitignoreret) husker, hvad der er hentet, så et afsnit, som oprydningen
  har slettet, ikke hentes igen. Et afsnit, der fejler, opgives efter 6 forsøg (`forsoeg`);
  slet posten for at prøve igen.
- **yt-dlp ligger i `scraper/.venv`** og opdateres én gang i døgnet af `run_drtv.sh`
  (`.yt-dlp-opdateret` er stemplet). Den bruges nu kun til HLS-hentningen; ændrer DR sit API, er det
  `dr_stream`, der skal rettes (se yt-dlp's `extractor/drtv.py` for, hvordan de gør).
- **I appen:** `tick.py` (`send_drtv`) sender afsnittene til `torrent.ingest` med
  `hash = sha1('drtv:' + DR's afsnits-id)`. Serveren er uændret.
- **`scraper/oprydning.py`** (cron `5,35 * * * *` via `run_oprydning.sh`, log `scraper/oprydning.log`):
  1. Torrents, der har **seedet i 7 døgn** (`seeding_time`), fjernes fra qBittorrent.
     **Filerne bliver liggende.** qBittorrent havde ingen seedgrænse.
  2. Er der **under 500 GB fri** (GB, ikke GiB: `df -h` viser ca. 466G), slettes de **ældste
     mapper i Torrents**, hele mappen ad gangen, til der er 500 GB fri igen. Det gælder både
     torrents og DR. Alderen er qBittorrents `completion_on`, hvis den stadig kender torrenten
     (så slettes den dér med filerne). Ellers er det den nyeste mtime i mappen.
     **`/5TB_DISK/Series` røres aldrig**, og det gør noget hentet den sidste uge heller ikke.
     Ufærdige torrents røres heller ikke. Svarer qBittorrent ikke, sker der intet.
  `./run_oprydning.sh --dry-run [--min-fri 800]` viser, hvad der ville ske.
- Appen viser kun de 50 nyeste torrents, så det slettede (det ældste) står ikke i appen;
  der er derfor ingen `torrent.remove`.

## Stjerner 1-3 og 📺 TV-filter i køen (2026-10-02)
Afløser stjernerundturen fra afsnittet om superfavoritter nedenfor.

- **Tre stjerneknapper på hvert kort** (`PodcastCard`, i både Udforsk og Favoritter): tryk på
  stjerne nr. 1, 2 eller 3 sætter præcis det antal. **En stjerne fjerner aldrig podcasten.** Før
  var stjernen én knap, der kørte ☆ → ★ → ★★ → fjernet, så ét tryk for meget slettede den.
  Under stjernerne står **"+ Følg"** (ikke fulgt, følger med én stjerne) eller **"Slet"**.
- **Slet kræver to tryk:** første tryk gør knappen rød ("Slet?"), andet sletter; efter 4 sek.
  falder den tilbage. Bevidst **ikke** `window.confirm`, som ikke er til at regne med i
  Android-app'ens WebView. Sletter man fra Udforsk, bliver kortet stående som ☆☆☆ + "+ Følg".
- **Data:** samme kolonne `priority`, nu **0-2 = ★ til ★★★** (`favorites.setPriority` klemmer
  til 0-2). De gamle superfavoritter (priority 1) er altså ★★ uden migrering.
  `starsById`/`starLevel` i App.tsx er den eneste oversættelse mellem de to.
- **Optimistisk:** stjernerne skifter med det samme, og en ny favorit tændes, før
  `favorites.add` (1-3 sek., henter feedet) har svaret. `loadFavorites()` i `finally` retter
  op, hvis kaldet fejler. `pendingAdds` sørger for, at et hurtigt tryk videre (★ → ★★★ mens
  tilføjelsen kører) venter på at rækken findes, ellers rammer UPDATE'en ingenting.
- **Markering i køen:** uhørte afsnit fra ★★ og ★★★ har `.episode.super` + et mærkat med
  stjernerne; ★★★ har desuden `.s3` (lidt kraftigere gul). ★ er en almindelig favorit.
- **Filter i Kø-fanen** på egen række under overskriften: **★ ★★ ★★★ 📺 TV** + "Vis alle".
  Stjernerne kan tændes sammen (★★ + ★★★ = alt med mindst to), TV skærer derudover ned til
  TV-programmer (`tvIds` fra favoritterne eller `isTvEpisode`). **Huskes pr. enhed siden
  2026-11-16** (se afsnittet om den dato øverst) — før gemtes det **ikke** mellem besøg,
  af samme grund som før. Erstatter ★★-knappen ved Opdatér.
- **Afprøvet** med headless Chrome mod det nye byg via en lille proxy, der serverede `web/dist`
  og sendte API-kaldene til aogj.com med `allan-main` byttet ud med et test-device (seedet med
  fire af de rigtige favoritter, ryddet op bagefter). Alle tjek gik igennem: 3 → 1 → 3
  stjerner uden at forsvinde, Slet i to tryk og tilbagefaldet, filtrene (★★★ gav 62 af 200,
  📺 TV 17 Debatten-afsnit), følg direkte med ★★ fra Udforsk og ingen konsolfejl.
  **Varnish giver 429** ved mange API-kald i træk fra et script; læg pauser ind.

## Superfavoritter ★★ + "ryd herunder" fjernet (2026-08-23)
*Stjernerundturen og ★★-filteret herunder er afløst af afsnittet ovenfor (2026-10-02).*
Nogle podcasts må ikke drukne når et nyt afsnit lander (i dag **Store Penge** og TV-programmet
**Debatten**). De markeres nu som **superfavoritter**.

- **Stjernen er en rundtur i tre trin på samme knap:** ☆ (ikke fulgt) → ★ (favorit) → **★★**
  (superfavorit) → ☆ (fjernet). `toggleFavorite` i App.tsx; `title`/`aria-label` fortæller hvad
  næste tryk gør. ★→★★ kalder kun `favorites.setPriority` og genindlæser favoritterne — ingen
  grund til at hente kø eller feeds igen.
- **Kronologien røres ikke.** Det var et udtrykkeligt krav: superafsnit **flytter sig ikke** i
  listen og får ingen egen boks øverst (samme lære som "Fortsætter", der blev rullet tilbage
  2026-08-10). Markeringen sidder på **rækken**: `.episode.super` = gylden flade + gylden
  venstrekant, plus et **★★**-mærkat i meta-linjen. Bevidst et **symbol, ikke en tekst**.
- **Kun uhørte afsnit markeres** (`superNew = sup && !heard`) — pointen er "her er noget nyt du
  ikke vil misse"; et hørt afsnit er allerede fanget. CSS'en står **efter** `.episode.continuing`,
  så den gyldne flade vinder når begge gælder.
- **Filter i Kø-fanen:** ★★-knappen ved siden af "Opdatér" viser kun afsnit fra superfavoritter
  (`onlySuper`/`shownQueue`). Knappen vises kun hvis der findes mindst én superfavorit, og
  tilstanden gemmes **ikke** mellem besøg — en kø der åbner halvtom uden synlig grund ligner en
  fejl. Tælleren i toppen og badget på fanen gælder fortsat **hele** køen.
- **Data:** ny kolonne **`priority TINYINT NOT NULL DEFAULT 0`** på `podcast_favorites` (1 =
  superfavorit), tilføjet via `?action=migrate`'s `$alters` (kørt live: `columnsAdded:["priority"]`).
  Nyt endpoint **`favorites.setPriority`** (POST: deviceId/feedId/priority). Kolonnen røres
  **ikke** af `favorites.add`'s `ON DUPLICATE KEY UPDATE`, så en gen-tilføjelse eller et gensyn i
  Udforsk ikke nulstiller markeringen. Frontenden læser `priority` fra `favorites.list` og laver
  selv `superIds` — **afsnits-forespørgslerne er uændrede**, så køens payload vokser ikke.
- **"✓ ryd herunder" er FJERNET** (knap + `clearBelow`). Køen er bevidst en lang liste man plukker
  fra — ikke en indbakke der skal tømmes — så bulk-markeringen løste et problem der ikke fandtes.
  Genindfør den ikke uden at spørge. Backendens `state.setMany` er beholdt, men ubrugt.
- **Verificeret i rigtig Chrome mod den live side** (device `allan-main`, ingen klik på stjerner
  eller hørt-knapper): 200 rækker i køen, ét uhørt Store Penge-afsnit med `.episode.super` + ★★,
  filteret skar ned til 14 afsnit og tilbage til 200 igen, 0 `.clear-below`, og begge
  superfavoritter viser ★★ i Favoritter. Debatten har p.t. ingen afsnit i køens 200-vindue
  (sæsonpause — se DR TV-afsnittet).

## Recommendations (ønsket, ikke bygget)
Bruger vil have forslag baseret på favoritter. Kan gøres via Podcast Index-kategorier på favoritter
→ top-podcasts i samme kategori minus ejede. Afventer at kende brugerens faktiske favoritter (kan
ikke ses uden hans `device_id`; MySQL-creds er kun i server-`config.php`).

## Repo
`git@github.com:tarcom/podcast.git` (branch `main`). Byg videre på det eksisterende — det blev
rebygget fra en tidligere React/Podcast-Index-prototype 2026-07.
