-- Optional maintenance on the private database only. Expire old temporary replay caches.
START TRANSACTION;
DELETE FROM duel_ghost_scores WHERE checked_at < UTC_TIMESTAMP() - INTERVAL 1 DAY;
UPDATE matchmaking_pools p SET p.active = 0
WHERE p.duel_deck = 'ghost'
  AND (SELECT COUNT(*) FROM duel_ghost_scores g WHERE g.pool_id = p.id) < 20;
COMMIT;
