<?php

declare(strict_types=1);

// Vodcasts (2026-11-30): YouTube-udgaven af et podcastafsnit. HTPC finder den (scraper/vodcast.py:
// podcastens kanal, så den video, der passer på titel, længde og dato) og afleverer parret her.
// `episodes.newest` og `episodes.feed` sender `video_id` med, og appen tilbyder "Se video" i en
// YouTube-afspiller inde i appen. Positionen og "hørt" deles med lyden (podcast_episode_state),
// så man kan skifte mellem at se og høre.
//
//   video.ingest  POST {key, videos:[{feedId, episodeId, videoId, durationSec, title}]}  <- HTPC
//                 -> {added:[episodeId …], afviste:[{episodeId, videoId} …]}
//   video.reject  POST {deviceId, feedId, episodeId}: "Forkert video?" i appen. Videoen skjules og
//                 tages aldrig imod igen for det afsnit; HTPC får det at vide i svaret på ingest.
//
// Nøglen er den samme som torrent.ingest (config.php: torrent.ingest_key).

function video_tables(PDO $pdo): void
{
    $pdo->exec(
        'CREATE TABLE IF NOT EXISTS podcast_videos (
            feed_id BIGINT NOT NULL, episode_id BIGINT NOT NULL,
            video_id VARCHAR(16) NOT NULL,
            duration_sec INT UNSIGNED NOT NULL DEFAULT 0,
            title VARCHAR(512) NULL,
            afvist TINYINT NOT NULL DEFAULT 0,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (feed_id, episode_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci'
    );
}

function video_ingest(array $config, array $body): never
{
    $t = torrent_config($config);
    if (!hash_equals((string) $t['ingest_key'], (string) ($body['key'] ?? ''))) {
        json_response(['status' => false, 'error' => 'Forkert nøgle'], 403);
    }
    $pdo = db($config);
    video_tables($pdo);
    $find = $pdo->prepare('SELECT video_id, afvist FROM podcast_videos WHERE feed_id = :f AND episode_id = :e');
    $put = $pdo->prepare(
        'INSERT INTO podcast_videos (feed_id, episode_id, video_id, duration_sec, title, afvist)
         VALUES (:f, :e, :v, :d, :t, 0)
         ON DUPLICATE KEY UPDATE video_id = VALUES(video_id), duration_sec = VALUES(duration_sec),
            title = VALUES(title), afvist = 0'
    );
    $added = [];
    $afviste = [];
    foreach (($body['videos'] ?? []) as $x) {
        if (!is_array($x)) {
            continue;
        }
        $feed = (int) ($x['feedId'] ?? 0);
        $ep = (int) ($x['episodeId'] ?? 0);
        $vid = (string) ($x['videoId'] ?? '');
        if ($feed === 0 || $ep === 0 || !preg_match('/^[A-Za-z0-9_-]{11}$/', $vid)) {
            continue;
        }
        $find->execute(['f' => $feed, 'e' => $ep]);
        $row = $find->fetch();
        if ($row && (string) $row['video_id'] === $vid) {
            if ((int) $row['afvist'] === 1) {
                $afviste[] = ['episodeId' => $ep, 'videoId' => $vid];
            }
            continue; // kendt i forvejen (eller afvist)
        }
        $put->execute([
            'f' => $feed,
            'e' => $ep,
            'v' => $vid,
            'd' => max(0, (int) ($x['durationSec'] ?? 0)),
            't' => mb_substr(trim((string) ($x['title'] ?? '')), 0, 512) ?: null,
        ]);
        $added[] = $ep;
    }
    json_response(['status' => true, 'added' => $added, 'afviste' => $afviste]);
}

function video_reject(array $config, array $body): never
{
    required_string($body, 'deviceId');
    $feed = required_int($body, 'feedId');
    $ep = required_int($body, 'episodeId');
    $pdo = db($config);
    $stmt = $pdo->prepare('UPDATE podcast_videos SET afvist = 1 WHERE feed_id = :f AND episode_id = :e');
    $stmt->execute(['f' => $feed, 'e' => $ep]);
    json_response(['status' => true, 'updated' => $stmt->rowCount()]);
}
