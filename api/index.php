<?php

declare(strict_types=1);

require __DIR__ . '/bootstrap.php';
require __DIR__ . '/db.php';
require __DIR__ . '/podcastindex.php';
require __DIR__ . '/podcast_store.php';
require __DIR__ . '/charts.php';
require __DIR__ . '/rssfeed.php';
require __DIR__ . '/drtv.php';
require __DIR__ . '/viaplay.php';
require __DIR__ . '/drpodcast.php';
require __DIR__ . '/torrents.php';
require __DIR__ . '/video.php';
require __DIR__ . '/logg.php';

$action = $_GET['action'] ?? 'health';
$method = strtoupper($_SERVER['REQUEST_METHOD']);
$body = read_json_body();

$deviceFromGet = static function (): string {
    $d = trim((string) ($_GET['deviceId'] ?? ''));
    if ($d === '') {
        json_response(['status' => false, 'error' => 'deviceId is required'], 422);
    }
    return $d;
};

try {
    switch ($action) {
        case 'health':
            json_response(['status' => true, 'message' => 'ok']);

        // --- Idempotent schema creation (safe to call anytime) ---
        case 'migrate':
            $pdo = db($config);
            $pdo->exec(
                'CREATE TABLE IF NOT EXISTS podcast_favorites (
                    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                    device_id VARCHAR(80) NOT NULL, feed_id BIGINT NOT NULL,
                    title VARCHAR(255) NOT NULL, image TEXT NULL, author VARCHAR(255) NULL,
                    language VARCHAR(80) NULL, feed_url TEXT NULL,
                    added_via VARCHAR(16) NOT NULL DEFAULT "search", priority TINYINT NOT NULL DEFAULT 0,
                    last_fetched DATETIME NULL,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE KEY uniq_fav_device_feed (device_id, feed_id),
                    KEY idx_fav_device_created (device_id, created_at)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci'
            );
            $pdo->exec(
                'CREATE TABLE IF NOT EXISTS podcast_episodes (
                    feed_id BIGINT NOT NULL, episode_id BIGINT NOT NULL,
                    title VARCHAR(512) NOT NULL, description TEXT NULL,
                    published_at INT UNSIGNED NOT NULL DEFAULT 0, audio_url TEXT NULL, link_url TEXT NULL,
                    image TEXT NULL, duration_sec INT UNSIGNED NOT NULL DEFAULT 0,
                    fetched_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                    PRIMARY KEY (feed_id, episode_id), KEY idx_ep_published (published_at)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci'
            );
            $pdo->exec(
                'CREATE TABLE IF NOT EXISTS podcast_episode_state (
                    device_id VARCHAR(80) NOT NULL, episode_id BIGINT NOT NULL, feed_id BIGINT NOT NULL,
                    played_at DATETIME NULL, position_sec INT UNSIGNED NOT NULL DEFAULT 0,
                    duration_sec INT UNSIGNED NOT NULL DEFAULT 0,
                    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                    PRIMARY KEY (device_id, episode_id), KEY idx_state_device_played (device_id, played_at)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci'
            );
            // Efter-migrationer: CREATE TABLE IF NOT EXISTS tilføjer IKKE kolonner til en
            // tabel der allerede findes, så nyere kolonner skal ALTER'es ind separat.
            // Hver kørsel er idempotent (fejler kolonnen findes → ignorér).
            $added = [];
            $alters = [
                'updated_at' => 'ALTER TABLE podcast_episode_state
                    ADD COLUMN updated_at TIMESTAMP NOT NULL
                    DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP',
                'priority' => 'ALTER TABLE podcast_favorites
                    ADD COLUMN priority TINYINT NOT NULL DEFAULT 0',
            ];
            foreach ($alters as $col => $sql) {
                try {
                    $pdo->exec($sql);
                    $added[] = $col;
                } catch (Throwable $e) {
                    // kolonnen findes allerede — fint
                }
            }
            torrent_tables($pdo);
            video_tables($pdo);
            logg_tables($pdo);
            json_response(['status' => true, 'message' => 'migrated', 'columnsAdded' => $added]);

        // Flet alle enheders data ind i ét fast single-user-id (indtil login).
        // Idempotent. Kald ?action=mergeDevices&confirm=yes én gang.
        case 'mergeDevices':
            if (($_GET['confirm'] ?? '') !== 'yes') {
                json_response(['status' => false, 'error' => 'add &confirm=yes'], 400);
            }
            $target = 'allan-main';
            $pdo = db($config);
            // UPDATE IGNORE flytter rækker; kollisioner (samme feed/episode findes
            // allerede under target) springes over og fjernes derefter.
            $pdo->exec("UPDATE IGNORE podcast_favorites SET device_id = '$target' WHERE device_id <> '$target'");
            $pdo->exec("DELETE FROM podcast_favorites WHERE device_id <> '$target'");
            $pdo->exec("UPDATE IGNORE podcast_episode_state SET device_id = '$target' WHERE device_id <> '$target'");
            $pdo->exec("DELETE FROM podcast_episode_state WHERE device_id <> '$target'");
            $favs = (int) $pdo->query("SELECT COUNT(*) FROM podcast_favorites WHERE device_id = '$target'")->fetchColumn();
            $states = (int) $pdo->query("SELECT COUNT(*) FROM podcast_episode_state WHERE device_id = '$target'")->fetchColumn();
            json_response(['status' => true, 'target' => $target, 'favorites' => $favs, 'states' => $states]);

        // --- Podcast Index proxy (discovery) ---
        // DR Lyd: afsnit som DR kun udgiver i sin egen app (fx "Ubegribeligt" 2026-sæsonen).
        // Leveres af HTPC-scraperen (scraper/scrape_dr.py). Gemmes som link-out (audio_url NULL)
        // på det EKSISTERENDE DR-feed, så de står sammen med de rigtige RSS-afsnit.
        case 'dr.ingest':
            if ($method !== 'POST') {
                json_response(['status' => false, 'error' => 'Method not allowed'], 405);
            }
            $feedId = (int) ($body['feedId'] ?? 0);
            if ($feedId === 0) {
                json_response(['status' => false, 'error' => 'feedId is required'], 422);
            }
            $pdo = db($config);

            // Findes afsnittet allerede AFSPILLELIGT fra RSS, skal vi ikke lave en link-out-dublet.
            // Vi matcher på UDGIVELSESDAG, ikke titel: DR Lyd og RSS skriver titlerne forskelligt
            // (fx "Sara & Monopolet 27. juni" vs. dagens tema), så titel-match ramte aldrig.
            $playableDays = [];
            $q = $pdo->prepare(
                'SELECT published_at FROM podcast_episodes WHERE feed_id = :f AND audio_url IS NOT NULL'
            );
            $q->execute(['f' => $feedId]);
            foreach ($q->fetchAll() as $r) {
                $playableDays[gmdate('Y-m-d', (int) $r['published_at'])] = true;
            }

            // Selvoprydning: fjern tidligere link-out-afsnit der nu findes afspilleligt.
            $pruned = 0;
            $old = $pdo->prepare(
                'SELECT episode_id, published_at FROM podcast_episodes
                 WHERE feed_id = :f AND audio_url IS NULL'
            );
            $old->execute(['f' => $feedId]);
            $delStmt = $pdo->prepare('DELETE FROM podcast_episodes WHERE feed_id = :f AND episode_id = :e');
            foreach ($old->fetchAll() as $r) {
                if (isset($playableDays[gmdate('Y-m-d', (int) $r['published_at'])])) {
                    $delStmt->execute(['f' => $feedId, 'e' => (int) $r['episode_id']]);
                    $pruned++;
                }
            }

            $ins = $pdo->prepare(
                'INSERT INTO podcast_episodes
                    (feed_id, episode_id, title, description, published_at, audio_url, link_url, image, duration_sec)
                 VALUES (:feed, :ep, :title, :descr, :pub, NULL, :link, :image, :dur)
                 ON DUPLICATE KEY UPDATE title = VALUES(title), description = VALUES(description),
                    published_at = VALUES(published_at), link_url = VALUES(link_url),
                    image = VALUES(image), duration_sec = VALUES(duration_sec)'
            );

            $added = 0;
            $skipped = 0;
            foreach (($body['episodes'] ?? []) as $e) {
                if (!is_array($e) || empty($e['productionNumber'])) {
                    continue;
                }
                $title = mb_substr((string) ($e['title'] ?? 'Episode'), 0, 512);
                $pub = (int) ($e['publishedAt'] ?? 0);
                if (isset($playableDays[gmdate('Y-m-d', $pub)])) {
                    $skipped++;
                    continue;
                }
                $ins->execute([
                    'feed'  => $feedId,
                    'ep'    => rss_stable_id((string) $e['productionNumber']),
                    'title' => $title,
                    'descr' => fit_text((string) ($e['description'] ?? '')),
                    'pub'   => $pub,
                    'link'  => trim((string) ($e['url'] ?? '')) ?: null,
                    'image' => trim((string) ($e['image'] ?? '')) ?: null,
                    'dur'   => max(0, (int) ($e['durationSec'] ?? 0)),
                ]);
                $added++;
            }
            json_response(['status' => true, 'added' => $added, 'skippedAsDuplicate' => $skipped, 'prunedRedundant' => $pruned]);

        // Tving en genindlæsning af ét feeds afsnit direkte fra dets RSS (uden om Podcast Index).
        // ?action=feed.refreshRss&deviceId=..&id=<feedId>
        case 'feed.refreshRss':
            $deviceId = $deviceFromGet();
            $feedId = (int) ($_GET['id'] ?? 0);
            $pdo = db($config);
            $q = $pdo->prepare('SELECT feed_url, title FROM podcast_favorites WHERE device_id = :dev AND feed_id = :feed');
            $q->execute(['dev' => $deviceId, 'feed' => $feedId]);
            $fav = $q->fetch() ?: [];
            $feedUrl = trim((string) ($fav['feed_url'] ?? ''));
            if ($feedUrl === '') {
                json_response(['status' => false, 'error' => 'unknown feed for device'], 404);
            }
            // Samme rækkefølge som ved den automatiske opdatering: DR-feeds læses fra
            // drpodcast.nu, og først hvis spejlet svigter, fra DR's eget feed.
            $res = null;
            $brugtUrl = $feedUrl;
            if (drpodcast_is_dr_feed($feedUrl)) {
                $slug = drpodcast_slug_for($pdo, $feedUrl, (string) ($fav['title'] ?? ''));
                if ($slug !== null) {
                    $res = rss_refresh_feed($pdo, $feedId, drpodcast_feed_url($slug));
                    if ($res !== null) {
                        $brugtUrl = drpodcast_feed_url($slug);
                    }
                }
            }
            if ($res === null) {
                $brugtUrl = $feedUrl;
                $res = rss_refresh_feed($pdo, $feedId, $feedUrl);
            }
            json_response(['status' => $res !== null, 'feedUrl' => $brugtUrl] + ($res ?? []));

        // Popularitet: Apples danske hitlister (top 50 podcasts + 25 trending afsnit).
        // ?force=1 springer 6-timers cachen over.
        case 'charts':
            $pdo = db($config);
            $data = chart_get($pdo, !empty($_GET['force']));
            json_response(['status' => true] + $data);

        case 'discover':
            $max = isset($_GET['max']) ? max(1, min(100, (int) $_GET['max'])) : 60;
            $lang = isset($_GET['lang']) ? trim((string) $_GET['lang']) : 'da';
            $response = podcastindex_request($config, '/podcasts/trending', ['max' => $max, 'lang' => $lang]);
            json_response($response, isset($response['status']) && !$response['status'] ? 502 : 200);

        case 'search':
            $query = trim((string) ($_GET['q'] ?? ''));
            if ($query === '') {
                json_response(['status' => false, 'error' => 'q is required'], 422);
            }
            $max = isset($_GET['max']) ? max(1, min(100, (int) $_GET['max'])) : 60;
            $response = podcastindex_request($config, '/search/byterm', [
                'q' => $query, 'max' => $max, 'clean' => true, 'fulltext' => false,
            ]);
            // DR TV med i søgningen (2026-08-22): TV-programmer kan ikke afspilles i appen, men
            // skal kunne findes og følges som alt andet — de lægges ØVERST, fordi de er få og
            // præcise (DR's katalog), hvor Podcast Index typisk svarer med snesevis af hits.
            // Svarer DR ikke, mærker brugeren det ikke.
            // Viaplay er med siden 2026-09-14, fordi Robinson Ekspeditionen kører på TV3 og
            // derfor aldrig kunne findes gennem DR. Viaplays søgning er løs i koblingen, så
            // viaplay_search() kræver at søgeordene faktisk står i seriens titel.
            $tv = array_merge(drtv_search($query, 6), viaplay_search($query, 4));
            if ($tv) {
                $feeds = is_array($response['feeds'] ?? null) ? $response['feeds'] : [];
                $response['feeds'] = array_merge($tv, $feeds);
                $response['count'] = count($response['feeds']);
            }
            json_response($response, isset($response['status']) && !$response['status'] ? 502 : 200);

        case 'podcast':
            $feedId = isset($_GET['id']) ? (int) $_GET['id'] : 0;
            if ($feedId <= 0) {
                json_response(['status' => false, 'error' => 'id is required'], 422);
            }
            $response = podcastindex_request($config, '/podcasts/byfeedid', ['id' => $feedId]);
            json_response($response, isset($response['status']) && !$response['status'] ? 502 : 200);

        // Resolve an arbitrary RSS URL to a Podcast Index feed (the "add by URL" escape hatch).
        case 'resolveUrl':
            $url = trim((string) ($_GET['url'] ?? ''));
            if ($url === '') {
                json_response(['status' => false, 'error' => 'url is required'], 422);
            }
            // DR TV-serie indsat som URL → slå den op hos DR i stedet for hos Podcast Index,
            // som ikke kender TV.
            if (drtv_path_from_url($url) !== null) {
                $feed = drtv_series_by_path((string) drtv_path_from_url($url));
                json_response(
                    $feed ? ['status' => true, 'feed' => $feed] : ['status' => false, 'error' => 'DR TV-serien blev ikke fundet'],
                    $feed ? 200 : 404
                );
            }
            // Samme for en Viaplay-serie. Stien normaliseres til selve serien, så et link til et
            // enkelt afsnit eller en sæson giver samme feed som et link til serien.
            if (viaplay_path_from_url($url) !== null) {
                $feed = viaplay_series_by_path((string) viaplay_path_from_url($url));
                json_response(
                    $feed ? ['status' => true, 'feed' => $feed] : ['status' => false, 'error' => 'Viaplay-serien blev ikke fundet'],
                    $feed ? 200 : 404
                );
            }
            $response = podcastindex_request($config, '/podcasts/byfeedurl', ['url' => $url]);
            json_response($response, isset($response['status']) && !$response['status'] ? 502 : 200);

        // --- Favorites (the only follow concept) ---
        case 'favorites.list':
            $deviceId = $deviceFromGet();
            $pdo = db($config);
            $stmt = $pdo->prepare('SELECT feed_id, title, image, author, language, feed_url, added_via, priority, created_at
                                   FROM podcast_favorites WHERE device_id = :dev ORDER BY title ASC');
            $stmt->execute(['dev' => $deviceId]);
            json_response(['status' => true, 'items' => $stmt->fetchAll()]);

        case 'favorites.add':
            if ($method !== 'POST') {
                json_response(['status' => false, 'error' => 'Method not allowed'], 405);
            }
            $deviceId = required_string($body, 'deviceId');
            $feedId = required_int($body, 'feedId');
            $title = required_string($body, 'title');
            $addedVia = in_array($body['addedVia'] ?? '', ['url', 'drtv', 'viaplay'], true) ? (string) $body['addedVia'] : 'search';
            $pdo = db($config);
            $stmt = $pdo->prepare(
                'INSERT INTO podcast_favorites (device_id, feed_id, title, image, author, language, feed_url, added_via)
                 VALUES (:dev, :feed, :title, :image, :author, :language, :feedUrl, :addedVia)
                 ON DUPLICATE KEY UPDATE title = VALUES(title), image = VALUES(image), author = VALUES(author),
                    language = VALUES(language), feed_url = VALUES(feed_url)'
            );
            $stmt->execute([
                'dev' => $deviceId, 'feed' => $feedId, 'title' => $title,
                'image' => trim((string) ($body['image'] ?? '')),
                'author' => trim((string) ($body['author'] ?? '')),
                'language' => trim((string) ($body['language'] ?? '')),
                'feedUrl' => trim((string) ($body['feedUrl'] ?? '')),
                'addedVia' => $addedVia,
            ]);
            podcast_refresh_feed($config, $pdo, $deviceId, $feedId);
            json_response(['status' => true]);

        // Stjerner: priority 0-2 = 1-3 stjerner (de gamle superfavoritter har 1 = to stjerner).
        // 2-3 stjerner markeres ekstra i koen. Kolonnen rores IKKE af favorites.add, sa en
        // genindlaesning af feedet eller et gensyn med podcasten i Udforsk ikke nulstiller den.
        case 'favorites.setPriority':
            if ($method !== 'POST') {
                json_response(['status' => false, 'error' => 'Method not allowed'], 405);
            }
            $deviceId = required_string($body, 'deviceId');
            $feedId = required_int($body, 'feedId');
            $priority = max(0, min(2, (int) ($body['priority'] ?? 0)));
            $pdo = db($config);
            $stmt = $pdo->prepare('UPDATE podcast_favorites SET priority = :prio
                                   WHERE device_id = :dev AND feed_id = :feed');
            $stmt->execute(['prio' => $priority, 'dev' => $deviceId, 'feed' => $feedId]);
            json_response(['status' => true, 'priority' => $priority, 'updated' => $stmt->rowCount()]);

        case 'favorites.remove':
            if ($method !== 'DELETE') {
                json_response(['status' => false, 'error' => 'Method not allowed'], 405);
            }
            $deviceId = required_string($body, 'deviceId');
            $feedId = required_int($body, 'feedId');
            $pdo = db($config);
            $pdo->prepare('DELETE FROM podcast_favorites WHERE device_id = :dev AND feed_id = :feed')
                ->execute(['dev' => $deviceId, 'feed' => $feedId]);
            json_response(['status' => true]);

        // --- Episodes ---
        case 'episodes.feed':
            $deviceId = $deviceFromGet();
            $feedId = isset($_GET['id']) ? (int) $_GET['id'] : 0;
            // NB: negative id'er er gyldige — Podimo-shows og DR TV-serier har syntetiske,
            // negative feed-id'er, og deres afsnit skal også kunne listes.
            if ($feedId === 0) {
                json_response(['status' => false, 'error' => 'id is required'], 422);
            }
            $pdo = db($config);
            json_response(['status' => true, 'items' => podcast_feed_episodes($config, $pdo, $deviceId, $feedId)]);

        // Ren cache-læsning — henter ALDRIG feeds over nettet, så køen kan tegnes med det samme.
        // Opdateringen ligger i `episodes.refresh` nedenfor og køres af frontenden bagefter.
        case 'episodes.newest':
            $deviceId = $deviceFromGet();
            $pdo = db($config);
            json_response(['status' => true, 'items' => podcast_newest_episodes($pdo, $deviceId)]);

        // Til Android-app'ens notifikationer om nye afsnit (2026-11-17): de uhørte afsnit fra de
        // seneste `days` døgn i podcasts med mindst `minPriority` stjerner (0-2 = ★ til ★★★, som
        // favorites.priority). Uden beskrivelser, så app'en kan spørge hvert kvarter uden at
        // bruge data af betydning. Hvad der allerede ER vist, husker app'en selv.
        case 'episodes.notify':
            $deviceId = $deviceFromGet();
            $minPrio = max(0, min(2, (int) ($_GET['minPriority'] ?? 2)));
            $days = max(1, min(14, (int) ($_GET['days'] ?? 3)));
            $pdo = db($config);
            $stmt = $pdo->prepare(
                "SELECT e.feed_id, e.episode_id, e.title, e.published_at, e.image,
                        (e.audio_url IS NOT NULL AND e.audio_url <> '') AS playable,
                        f.title AS podcast_title, f.image AS podcast_image, f.priority
                 FROM podcast_episodes e
                 JOIN podcast_favorites f ON f.feed_id = e.feed_id AND f.device_id = :dev
                 LEFT JOIN podcast_episode_state st ON st.device_id = :dev2 AND st.episode_id = e.episode_id
                 WHERE f.priority >= :prio AND e.published_at >= :since AND e.published_at <= :nu
                   AND st.played_at IS NULL
                 ORDER BY e.published_at DESC
                 LIMIT 30"
            );
            $now = time();
            $stmt->execute(['dev' => $deviceId, 'dev2' => $deviceId, 'prio' => $minPrio,
                            'since' => $now - $days * 86400, 'nu' => $now + 600]);
            json_response(['status' => true, 'items' => $stmt->fetchAll()]);

        // Ét afsnits beskrivelse. Køen sender ikke beskrivelser med for HØRTE afsnit (de er
        // flertallet af rækkerne og ~halvdelen af payloaden), så "læs mere" på et hørt afsnit
        // henter teksten her — ét PK-opslag, kun når pop-up'en faktisk åbnes.
        case 'episode.get':
            $feedId = isset($_GET['feedId']) ? (int) $_GET['feedId'] : 0;
            $episodeId = isset($_GET['id']) ? (int) $_GET['id'] : 0;
            if ($feedId <= 0 || $episodeId <= 0) {
                json_response(['status' => false, 'error' => 'feedId and id are required'], 422);
            }
            $pdo = db($config);
            json_response(['status' => true, 'item' => podcast_episode($pdo, $feedId, $episodeId)]);

        // Ét afsnits lytte-tilstand for enheden. Bruges når afspilleren genskabes eller genoptages
        // efter en pause: har en anden enhed (eller tv'et i stuen) lyttet videre imens, skal man
        // fortsætte DÉR i stedet for at skrive sin egen gamle position oven i. `updated` er
        // unix-sekunder (UNIX_TIMESTAMP er uafhængig af sessionens tidszone).
        case 'state.get':
            $deviceId = $deviceFromGet();
            $episodeId = isset($_GET['id']) ? (int) $_GET['id'] : 0;
            if ($episodeId === 0) {
                json_response(['status' => false, 'error' => 'id is required'], 422);
            }
            $pdo = db($config);
            $stmt = $pdo->prepare(
                'SELECT position_sec, duration_sec, played_at, UNIX_TIMESTAMP(updated_at) AS updated
                 FROM podcast_episode_state WHERE device_id = :dev AND episode_id = :ep LIMIT 1'
            );
            $stmt->execute(['dev' => $deviceId, 'ep' => $episodeId]);
            $row = $stmt->fetch();
            json_response(['status' => true, 'item' => $row ?: null]);

        // Den langsomme halvdel: hent forældede favoritters RSS (0,15-0,38 sek. pr. feed, op til 8).
        // Svarer med hvor meget der reelt kom ind, så frontenden kun genhenter køen når der ER nyt.
        // `maxAge` (sek., 300-86400) bruges af HTPC-cron'en hvert 10. min. til at tage ALLE feeds
        // (300); frontenden sender den ikke og får standarden på 30 min.
        case 'episodes.refresh':
            $deviceId = $deviceFromGet();
            $maxAge = isset($_GET['maxAge'])
                ? max(300, min(86400, (int) $_GET['maxAge']))
                : PODCAST_STALE_SECONDS;
            $pdo = db($config);
            $res = podcast_refresh_stale_favorites($config, $pdo, $deviceId, $maxAge);
            json_response([
                'status'   => true,
                'feeds'    => $res['feeds'],
                'inserted' => $res['inserted'],
                'changed'  => $res['inserted'] > 0,
            ]);

        // --- Played / position state ---
        case 'state.set':
            if ($method !== 'POST') {
                json_response(['status' => false, 'error' => 'Method not allowed'], 405);
            }
            $deviceId = required_string($body, 'deviceId');
            $episodeId = required_int($body, 'episodeId');
            $feedId = required_int($body, 'feedId');
            $position = max(0, (int) ($body['positionSec'] ?? 0));
            $duration = max(0, (int) ($body['durationSec'] ?? 0));
            // played: true => stamp NOW(), false => clear, absent => leave unchanged
            $hasPlayed = array_key_exists('played', $body);
            $playedInsert = $hasPlayed ? ($body['played'] ? 'NOW()' : 'NULL') : 'NULL';
            $playedUpdate = $hasPlayed ? ($body['played'] ? 'NOW()' : 'NULL') : 'played_at';
            $pdo = db($config);
            $stmt = $pdo->prepare(
                "INSERT INTO podcast_episode_state (device_id, episode_id, feed_id, position_sec, duration_sec, played_at)
                 VALUES (:dev, :ep, :feed, :pos, :dur, $playedInsert)
                 ON DUPLICATE KEY UPDATE position_sec = VALUES(position_sec), duration_sec = VALUES(duration_sec),
                    played_at = $playedUpdate"
            );
            $stmt->execute([
                'dev' => $deviceId, 'ep' => $episodeId, 'feed' => $feedId,
                'pos' => $position, 'dur' => $duration,
            ]);
            json_response(['status' => true]);

        // Bulk hørt/uhørt (til "ryd alt herunder" i køen).
        case 'state.setMany':
            if ($method !== 'POST') {
                json_response(['status' => false, 'error' => 'Method not allowed'], 405);
            }
            $deviceId = required_string($body, 'deviceId');
            $episodes = is_array($body['episodes'] ?? null) ? $body['episodes'] : [];
            $played = !empty($body['played']);
            $playedVal = $played ? 'NOW()' : 'NULL';
            $pdo = db($config);
            $stmt = $pdo->prepare(
                "INSERT INTO podcast_episode_state (device_id, episode_id, feed_id, position_sec, duration_sec, played_at)
                 VALUES (:dev, :ep, :feed, 0, 0, $playedVal)
                 ON DUPLICATE KEY UPDATE played_at = $playedVal"
            );
            $count = 0;
            foreach ($episodes as $e) {
                if (!is_array($e) || !isset($e['episodeId'], $e['feedId'])) {
                    continue;
                }
                $stmt->execute(['dev' => $deviceId, 'ep' => (int) $e['episodeId'], 'feed' => (int) $e['feedId']]);
                $count++;
            }
            json_response(['status' => true, 'updated' => $count]);

        // --- Podimo (paywall; scrapes via HTPC-scraper, gemmes som link-out-afsnit) ---
        // Syntetisk feed_id = -crc32(slug) → kolliderer ikke med Podcast Index (positive id'er).
        // episode_id = crc32(uuid). audio_url NULL → frontend viser "↗ åbn hos Podimo".
        case 'podimo.add':
            if ($method !== 'POST') {
                json_response(['status' => false, 'error' => 'Method not allowed'], 405);
            }
            $deviceId = required_string($body, 'deviceId');
            $url = required_string($body, 'url');
            if (!preg_match('~podimo\.com/[a-z]{2}/shows/([^/?#]+)~i', $url, $mm)) {
                json_response(['status' => false, 'error' => 'Ikke en Podimo show-URL'], 422);
            }
            $slug = strtolower($mm[1]);
            $feedId = -1 * (int) crc32($slug);
            $showUrl = 'https://podimo.com/dk/shows/' . $slug;
            $title = ucwords(str_replace('-', ' ', $slug));
            $pdo = db($config);
            $pdo->prepare(
                'INSERT INTO podcast_favorites (device_id, feed_id, title, image, author, language, feed_url, added_via)
                 VALUES (:dev, :feed, :title, "", "", "da", :url, "podimo")
                 ON DUPLICATE KEY UPDATE feed_url = VALUES(feed_url)'
            )->execute(['dev' => $deviceId, 'feed' => $feedId, 'title' => $title, 'url' => $showUrl]);
            json_response(['status' => true, 'feedId' => $feedId, 'title' => $title, 'showUrl' => $showUrl]);

        case 'podimo.ingest':
            if ($method !== 'POST') {
                json_response(['status' => false, 'error' => 'Method not allowed'], 405);
            }
            $url = required_string($body, 'url');
            if (!preg_match('~shows/([^/?#]+)~i', $url, $mm)) {
                json_response(['status' => false, 'error' => 'bad url'], 422);
            }
            $slug = strtolower($mm[1]);
            $feedId = -1 * (int) crc32($slug);
            $pdo = db($config);
            // opdatér show-titel/billede på favorit-rækker (fjerner placeholder-titlen)
            $t = trim((string) ($body['title'] ?? ''));
            $img = trim((string) ($body['image'] ?? ''));
            if ($t !== '' || $img !== '') {
                $pdo->prepare(
                    'UPDATE podcast_favorites SET
                        title = CASE WHEN :hasT = 1 THEN :t ELSE title END,
                        image = CASE WHEN :hasI = 1 THEN :i ELSE image END,
                        last_fetched = NOW()
                     WHERE feed_id = :feed AND added_via = "podimo"'
                )->execute(['hasT' => $t !== '' ? 1 : 0, 't' => $t, 'hasI' => $img !== '' ? 1 : 0, 'i' => $img, 'feed' => $feedId]);
            }
            $ins = $pdo->prepare(
                'INSERT INTO podcast_episodes
                    (feed_id, episode_id, title, description, published_at, audio_url, link_url, image, duration_sec)
                 VALUES (:feed, :ep, :title, :descr, :pub, NULL, :link, :image, :dur)
                 ON DUPLICATE KEY UPDATE title = VALUES(title), description = VALUES(description),
                    published_at = VALUES(published_at), link_url = VALUES(link_url),
                    image = VALUES(image), duration_sec = VALUES(duration_sec)'
            );
            $n = 0;
            foreach (($body['episodes'] ?? []) as $e) {
                if (!is_array($e) || empty($e['uuid'])) {
                    continue;
                }
                $ins->execute([
                    'feed'  => $feedId,
                    'ep'    => (int) crc32((string) $e['uuid']),
                    'title' => mb_substr((string) ($e['name'] ?? 'Episode'), 0, 512),
                    'descr' => fit_text((string) ($e['description'] ?? '')),
                    'pub'   => (int) ($e['datePublished'] ?? 0),
                    'link'  => (string) ($e['url'] ?? $url),
                    'image' => (string) ($e['image'] ?? ''),
                    'dur'   => max(0, (int) ($e['duration'] ?? 0)),
                ]);
                $n++;
            }
            json_response(['status' => true, 'feedId' => $feedId, 'episodes' => $n]);

        // --- Torrents fra HTPC (bag PIN-kode, se torrents.php) ---
        case 'torrent.unlock':
            if ($method !== 'POST') {
                json_response(['status' => false, 'error' => 'Method not allowed'], 405);
            }
            torrent_tables(db($config));
            torrent_unlock($config, $body);

        case 'torrents.list':
            torrent_list($config, $deviceFromGet());

        case 'torrent.setPriority':
            if ($method !== 'POST') {
                json_response(['status' => false, 'error' => 'Method not allowed'], 405);
            }
            torrent_set_priority($config, $body);

        case 'torrent.ingest':
            if ($method !== 'POST') {
                json_response(['status' => false, 'error' => 'Method not allowed'], 405);
            }
            torrent_ingest($config, $body);

        // --- Vodcasts: YouTube-udgaven af et afsnit (se video.php) ---
        case 'video.ingest':
            if ($method !== 'POST') {
                json_response(['status' => false, 'error' => 'Method not allowed'], 405);
            }
            video_ingest($config, $body);

        case 'video.reject':
            if ($method !== 'POST') {
                json_response(['status' => false, 'error' => 'Method not allowed'], 405);
            }
            video_reject($config, $body);

        // Ryd dubletter i afsnits-cachen (samme lyd-URL under to id'er) — se
        // podcast_dedupe_episodes(). Kaldes af HTPC-cron'en med samme nøgle som torrent.ingest.
        case 'episodes.dedupe':
            if ($method !== 'POST') {
                json_response(['status' => false, 'error' => 'Method not allowed'], 405);
            }
            $t = torrent_config($config);
            if (!hash_equals((string) $t['ingest_key'], (string) ($body['key'] ?? ''))) {
                json_response(['status' => false, 'error' => 'Forkert nøgle'], 403);
            }
            $pdo = db($config);
            json_response(['status' => true] + podcast_dedupe_episodes($pdo));

        // Log over afspilningen (api/logg.php): skrivning er åben, læsning kræver X-Log-Key.
        case 'log.add':
            if ($method !== 'POST') {
                json_response(['status' => false, 'error' => 'Method not allowed'], 405);
            }
            logg_add($config, $body);

        case 'log.list':
            logg_list($config);

        default:
            json_response(['status' => false, 'error' => 'Unknown action'], 404);
    }
} catch (Throwable $exception) {
    json_response([
        'status' => false,
        'error' => 'Server error',
        'details' => $exception->getMessage(),
    ], 500);
}
