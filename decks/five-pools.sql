-- Run once on your private osu-web database. Creates a new, initially inactive pool.
START TRANSACTION;
INSERT INTO matchmaking_pools
    (name, ruleset_id, variant_id, type, active, lobby_size, use_dmr,
     duel_deck, duel_min_stars, duel_max_stars, created_at, updated_at)
VALUES
    (CONVERT(0x416c6c2052616e6b6564 USING utf8mb4), 0, 0, 'ranked_play', 0, 2, 0,
     'ranked', NULL, NULL, NOW(), NOW());
SET @duel_pool = LAST_INSERT_ID();
SET @available = (SELECT COUNT(*) FROM duel_eligible_beatmaps WHERE pool_id = @duel_pool);
UPDATE matchmaking_pools SET active = (@available >= 20) WHERE id = @duel_pool;
COMMIT;
SELECT @duel_pool AS pool_id, @available AS eligible, (@available >= 20) AS active;

-- Run once on your private osu-web database. Creates a new, initially inactive pool.
START TRANSACTION;
INSERT INTO matchmaking_pools
    (name, ruleset_id, variant_id, type, active, lobby_size, use_dmr,
     duel_deck, duel_min_stars, duel_max_stars, created_at, updated_at)
VALUES
    (CONVERT(0x416c6c2052616e6b6564 USING utf8mb4), 1, 0, 'ranked_play', 0, 2, 0,
     'ranked', NULL, NULL, NOW(), NOW());
SET @duel_pool = LAST_INSERT_ID();
SET @available = (SELECT COUNT(*) FROM duel_eligible_beatmaps WHERE pool_id = @duel_pool);
UPDATE matchmaking_pools SET active = (@available >= 20) WHERE id = @duel_pool;
COMMIT;
SELECT @duel_pool AS pool_id, @available AS eligible, (@available >= 20) AS active;

-- Run once on your private osu-web database. Creates a new, initially inactive pool.
START TRANSACTION;
INSERT INTO matchmaking_pools
    (name, ruleset_id, variant_id, type, active, lobby_size, use_dmr,
     duel_deck, duel_min_stars, duel_max_stars, created_at, updated_at)
VALUES
    (CONVERT(0x416c6c2052616e6b6564 USING utf8mb4), 2, 0, 'ranked_play', 0, 2, 0,
     'ranked', NULL, NULL, NOW(), NOW());
SET @duel_pool = LAST_INSERT_ID();
SET @available = (SELECT COUNT(*) FROM duel_eligible_beatmaps WHERE pool_id = @duel_pool);
UPDATE matchmaking_pools SET active = (@available >= 20) WHERE id = @duel_pool;
COMMIT;
SELECT @duel_pool AS pool_id, @available AS eligible, (@available >= 20) AS active;

-- Run once on your private osu-web database. Creates a new, initially inactive pool.
START TRANSACTION;
INSERT INTO matchmaking_pools
    (name, ruleset_id, variant_id, type, active, lobby_size, use_dmr,
     duel_deck, duel_min_stars, duel_max_stars, created_at, updated_at)
VALUES
    (CONVERT(0x416c6c2052616e6b6564 USING utf8mb4), 3, 4, 'ranked_play', 0, 2, 0,
     'ranked', NULL, NULL, NOW(), NOW());
SET @duel_pool = LAST_INSERT_ID();
SET @available = (SELECT COUNT(*) FROM duel_eligible_beatmaps WHERE pool_id = @duel_pool);
UPDATE matchmaking_pools SET active = (@available >= 20) WHERE id = @duel_pool;
COMMIT;
SELECT @duel_pool AS pool_id, @available AS eligible, (@available >= 20) AS active;

-- Run once on your private osu-web database. Creates a new, initially inactive pool.
START TRANSACTION;
INSERT INTO matchmaking_pools
    (name, ruleset_id, variant_id, type, active, lobby_size, use_dmr,
     duel_deck, duel_min_stars, duel_max_stars, created_at, updated_at)
VALUES
    (CONVERT(0x416c6c2052616e6b6564 USING utf8mb4), 3, 7, 'ranked_play', 0, 2, 0,
     'ranked', NULL, NULL, NOW(), NOW());
SET @duel_pool = LAST_INSERT_ID();
SET @available = (SELECT COUNT(*) FROM duel_eligible_beatmaps WHERE pool_id = @duel_pool);
UPDATE matchmaking_pools SET active = (@available >= 20) WHERE id = @duel_pool;
COMMIT;
SELECT @duel_pool AS pool_id, @available AS eligible, (@available >= 20) AS active;
