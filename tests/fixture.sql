-- For an empty disposable test database only. This is not an osu-web installer.
CREATE TABLE matchmaking_pools (
    id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY, name VARCHAR(255) NOT NULL,
    ruleset_id SMALLINT NOT NULL, variant_id SMALLINT NOT NULL DEFAULT 0,
    type ENUM('quick_play', 'ranked_play') NOT NULL, active BOOL NOT NULL,
    lobby_size INT NOT NULL, use_dmr BOOL NOT NULL, created_at DATETIME, updated_at DATETIME
) ENGINE=InnoDB;
CREATE TABLE osu_beatmapsets (
    beatmapset_id INT PRIMARY KEY, track_id INT, deleted_at DATETIME,
    download_disabled BOOL NOT NULL DEFAULT 0, download_disabled_url VARCHAR(100)
);
CREATE TABLE osu_beatmaps (
    beatmap_id INT PRIMARY KEY, beatmapset_id INT, playmode INT, diff_size FLOAT,
    approved INT, difficultyrating FLOAT, checksum VARCHAR(32), deleted_at DATETIME, hit_length INT
);
INSERT INTO osu_beatmapsets VALUES
    (1, NULL, NULL, 0, NULL), (2, 1, NULL, 0, NULL), (3, NULL, NULL, 1, NULL),
    (4, NULL, NULL, 0, 'unavailable'), (5, NULL, NOW(), 0, NULL);
-- Exactly 60 eligible standard ranked beatmaps. All are non-FA and shorter or longer
-- than the upstream pool. Only 20 of those lie in [4,5.25].
INSERT INTO osu_beatmaps
SELECT 1000 + a.n * 10 + b.n, 1, 0, 4, 1, 3 + a.n * 0.75,
       LPAD(HEX(1000 + a.n * 10 + b.n), 32, '0'), NULL, IF(b.n % 2, 25, 480)
FROM (SELECT 0 n UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4 UNION ALL SELECT 5) a
CROSS JOIN (SELECT 0 n UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4
            UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8 UNION ALL SELECT 9) b;
INSERT INTO osu_beatmaps VALUES
    (2001, 2, 0, 4, 2, 6, REPEAT('a',32), NULL, 100),
    (2002, 2, 0, 4, 4, 6, REPEAT('b',32), NULL, 100),
    (2003, 2, 1, 4, 1, 6, REPEAT('c',32), NULL, 100),
    (2004, 3, 0, 4, 1, 6, REPEAT('d',32), NULL, 100),
    (2005, 4, 0, 4, 1, 6, REPEAT('e',32), NULL, 100),
    (2006, 5, 0, 4, 1, 6, REPEAT('f',32), NULL, 100),
    (2007, 2, 0, 4, 1, 6, NULL, NULL, 100),
    (2008, 2, 0, 4, 1, 6, REPEAT('g',32), NULL, 100),
    (2009, 2, 0, 4, 1, 6, REPEAT('a',32), NOW(), 100),
    (2010, 2, 3, 4, 1, 6, REPEAT('a',32), NULL, 100),
    (2011, 2, 3, 7, 1, 6, REPEAT('b',32), NULL, 100);
