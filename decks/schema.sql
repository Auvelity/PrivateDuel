-- Apply once, after osu-web's own migrations, on a private development database.
-- NULL stays on the upstream path. Do not repurpose an existing pool.
ALTER TABLE matchmaking_pools
    ADD COLUMN duel_deck VARCHAR(12) NULL,
    ADD COLUMN duel_ghost_user INT UNSIGNED NULL,
    ADD COLUMN duel_min_stars DECIMAL(7,3) NULL,
    ADD COLUMN duel_max_stars DECIMAL(7,3) NULL;

CREATE TABLE duel_deck_entries (
    pool_id INT UNSIGNED NOT NULL,
    beatmap_id INT UNSIGNED NOT NULL,
    PRIMARY KEY (pool_id, beatmap_id),
    CONSTRAINT duel_pool_fk FOREIGN KEY (pool_id) REFERENCES matchmaking_pools(id)
) ENGINE=InnoDB;

-- Private replay snapshots. The upstream score and player IDs never become
-- local user IDs, score submissions, or entries in a local leaderboard.
CREATE TABLE duel_ghost_scores (
    pool_id INT UNSIGNED NOT NULL,
    beatmap_id INT UNSIGNED NOT NULL,
    source_user_id INT UNSIGNED NOT NULL,
    score_id BIGINT UNSIGNED NOT NULL,
    checksum CHAR(32) NOT NULL,
    ruleset_id SMALLINT NOT NULL,
    status_id TINYINT NOT NULL,
    board_position INT UNSIGNED NOT NULL,
    total_score INT UNSIGNED NOT NULL,
    score_json TEXT NOT NULL,
    replay_sha256 CHAR(64) NOT NULL,
    replay_data MEDIUMBLOB NOT NULL,
    checked_at DATETIME NOT NULL,
    PRIMARY KEY (pool_id, beatmap_id),
    UNIQUE KEY (pool_id, score_id),
    CONSTRAINT ghost_pool_fk FOREIGN KEY (pool_id) REFERENCES matchmaking_pools(id)
) ENGINE=InnoDB;

-- The selector, activation check and operator preview all read this same view.
-- No join to matchmaking_pool_beatmaps (old ratings must not create new cards).
CREATE SQL SECURITY INVOKER VIEW duel_eligible_beatmaps AS
SELECT p.id AS pool_id, p.duel_deck, p.variant_id,
       b.beatmap_id, b.beatmapset_id, b.playmode, b.checksum, b.difficultyrating,
       g.total_score AS ghost_total, g.score_json AS ghost_json
FROM matchmaking_pools p
JOIN osu_beatmaps b ON b.playmode = p.ruleset_id
JOIN osu_beatmapsets s ON s.beatmapset_id = b.beatmapset_id
LEFT JOIN duel_ghost_scores g ON p.duel_deck = 'ghost' AND g.pool_id = p.id AND g.beatmap_id = b.beatmap_id
WHERE p.type = 'ranked_play' AND p.lobby_size = 2
  AND ((p.duel_deck = 'ranked' AND b.approved = 1)
    OR (p.duel_deck = 'ghost' AND b.approved IN (1, 4) AND g.status_id = b.approved
        AND g.source_user_id = p.duel_ghost_user AND g.source_user_id > 0
        AND g.ruleset_id = b.playmode AND g.checksum = b.checksum
        AND g.board_position > 0 AND g.score_id > 0 AND g.total_score BETWEEN 1 AND 1000000
        AND g.checked_at BETWEEN UTC_TIMESTAMP() - INTERVAL 1 DAY AND UTC_TIMESTAMP()
        AND JSON_VALID(g.score_json) AND OCTET_LENGTH(g.replay_data) > 48
        AND SHA2(g.replay_data, 256) = g.replay_sha256)
    OR (p.duel_deck = 'list' AND EXISTS (
          SELECT 1 FROM duel_deck_entries e
          WHERE e.pool_id = p.id AND e.beatmap_id = b.beatmap_id)))
  AND b.deleted_at IS NULL AND s.deleted_at IS NULL
  AND s.download_disabled = 0 AND s.download_disabled_url IS NULL
  AND b.beatmap_id > 0 AND b.checksum REGEXP '^[0-9a-fA-F]{32}$'
  AND (b.playmode <> 3 OR b.diff_size = p.variant_id)
  AND (p.duel_min_stars IS NULL OR b.difficultyrating >= p.duel_min_stars)
  AND (p.duel_max_stars IS NULL OR b.difficultyrating <= p.duel_max_stars);
