// Isolated UI test. Load the HUD, never run the gameplay clock or feed input.
using System.Reflection;
using osu.Framework;
using osu.Framework.Audio.Track;
using osu.Framework.Graphics;
using osu.Framework.Platform;
using osu.Framework.Screens;
using osu.Framework.Testing;
using osu.Game;
using osu.Game.Beatmaps;
using osu.Game.Graphics.UserInterface;
using osu.Game.Graphics.UserInterfaceV2;
using osu.Game.Online.Multiplayer;
using osu.Game.Online.Multiplayer.MatchTypes.RankedPlay;
using osu.Game.Online.RankedPlay;
using osu.Game.Rulesets.Configuration;
using osu.Game.Rulesets.Mania;
using osu.Game.Rulesets.Mania.Configuration;
using osu.Game.Rulesets.Mania.UI;
using osu.Game.Screens.OnlinePlay.Matchmaking.RankedPlay;
using osu.Game.Screens.Play;
using osu.Game.Screens.Play.HUD;
using osu.Game.Screens.Play.Leaderboards;

// Pure configuration and score checks. No game host, rendering, user database or gameplay input.
if (args is ["--settings"])
{
    var mania = new ManiaRuleset();
    using var config = new ManiaRulesetConfigManager(null, mania.RulesetInfo);
    ILocalManiaAppearance appearance = config;
    using var slider = new FormSliderBar<double> { Current = appearance.ScrollSpeed, KeyboardStep = 1 };
    void checkSpeed(double expected)
    {
        if (Math.Abs(slider.Current.Value - expected) > 0.00001 ||
            Math.Abs(config.Get<double>(ManiaRulesetSetting.ScrollSpeed) - expected) > 0.00001 ||
            Math.Abs(appearance.ScrollTime - DrawableManiaRuleset.ComputeScrollTime(expected)) > 0.00001)
            throw new InvalidOperationException($"Speed binding diverged at {expected}.");
    }

    checkSpeed(8);
    slider.Current.Value = 22.37;
    checkSpeed(22.4);
    slider.Current.Value = 0;
    checkSpeed(1);
    slider.Current.Value = 42;
    checkSpeed(40);
    appearance.ApplyScrollSettings(29.5, "Up", null);
    checkSpeed(29.5);
    if (!appearance.ScrollUp) throw new InvalidOperationException("Direction import failed.");
    config.SetValue(ManiaRulesetSetting.ScrollSpeed, 18.1);
    checkSpeed(18.1);
    Console.WriteLine("PASS native slider, speed range, precision, preview time and settings import.");

    foreach (int keyCount in new[] { 4, 6, 7 })
    foreach (string mod in new[] { "NM", "MR", "HD", "DT", "HT" })
    {
        var target = LocalDuelClient.PracticeTarget(mania, keyCount, mod);
        if (target.Resolve("") != target.Default || target.WithoutMods(target.Default) != 800000 ||
            target.Resolve("1") != 1 || target.Resolve("123,457") != 123457 || target.Resolve("123457") != 123457 ||
            target.Resolve("123，457") != 123457 || target.Resolve(target.Maximum.ToString()) != target.Maximum ||
            target.Resolve((target.Maximum + 1).ToString()) != 0 ||
            Math.Round(target.WithoutMods(123457) * target.Multiplier) != 123457 ||
            new[] { "0", "-1", "1.5", "12,3456", "1e5", "x", "10000000" }.Any(x => target.Resolve(x) != 0))
            throw new InvalidOperationException($"Offline target failed for {keyCount}K {mod}.");
        if (keyCount == 4) Console.WriteLine($"{mod} default {target.Default} / max {target.Maximum}");
    }
    Console.WriteLine("PASS offline targets across 4K, 6K, 7K and five mods.");
    return 0;
}

if (args.Length < 1 || Path.GetFileName(args[0]) != "preview-qa" || !File.Exists(Path.Combine(args[0], "ghost.json")))
    throw new ArgumentException("Pass a separate preview-qa directory containing the test deck and staged maps.");

string? option(string name) => args.Skip(1).FirstOrDefault(a => a.StartsWith(name + "="))?[(name.Length + 1)..];
bool visual = args.Contains("--visual");
bool route = visual || args.Contains("--route");
if (route && option("--map") != null)
    throw new ArgumentException("The two-round test only uses cards actually drawn.");
Environment.SetEnvironmentVariable("DUEL_PREVIEW", Path.GetFullPath(args[0]));
Environment.SetEnvironmentVariable("REALM_DISABLE_ANALYTICS", "1");
var damage = LocalDuelClient.CalculateDamage(1_000_000, 999999, 2.0);
if (damage.NewLife != 1 || damage.Damage != 2049998 || damage.RawDamage != 1049999 ||
    LocalDuelClient.CalculateDamage(12345, 0, 1.5).NewLife != 12345 ||
    LocalDuelClient.CalculateDamage(120000, 10001, 1.5).NewLife != 54998 ||
    LocalDuelClient.CalculateDamage(1, 1, 1.5).NewLife != 0)
    throw new InvalidOperationException("Unexpected damage.");
Console.WriteLine("PASS damage, rounding, draw and full-life protection.");
using GameHost host = visual
    ? Host.GetSuitableDesktopHost("private-duel-qa", new HostOptions { IPCPipeName = "private-duel-qa", FriendlyGameName = "Private Duel QA" })
    : new HeadlessGameHost("private-duel-qa");
var test = new Check
{
    Visual = visual,
    Route = route,
    SkinName = option("--skin"),
    Ranked = args.Contains("--ranked") || option("--small") != null,
    Small = option("--small")?.Split(','),
    Opponent = option("--opponent") is string offset ? int.Parse(offset) : 0,
    Map = option("--map") is string map ? int.Parse(map) : null
};
host.Run(test);
return test.Passed ? 0 : 1;

// A no-input fixture. The production loader and HUD still use the dependencies
// registered by LocalDuelPlayer. Do not call base.StartGameplay() in this test.
public partial class HudLoadOnly(LocalDuelClient client) : LocalDuelPlayer(client)
{
    public bool Ready => LoadedBeatmapSuccessfully && HUDOverlay.ChildrenOfType<DrawableGameplayLeaderboard>()
        .Any(board => board.LoadState == LoadState.Loaded);

    protected override void PrepareReplay() { }

    // Keep the song preview's audio clock completely separate from this fixture.
    protected override GameplayClockContainer CreateGameplayClockContainer(WorkingBeatmap beatmap, double gameplayStart)
        => new GameplayClockContainer(new TrackVirtual(60000), applyOffsets: false, requireDecoupling: true);

    protected override void StartGameplay()
    {
        GameplayClockContainer.Stop();
        GameplayClockContainer.Reset(time: -1000, startClock: false);
        ScoreProcessor.NewJudgement += _ => throw new Exception("Unexpected judgement in HUD load test.");
    }

    public void VerifyStopped()
    {
        if (!GameplayClockContainer.IsPaused.Value || GameplayClockContainer.IsRunning || Score.ScoreInfo.TotalScore != 0)
            throw new Exception($"Expected a stopped clock and no gameplay. Paused={GameplayClockContainer.IsPaused.Value}, running={GameplayClockContainer.IsRunning}, score={Score.ScoreInfo.TotalScore}.");
    }

    public void VerifyProgress(LocalDuelClient duel)
    {
        var panels = HUDOverlay.ChildrenOfType<DrawableGameplayLeaderboardScore>().ToArray();
        if (!duel.HasHistory)
        {
            if (panels.Length != 0) throw new Exception("Unexpected Ghost HUD in local Ranked.");
            return;
        }
        if (panels.Length != 2 || !panels.All(p => p.Expanded.Value && p.LoadState == LoadState.Loaded))
            throw new Exception("Missing native leaderboard rows.");
        var opponent = panels.Single(p => !p.Tracked);
        var human = panels.Single(p => p.Tracked);
        var provider = (LocalDuelLeaderboard)typeof(LocalDuelPlayer)
                      .GetField("leaderboardProvider", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(this)!;
        var data = duel.RoundProgress!;
        if (!provider.Visible.Value || opponent.TotalScore.Value != 0 || human.TotalScore.Value != 0)
            throw new Exception("Incorrect initial scores or visibility.");
        var toggle = (osu.Framework.Bindables.Bindable<bool>)typeof(HUDOverlay)
                     .GetField("configLeaderboardVisibility", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(HUDOverlay)!;
        toggle.Value = false;
        if (provider.Visible.Value) throw new Exception("Leaderboard visibility toggle is disconnected.");
        toggle.Value = true;
        // Seek the read-only data source, never the gameplay clock.
        int middle = data.Samples.Length / 2;
        int[] point = data.Samples[middle];
        provider.Seek(point[0] - 0.01);
        if (opponent.TotalScore.Value != data.Samples[middle - 1][1]) throw new Exception("Score shown early.");
        provider.Seek(point[0]);
        if (opponent.TotalScore.Value != point[1] || opponent.Combo.Value != point[2] ||
            Math.Abs(opponent.Accuracy.Value - point[3] / 1000000d) > 0.000001 ||
            opponent.ScorePosition.Value != 1 || human.ScorePosition.Value != 2)
            throw new Exception("Native score, accuracy, combo or position out of sync.");
        provider.Seek(double.PositiveInfinity);
        if (opponent.TotalScore.Value != duel.RoundTarget) throw new Exception("End score out of sync.");
        provider.Seek(-1000);
        if (opponent.TotalScore.Value != 0 || human.ScorePosition.Value != 1) throw new Exception("Rewind failed.");
        Console.WriteLine($"PASS two native rows, visibility, score ordering, seek and rewind. Midpoint {point[1]} / {point[2]}x, end {duel.RoundTarget}.");
    }
}

public partial class Check : OsuGame
{
    protected override void LoadComplete()
    {
        base.LoadComplete();
        Audio.Volume.Value = Audio.VolumeTrack.Value = Audio.VolumeSample.Value = 0;
        LocalConfig.SetValue(osu.Game.Configuration.OsuSetting.HitsoundVolume, 0d);
        LocalConfig.SetValue(osu.Game.Configuration.OsuSetting.GameplayLeaderboard, false);
    }

    public bool Ranked { get; init; }
    public bool Visual { get; init; }
    public bool Route { get; init; }
    public string? SkinName { get; init; }
    public string[]? Small { get; init; }
    public int? Map { get; init; }
    public int Opponent { get; init; }
    public bool Passed { get; private set; }
    private int step;
    private Guid[] initial = [];
    private readonly DateTime deadline = DateTime.UtcNow.AddMinutes(5);
    private int opened;
    private int firstMap;

    // Exercise the native play-card path, including delayed events and the opponent's pick.
    // Replace only the final loader before either player can choose a card.
    private void bindStoppedLoader(RankedPlayScreen screen, LocalDuelClient client)
    {
        var original = typeof(RankedPlayScreen).GetMethod("onLoadRequested", BindingFlags.Instance | BindingFlags.NonPublic)!
            .CreateDelegate<Action>(screen);
        var evt = typeof(MultiplayerClient).GetField("LoadRequested", BindingFlags.Instance | BindingFlags.NonPublic)!;
        if (!Equals(evt.GetValue(client), original)) throw new Exception("Unexpected gameplay loader. Test stopped.");
        client.LoadRequested -= original;
        if (evt.GetValue(client) != null) throw new Exception("Could not isolate gameplay loader.");
        client.LoadRequested += () => Scheduler.Add(() =>
        {
            if (step != 4 || !screen.IsCurrentScreen()) throw new Exception("Premature gameplay request.");
            opened++;
            screen.Push(new PlayerLoader(() => new HudLoadOnly(client)));
        });
    }

    protected override void Update()
    {
        base.Update();
        if (Visual && Host.Window != null && Host.Window.Title != "Private Duel QA")
            Host.Window.Title = "Private Duel QA";
        if (DateTime.UtcNow > deadline)
        {
            Console.WriteLine($"Timed out at step {step} ({ScreenStack?.CurrentScreen?.GetType().Name})");
            Exit();
            return;
        }
        if (step == 0 && ScreenStack?.CurrentScreen is DuelSetupScreen setup && setup.IsCurrentScreen() &&
            ((ShearedButton)typeof(DuelSetupScreen).GetField("skin", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(setup)!).Enabled.Value)
        {
            step++;
            if (SkinName != null)
            {
                var cycle = (ShearedButton)typeof(DuelSetupScreen).GetField("skin", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(setup)!;
                bool matches() => SkinManager.CurrentSkinInfo.Value.Value.Name.Contains(SkinName, StringComparison.OrdinalIgnoreCase);
                for (int i = 0; i < 8 && !matches(); i++) cycle.Action!();
                if (!matches()) throw new Exception("Requested test skin not installed.");
                Console.WriteLine($"PASS skin {SkinManager.CurrentSkinInfo.Value.Value.Name}.");
            }
            Console.WriteLine("VIEW setup");
            Scheduler.AddDelayed(() =>
            {
                if (Ranked)
                {
                    ((OsuTextBox)typeof(DuelSetupScreen).GetField("rankInput", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(setup)!).Text = "";
                    var field = typeof(DuelSetupScreen).GetField("ranked", BindingFlags.Instance | BindingFlags.NonPublic)!;
                    var button = (osu.Game.Graphics.UserInterface.ShearedButton)field.GetValue(setup)!;
                    if (!button.Enabled.Value) throw new Exception("Installed pool disabled.");
                    OsuTextBox input(string name) => (OsuTextBox)typeof(DuelSetupScreen)
                        .GetField(name, BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(setup)!;
                    input("minimum").Text = "6";
                    input("maximum").Text = "4";
                    if (button.Enabled.Value) throw new Exception("Invalid star range accepted.");
                    input("minimum").Text = "3";
                    input("mapper").Text = "no such mapper xyz 555";
                    if (button.Enabled.Value) throw new Exception("Mapper filter ignored.");
                    input("mapper").Text = "";
                    input("artist").Text = "no such artist xyz 555";
                    if (button.Enabled.Value) throw new Exception("Artist filter ignored.");
                    input("artist").Text = "";
                    if (!button.Enabled.Value) throw new Exception("Expected maps between 3 and 4 stars.");
                    Console.WriteLine("PASS live star, mapper and artist filters.");
                    if (Small is { Length: 2 })
                    {
                        input("minimum").Text = "";
                        input("maximum").Text = "";
                        input("artist").Text = Small[0];
                        input("mapper").Text = Small[1];
                        var ids = (int[])typeof(DuelSetupScreen).GetField("filtered", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(setup)!;
                        if (ids.Length != 5 || !button.Enabled.Value) throw new Exception($"Expected five filtered maps, got {ids.Length}.");
                        var cycle = (ShearedButton)typeof(DuelSetupScreen).GetField("skin", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(setup)!;
                        var seen = new HashSet<Guid>();
                        for (int i = 0; i < 3; i++)
                        {
                            cycle.Action!();
                            seen.Add(SkinManager.CurrentSkinInfo.Value.ID);
                        }
                        if (seen.Count < 3) throw new Exception("Did not find two imported skins and Argon.");
                        cycle.Action!();
                        Console.WriteLine($"PASS combined filter, 5 cards, skin switcher and {SkinManager.CurrentSkinInfo.Value.Value.Name}.");
                    }
                    button.Action!();
                }
                else
                {
                    if (Opponent > 0)
                    {
                        var next = (ShearedButton)typeof(DuelSetupScreen).GetField("next", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(setup)!;
                        if (!next.Enabled.Value) throw new Exception("Opponent selector disabled.");
                        for (int i = 0; i < Opponent; i++) next.Action!();
                        Console.WriteLine("PASS opponent selector.");
                    }
                    Scheduler.AddDelayed(() => typeof(DuelSetupScreen).GetMethod("startGhost", BindingFlags.Instance | BindingFlags.NonPublic)!.Invoke(setup, null),
                        Visual && Opponent > 0 ? 12000 : 0);
                }
            }, Visual ? 14000 : 1000);
        }
        if (ScreenStack?.CurrentScreen is HudLoadOnly probe)
        {
            probe.VerifyStopped();
            if (step == 4 && probe.Ready)
            {
                step++;
                Console.WriteLine($"VIEW paused HUD, round {opened}");
                Scheduler.AddDelayed(() =>
                {
                    probe.VerifyStopped();
                    probe.VerifyProgress((LocalDuelClient)MultiplayerClient);
                    if (!probe.Ready) throw new Exception("Leaderboard disappeared during HUD load.");
                    Console.WriteLine($"PASS LocalDuelPlayer HUD + DrawableGameplayLeaderboard, map {Beatmap.Value.BeatmapInfo.OnlineID}, clock stopped.");
                    probe.Exit();
                }, Visual && opened == 1 ? 18000 : 1500);
            }
            return;
        }
        if (ScreenStack?.CurrentScreen is not RankedPlayScreen screen || MultiplayerClient.Room?.MatchState is not RankedPlayRoomState state) return;
        var client = (LocalDuelClient)MultiplayerClient;
        var hand = state.Users[LocalDuelClient.Human].Hand;
        if (step == 1 && screen.ActiveSubScreen is DiscardScreen && state.Stage == RankedPlayStage.CardDiscard)
        {
            step++;
            if (Route) bindStoppedLoader(screen, client);
            Scheduler.AddDelayed(() =>
            {
                initial = state.Users.Values.SelectMany(u => u.Hand).Select(card => card.ID).ToArray();
                if (initial.Distinct().Count() != 10 || hand.Count != 5) throw new Exception("Wrong hand sizes");
                if (hand.Select(c => client.GetCardWithPlaylistItem(c).PlaylistItem.Value!.BeatmapID).Distinct().Count() != 5)
                    throw new Exception("Duplicate player cards.");
                if (Ranked && Small == null && hand.Any(c => client.GetCardWithPlaylistItem(c).PlaylistItem.Value!.StarRating is < 3 or > 4))
                    throw new Exception("Unfiltered card.");
                Console.WriteLine("PASS native intro, two hands, unique maps and discard screen.");
                _ = client.DiscardCards(hand.ToArray());
            }, Visual ? 12000 : 3500);
        }
        if (step == 2 && screen.ActiveSubScreen is PickScreen && state.Stage == RankedPlayStage.CardPlay)
        {
            step++;
            Scheduler.AddDelayed(() =>
            {
                if (hand.Count != 5 || hand.Any(c => initial.Contains(c.ID))) throw new Exception("Failed to replace hand.");
                if (hand.Select(c => client.GetCardWithPlaylistItem(c).PlaylistItem.Value!.BeatmapID).Distinct().Count() != 5)
                    throw new Exception("Duplicate replacements within one hand.");
                if (hand.Any(c => !client.GetCardWithPlaylistItem(c).PlaylistItem.Value!.BeatmapChecksum.Any()))
                    throw new Exception("Missing checksum.");
                Console.WriteLine("PASS five replacements and native card picker.");
                if (Route)
                {
                    firstMap = client.GetCardWithPlaylistItem(hand[0]).PlaylistItem.Value!.BeatmapID;
                    _ = client.PlayCard(hand[0]);
                    return;
                }
                // Supply the warmup item without scheduling the live game's auto-start.
                var card = hand[0];
                var item = client.GetCardWithPlaylistItem(card).PlaylistItem.Value!;
                if (Map is int id)
                {
                    var map = LocalDuelClient.Maps[id];
                    item.BeatmapID = id;
                    item.BeatmapChecksum = map.Checksum;
                    item.StarRating = map.StarRating;
                }
                client.Room!.Playlist.Add(item);
                client.Room.Settings.PlaylistItemId = item.ID;
                _ = ((IRankedPlayClient)client).RankedPlayCardPlayed(card);
                state.Stage = RankedPlayStage.GameplayWarmup;
                _ = ((IMultiplayerClient)client).MatchRoomStateChanged(state);
            }, Visual ? 9000 : 3000);
        }
        if (step == 3 && screen.ActiveSubScreen is GameplayWarmupScreen)
        {
            step++;
            Console.WriteLine($"VIEW warmup, round {state.CurrentRound}");
            Scheduler.AddDelayed(() =>
            {
                if (Ruleset.Value.OnlineID != 3 || Beatmap.Value.BeatmapInfo.OnlineID != client.Room!.CurrentPlaylistItem.BeatmapID ||
                    (Map != null && Beatmap.Value.BeatmapInfo.OnlineID != Map))
                    throw new Exception("Wrong map or ruleset.");
                Console.WriteLine("PASS native warmup loads the selected local 4K map.");
                var map = LocalDuelClient.Maps[client.Room!.CurrentPlaylistItem.BeatmapID];
                if (map.BeatmapSet is not LocalDuelClient.LocalSet set || set.Submitted.Year < 2007 || set.Ranked == null ||
                    map.TotalObjectCount <= 0 || map.BPM != Math.Round(map.BPM, 2))
                    throw new Exception($"Missing card data {map.OnlineID}, dates {setDate(map.BeatmapSet)}, objects {map.TotalObjectCount}, BPM {map.BPM}.");
                if (!Ranked && (!set.HasOnlineStats || map.PlayCount == 0 || set.Ratings.Length == 0 || string.IsNullOrEmpty(set.Tags) ||
                                client.RoundProgress is not { Samples.Length: > 1 } values || values.Samples[^1][1] != client.RoundTarget))
                    throw new Exception("Missing verified metadata or score samples.");
                if (map.OnlineID == 5111622 && (map.CircleCount != 2123 || map.SliderCount != 2663 || map.BPM != 270 || map.FailTimes == null))
                    throw new Exception("Unexpected Executioner metadata.");
                Console.WriteLine($"PASS metadata {map.OnlineID}, {map.CircleCount} notes, {map.SliderCount} holds, {map.BPM} BPM, submitted {set.Submitted:yyyy-MM-dd}, {map.PlayCount} plays.");
                if (Route)
                {
                    if (opened != state.CurrentRound - 1 || (opened == 0) != (map.OnlineID == firstMap) ||
                        client.Room.CurrentPlaylistItem.OwnerID != state.ActiveUserId || state.Users[state.ActiveUserId!.Value].Hand.Count != 4)
                        throw new Exception("Wrong owner, repeated pick, or card was not removed.");
                    Console.WriteLine($"PASS live pick {state.CurrentRound} by {state.ActiveUserId}, map {map.OnlineID}.");
                    return;
                }
                state.Stage = RankedPlayStage.Gameplay;
                _ = ((IMultiplayerClient)client).MatchRoomStateChanged(state);
                screen.Push(new PlayerLoader(() => new HudLoadOnly(client)));
            }, 2500);
        }
        if (step == 5 && screen.ActiveSubScreen is ResultsScreen result)
        {
            step++;
            if (client.OpponentScore.TotalScore <= 0 || client.OpponentScore.UserID != (Ranked ? LocalDuelClient.Target : LocalDuelClient.Ghost) ||
                (Ranked && client.OpponentScore.TotalScore != client.RoundTarget) ||
                client.OpponentScore.BeatmapInfo?.OnlineID != client.Room!.CurrentPlaylistItem.BeatmapID)
                throw new Exception("Ghost result mismatch.");
            Scheduler.AddDelayed(() =>
            {
                if (!Ranked && (client.OpponentScore.TotalScore != client.RoundProgress!.Samples[^1][1] ||
                                client.OpponentScore.MaxCombo != client.RoundProgress.MaxCombo ||
                                client.OpponentScore.Accuracy != client.RoundProgress.Accuracy))
                    throw new Exception("End-of-replay and results screen do not agree.");
                if (typeof(ResultsScreen).GetField("mainPanel", BindingFlags.NonPublic | BindingFlags.Instance)!.GetValue(result) == null)
                    throw new Exception("Missing results panel.");
                Console.WriteLine("PASS native results panel with " + (Ranked ? "local target." : "replay score."));
            }, 5000);
        }
        if (step == 6 && screen.ActiveSubScreen is OpponentPickScreen)
        {
            step++;
            int other = Ranked ? LocalDuelClient.Target : LocalDuelClient.Ghost;
            if (state.CurrentRound != 2 || state.ActiveUserId != other || state.DamageMultiplier != 1 ||
                state.Users[other].DamageMultiplier != 1 || state.Users[LocalDuelClient.Human].Life >= 1000000)
                throw new Exception("Incorrect round transition.");
            Console.WriteLine("PASS second round and both multipliers.");
            if (Route)
            {
                step = 3;
                return;
            }
            // Reuse the score fixture before the scheduled opponent action. No gameplay is loaded.
            state.Users[LocalDuelClient.Human].Life = 1;
            state.Stage = RankedPlayStage.Gameplay;
            client.FinishRound();
        }
        if ((step == 7 || (Route && step == 6 && opened == 2)) && screen.ActiveSubScreen is EndedScreen)
        {
            step = 8;
            if (state.WinningUserId != (Ranked ? LocalDuelClient.Target : LocalDuelClient.Ghost) ||
                state.Users[LocalDuelClient.Human].Life != 0 || state.WinningUser?.RoundsWon != 2)
                throw new Exception("Incorrect final result.");
            Scheduler.AddDelayed(() =>
            {
                Console.WriteLine("PASS terminal damage, winner and native match-end screen.");
                Passed = true;
                Exit();
            }, 1800);
        }
    }

    private static string setDate(osu.Game.Online.API.Requests.Responses.APIBeatmapSet? set) => $"{set?.Submitted}/{set?.Ranked}";
}
