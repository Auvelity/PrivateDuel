// Synthetic data and loopback only. No game host, account, real library, input or scoring.
using System.IO.Compression;
using System.Net;
using System.Net.Http.Headers;
using System.Net.WebSockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using osu.Framework.Platform;
using osu.Game.Beatmaps;
using osu.Game.Database;
using osu.Game.Online.Multiplayer;
using osu.Game.Rulesets;

var scratch = Directory.CreateTempSubdirectory("PrivateDuel-mapcheck-");
Environment.SetEnvironmentVariable("DUEL_PREVIEW", scratch.FullName);
using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(40));
var token = deadline.Token;
try
{
    byte[] chart = Encoding.UTF8.GetBytes("osu file format v14\n[General]\nAudioFilename: song.mp3\nMode: 3\n[Metadata]\nTitle:Fixture\nArtist:Test\nCreator:Fixture\nVersion:Easy\nBeatmapID: 31\nBeatmapSetID: 20\n[Difficulty]\nCircleSize: 4\n[Events]\n0,0,\"cover.jpg\",0,0\n[TimingPoints]\n0,500,4,1,0,100,1,0\n[HitObjects]\n64,192,2000,1,0,0:0:0:0:\n");
    var target = new DuelMapTarget(31, 20, 4, Convert.ToHexString(MD5.HashData(chart)).ToLowerInvariant());
    byte[] music = new byte[2_110_000];
    new Random(17).NextBytes(music);
    using var payload = new MemoryStream();
    DuelMapFiles.Write(payload, chart, new MemoryStream(music), new MemoryStream([3, 1, 4]), token);
    byte[] bytes = payload.ToArray();
    string partial = Path.Combine(scratch.FullName, "song.osz.crdownload");
    payload.Position = 0;
    DuelMapFiles.Receive(payload, partial, target, token);
    using (var z = ZipFile.OpenRead(partial))
        check(z.Entries.Count == 3 && z.GetEntry("cover.jpg")?.Length == 3 && z.GetEntry("song.mp3")?.Length == music.Length);
    check(DuelMapFiles.Matches(partial, target with { Set = 0, Hash = "" }, out var resolved) && resolved == target);
    foreach (var other in new[] { target with { Id = 32 }, target with { Keys = 7 }, target with { Set = 22 }, target with { Hash = new string('0', 32) } })
        check(!DuelMapFiles.Matches(partial, other, out _));
    byte[] broken = bytes.ToArray();
    broken[^33] ^= 2;
    expectFailure(broken);
    expectFailure(bytes[..^1]);
    void expectFailure(byte[] damaged)
    {
        try { DuelMapFiles.Receive(new MemoryStream(damaged), Path.Combine(scratch.FullName, Guid.NewGuid().ToString()), target, token); }
        catch (InvalidDataException) { return; }
        throw new InvalidOperationException("Accepted corrupt package");
    }
    string unrelated = Path.Combine(scratch.FullName, "other.osz");
    File.Copy(partial, unrelated);
    using (var archive = ZipFile.Open(unrelated, ZipArchiveMode.Update)) archive.CreateEntry("../rejected.txt");
    check(!DuelMapFiles.Matches(unrelated, target, out _));
    string saved = Path.Combine(scratch.FullName, "renamed.osz");
    var found = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
    int callbacks = 0;
    using (var stop = CancellationTokenSource.CreateLinkedTokenSource(token))
    {
        var watcher = DuelMapDownloads.Find(scratch.FullName, DateTime.UtcNow.AddMinutes(-1), target, path =>
        {
            Interlocked.Increment(ref callbacks);
            found.TrySetResult(path);
            return Task.FromResult(true);
        }, () => throw new InvalidDataException("unreachable"), stop.Token);
        await Task.Delay(1500, token);
        check(!found.Task.IsCompleted);
        File.Move(partial, saved);
        using (File.Open(saved, FileMode.Open, FileAccess.Write, FileShare.None))
        {
            await Task.Delay(2750, token);
            check(!found.Task.IsCompleted);
        }
        check(await found.Task.WaitAsync(token) == saved);
        await Task.Delay(1400, token);
        check(callbacks == 1 && File.Exists(saved));
        stop.Cancel();
        try { await watcher; } catch (OperationCanceledException) { }
    }
    Console.WriteLine("Map files: valid, deferred, wrong map/set/keys/hash, unsafe entry, corruption, partial, locked, renamed, exactly once OK.");

    // Simulate a saved download already present at the time of a retry, and a busy import.
    using (var stop = CancellationTokenSource.CreateLinkedTokenSource(token))
    {
        int offers = 0;
        var watcher = DuelMapDownloads.Find(scratch.FullName, DateTime.MinValue, target, p =>
        {
            check(p == saved);
            if (++offers == 2) stop.Cancel();
            return Task.FromResult(offers > 1);
        }, () => throw new InvalidDataException(), stop.Token);
        try { await watcher; } catch (OperationCanceledException) { }
        check(offers == 2);
    }
    var storage = new NativeStorage(Path.Combine(scratch.FullName, "database"));
    using (var database = new RealmAccess(storage, "map-test"))
    using (var rulesets = new RealmRulesetStore(database, storage))
    {
        check(DuelMapFiles.Lookup(database, target).Status == DuelMapResult.Missing);
        var importer = new BeatmapImporter(storage, database);
        string copy = Path.Combine(scratch.FullName, "native.osz");
        File.Copy(saved, copy);
        var result = await importer.Import(new ImportTask(copy));
        check(result != null);
        var ready = DuelMapFiles.Lookup(database, target);
        check(ready.Status == DuelMapResult.Ready && ready.Chart?.BeatmapSet?.OnlineID == target.Set);
        check(DuelMapFiles.Lookup(database, target with { Hash = new string('0', 32) }).Status == DuelMapResult.OtherVersion);
        check(DuelMapFiles.Lookup(database, target with { Keys = 7 }).Status == DuelMapResult.WrongKeys);
        check(DuelMapFiles.Lookup(database, target with { Set = 0, Hash = "" }).Status == DuelMapResult.Ready);
        check(File.Exists(saved));
    }
    Console.WriteLine("Existing download, busy retry, native lazer import and private Realm lookup OK.");

    var builder = WebApplication.CreateSlimBuilder();
    builder.Logging.ClearProviders();
    builder.WebHost.ConfigureKestrel(s =>
    {
        s.Limits.MaxRequestBodySize = 0;
        s.Listen(IPAddress.Loopback, 0);
    });
    await using var app = builder.Build();
    MapRelay.Attach(app, IPAddress.IsLoopback);
    var lobby = new Lobby();
    app.UseWebSockets();
    app.MapGet("/duel/v2", async (HttpContext ctx) =>
    {
        using var socket = await ctx.WebSockets.AcceptWebSocketAsync();
        await new Peer(socket, lobby).Run("demo", ctx.RequestAborted);
    });
    await app.StartAsync(token);
    var local = new Uri(app.Urls.Single());
    var uri = new UriBuilder(local) { Scheme = "ws", Path = "/duel/v2" }.Uri;
    var transport = new DuelMapTransport(uri, false, token);
    using var http = new HttpClient(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false }) { BaseAddress = local };
    async Task<HttpResponseMessage> transfer(string ticket, byte[]? data = null)
    {
        using var req = new HttpRequestMessage(data == null ? HttpMethod.Get : HttpMethod.Post, "/duel/v2/map");
        req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", ticket);
        if (data != null)
        {
            req.Content = new ByteArrayContent(data);
            req.Content.Headers.ContentType = new MediaTypeHeaderValue("application/octet-stream");
        }
        return await http.SendAsync(req, token);
    }
    check((await transfer(new string('0', 64))).StatusCode == HttpStatusCode.Forbidden);
    var oversized = new MapRelay();
    check((await transfer(oversized.Upload, [])).StatusCode == HttpStatusCode.RequestEntityTooLarge);
    check((await transfer(oversized.Download)).StatusCode == HttpStatusCode.Forbidden);
    async Task send(ClientWebSocket peer, object data) =>
        await peer.SendAsync(JsonSerializer.SerializeToUtf8Bytes(data).AsMemory(), WebSocketMessageType.Text, true, token);
    async Task<JsonElement> read(ClientWebSocket peer, string expected)
    {
        var buffer = new byte[16384];
        int total = 0;
        WebSocketReceiveResult r;
        do
        {
            r = await peer.ReceiveAsync(new ArraySegment<byte>(buffer, total, buffer.Length - total), token);
            total += r.Count;
        } while (!r.EndOfMessage);
        var m = JsonSerializer.Deserialize<JsonElement>(buffer.AsSpan(0, total));
        if (m.GetProperty("type").GetString() != expected) throw new InvalidDataException($"Expected {expected}");
        return m;
    }
    foreach (string mode in new[] { "request-first", "prepared-first", "both-missing", "cancel", "legacy" })
    {
        using var a = new ClientWebSocket();
        using var b = new ClientWebSocket();
        ClientWebSocket[] peers = [a, b];
        bool deferred = mode == "both-missing";
        foreach (var peer in peers)
        {
            peer.Options.Proxy = null;
            await peer.ConnectAsync(uri, token);
            await send(peer, new { type = "hello", code = "demo", name = "fixture", keys = 4, mod = "NM", roomChat = true,
                deferredMaps = true, mapRelay = mode != "legacy" || peer == a });
            await read(peer, "ok");
            var maps = Enumerable.Range(31, 11).Select(id => new object[] { id, deferred && id == 31 ? "" : target.Hash, deferred && id == 31 ? 0 : 20 });
            await send(peer, new { type = "join", maps, opening = new[] { 31 } });
        }
        foreach (var peer in peers)
        {
            var paired = await read(peer, "paired");
            check(paired.GetProperty("mapRelay").GetBoolean() == (mode != "legacy"));
            await send(peer, new { type = "loaded" });
        }
        foreach (var peer in peers)
        {
            await read(peer, "deal");
            await send(peer, new { type = "discard", round = 1, keys = Array.Empty<Guid>() });
        }
        foreach (var peer in peers)
        {
            await read(peer, "swapped");
            await send(peer, new { type = "ready", round = 1 });
        }
        foreach (var peer in peers)
        {
            var pick = await read(peer, "pick");
            if (pick.GetProperty("own").GetBoolean())
                await send(peer, new { type = "play", round = 1, key = pick.GetProperty("hand")[0].GetProperty("key").GetGuid() });
        }
        foreach (var peer in peers) check((await read(peer, "reveal")).GetProperty("map").GetInt32() == 31);
        var need = new { type = "needMap", round = 1, map = 31 };
        var prepared = new { type = "prepared", round = 1, map = 31, set = 20, hash = target.Hash };
        if (mode != "legacy" && mode != "prepared-first") await send(a, need);
        if (deferred)
        {
            await send(b, need);
            foreach (var peer in peers) await read(peer, "mapUnavailable");
        }
        await send(b, prepared);
        if (mode == "prepared-first") await send(a, need);
        if (mode != "legacy")
        {
            var get = await read(a, "receiveMap");
            var post = await read(b, "sendMap");
            check(get.GetProperty("hash").GetString() == target.Hash && post.GetProperty("set").GetInt32() == 20);
            string download = get.GetProperty("ticket").GetString()!, upload = post.GetProperty("ticket").GetString()!;
            check(download != upload && (await transfer(upload)).StatusCode == HttpStatusCode.Forbidden);
            if (mode == "cancel")
            {
                await send(a, new { type = "cancelMap", round = 1, map = 31 });
                foreach (var peer in peers) await read(peer, "mapUnavailable");
                check((await transfer(download)).StatusCode == HttpStatusCode.Forbidden);
            }
            else
            {
                string path = Path.Combine(scratch.FullName, mode + ".osz");
                int progress = 0;
                var posted = transport.Transfer(upload, target, (stream, _) => stream.Write(bytes), null, _ => { }, token);
                var received = transport.Transfer(download, target, null, path, p => progress = p, token);
                await Task.WhenAll(posted, received);
                check(progress == 100 && DuelMapFiles.Matches(path, target, out _));
                using var archive = ZipFile.OpenRead(path);
                using var song = archive.GetEntry("song.mp3")!.Open();
                check(SHA256.HashData(song).SequenceEqual(SHA256.HashData(music)));
                check((await transfer(download)).StatusCode == HttpStatusCode.Forbidden);
                check((await transfer(upload, [1])).StatusCode == HttpStatusCode.Forbidden);
            }
        }
        await send(a, prepared);
        foreach (var peer in peers) await read(peer, "start");
        Console.WriteLine($"Room preparation: {mode} OK");
    }
    await app.StopAsync(token);
}
finally
{
    scratch.Delete(true);
}

static void check(bool valid, [System.Runtime.CompilerServices.CallerLineNumber] int line = 0)
{
    if (!valid) throw new InvalidDataException($"Map check failed at line {line}");
}
