using Microsoft.Extensions.Logging.Abstractions;
using Newtonsoft.Json;
using osu.Game.Online.API.Requests.Responses;
using osu.Server.Spectator.Database;
using osu.Server.Spectator.Hubs.Multiplayer.Matchmaking.Queue;
using osu.Server.Spectator.Hubs.Multiplayer.Matchmaking.RankedPlay;

// Read-only preflight against the same Dapper mapping and selector used by the private hub.
var factory = new DatabaseFactory(NullLoggerFactory.Instance);
using var db = factory.GetInstance();
var pools = (await db.GetActiveMatchmakingPoolsAsync()).Where(p => p.duel_deck != null).ToArray();
if (pools.Length == 0)
    throw new InvalidOperationException("No active custom pools. Check decks/check.sql first.");

foreach (var pool in pools)
{
    var current = await db.GetMatchmakingPoolAsync(pool.id) ?? throw new InvalidOperationException();
    if (current.ranked || current.duel_deck == null)
        throw new InvalidOperationException($"Pool {pool.id} is not a friendly custom deck.");

    var maps = await db.GetDuelDeckBeatmapsAsync(current.id, current.duel_deck, current.ruleset_id, current.variant_id);
    var byId = maps.ToDictionary(m => m.beatmap_id);
    var selector = await MatchmakingBeatmapSelector.Initialise(current, factory);
    if (current.IsGhost)
    {
        foreach (var map in maps)
        {
            var score = JsonConvert.DeserializeObject<SoloScoreInfo>(map.ghost_json!);
            if (score == null || score.BeatmapID != map.beatmap_id || score.RulesetID != map.playmode ||
                score.TotalScore != map.ghost_total || !score.Passed)
                throw new InvalidOperationException("Mismatched ghost result.");
        }
    }
    int size = Math.Min(maps.Length, RankedPlayMatchController.DECK_SIZE);
    for (int i = 0; i < 100; i++)
    {
        var deck = selector.GetAppropriateBeatmaps(RankedPlayMatchController.DECK_SIZE, []);
        if (deck.Length != size || deck.Select(b => b.beatmap_id).Distinct().Count() != size)
            throw new InvalidOperationException("Wrong deck size or duplicate card.");
        foreach (var card in deck)
        {
            var item = card.ToPlaylistItem();
            if (item.RulesetID != current.ruleset_id || byId[item.BeatmapID].checksum != item.BeatmapChecksum)
                throw new InvalidOperationException("Wrong mode or checksum.");
        }
    }
    Console.WriteLine($"{pool.id} {pool.DisplayName} | {current.duel_deck} | eligible={maps.Length} | cards={size} | 100 draws OK");
}
