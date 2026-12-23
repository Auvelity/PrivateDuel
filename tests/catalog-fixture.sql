-- Minimal, empty catalogue for a throwaway SQL integration test. Not a full osu-web schema.
CREATE TABLE matchmaking_pools (
    id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY, name VARCHAR(255) NOT NULL,
    ruleset_id SMALLINT NOT NULL, variant_id SMALLINT NOT NULL DEFAULT 0,
    type ENUM('quick_play', 'ranked_play') NOT NULL, active BOOL NOT NULL,
    lobby_size INT NOT NULL, use_dmr BOOL NOT NULL, created_at DATETIME, updated_at DATETIME
) ENGINE=InnoDB;
CREATE TABLE osu_beatmapsets (
    beatmapset_id INT UNSIGNED PRIMARY KEY, user_id INT UNSIGNED, artist VARCHAR(80), title VARCHAR(80),
    creator VARCHAR(80), displaytitle VARCHAR(200), bpm FLOAT, approved TINYINT, approved_date DATETIME,
    submit_date DATETIME, versions_available TINYINT UNSIGNED, difficulty_names VARCHAR(2048),
    deleted_at DATETIME, download_disabled BOOL DEFAULT 0, download_disabled_url VARCHAR(100)
);
CREATE TABLE osu_beatmaps (
    beatmap_id INT UNSIGNED PRIMARY KEY, beatmapset_id INT UNSIGNED, user_id INT UNSIGNED,
    filename VARCHAR(150), checksum VARCHAR(32), version VARCHAR(80), total_length INT, hit_length INT,
    bpm FLOAT, playmode TINYINT, approved TINYINT, difficultyrating FLOAT, diff_drain FLOAT,
    diff_size FLOAT, diff_overall FLOAT, diff_approach FLOAT, osu_file_version TINYINT UNSIGNED,
    countNormal INT, countSlider INT, countSpinner INT, countTotal INT, last_update DATETIME, deleted_at DATETIME
);
CREATE TABLE osu_beatmap_difficulty (
    beatmap_id INT UNSIGNED, mode TINYINT, mods INT UNSIGNED, diff_unified FLOAT,
    PRIMARY KEY (beatmap_id, mode, mods)
);
