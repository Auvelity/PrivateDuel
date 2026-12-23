-- Read-only. Shows even inactive and empty pools, as well as unavailable requested IDs.
SELECT p.id, p.name, p.ruleset_id, p.variant_id, p.duel_deck, p.active,
       COUNT(d.beatmap_id) AS eligible, LEAST(50, COUNT(d.beatmap_id)) AS deck_size,
       MIN(d.difficultyrating) AS min_stars, MAX(d.difficultyrating) AS max_stars
FROM matchmaking_pools p
LEFT JOIN duel_eligible_beatmaps d ON d.pool_id = p.id
WHERE p.duel_deck IS NOT NULL
GROUP BY p.id, p.name, p.ruleset_id, p.variant_id, p.duel_deck, p.active;

SELECT e.pool_id, e.beatmap_id AS unavailable_id
FROM duel_deck_entries e
LEFT JOIN duel_eligible_beatmaps d ON d.pool_id = e.pool_id AND d.beatmap_id = e.beatmap_id
WHERE d.beatmap_id IS NULL
ORDER BY e.pool_id, e.beatmap_id;

SELECT g.pool_id, g.source_user_id, MIN(g.checked_at) AS oldest_check_utc,
       COUNT(*) AS snapshots, COUNT(d.beatmap_id) AS eligible
FROM duel_ghost_scores g
LEFT JOIN duel_eligible_beatmaps d ON d.pool_id = g.pool_id AND d.beatmap_id = g.beatmap_id
GROUP BY g.pool_id, g.source_user_id;
