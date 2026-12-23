// Private Duel. An invited internet session has a loopback-only origin.
using System.Diagnostics;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Net.WebSockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Threading.Channels;

Console.OutputEncoding = Encoding.UTF8;
const int port = 43843;
bool internet = Environment.GetEnvironmentVariable("DUEL_LOOPBACK") == "1";
string? sessionKey = Environment.GetEnvironmentVariable("DUEL_PUBLIC_CODE");
if (internet && (sessionKey is not { Length: 16 } || !sessionKey.All(Uri.IsHexDigit)))
    return 1;
var addresses = NetworkInterface.GetAllNetworkInterfaces()
    .Where(n => n.OperationalStatus == OperationalStatus.Up && n.NetworkInterfaceType != NetworkInterfaceType.Loopback)
    .SelectMany(n => n.GetIPProperties().UnicastAddresses.Select(u => new { Name = n.Name, u.Address }))
    .Where(a => Private(a.Address) && (a.Address.GetAddressBytes()[0] != 100 || a.Name.Contains("Tailscale", StringComparison.OrdinalIgnoreCase)))
    .DistinctBy(a => a.Address).ToArray();
if (!internet && addresses.Length == 0)
{
    Console.Error.WriteLine("没有可用的局域网 IPv4 地址，请检查网络连接。");
    return 1;
}
int choice = 1;
if (!internet && addresses.Length > 1)
{
    for (int i = 0; i < addresses.Length; i++)
        Console.WriteLine($"{i + 1}    {addresses[i].Name}    {addresses[i].Address}");
    Console.Write("请选择对方能访问的网卡编号  ");
    if (!int.TryParse(Console.ReadLine(), out choice) || choice < 1 || choice > addresses.Length) return 1;
}

var bind = internet ? IPAddress.Loopback : addresses[choice - 1].Address;
string code = internet ? sessionKey! : RandomNumberGenerator.GetInt32(10000000, 100000000).ToString();
var lobby = new Lobby();
using var capacity = new SemaphoreSlim(12);
var builder = WebApplication.CreateSlimBuilder();
builder.Logging.ClearProviders();
builder.WebHost.ConfigureKestrel(s =>
{
    s.AddServerHeader = false;
    s.Limits.MaxConcurrentConnections = 24;
    s.Limits.MaxConcurrentUpgradedConnections = 12;
    s.Limits.MaxRequestBodySize = internet ? 8192 : 0;
    s.Limits.RequestHeadersTimeout = TimeSpan.FromSeconds(10);
    s.Listen(IPAddress.Loopback, port);
    if (!internet) s.Listen(bind, port);
});
await using var app = builder.Build();
MapRelay.Attach(app, ip => IPAddress.IsLoopback(ip) || (!internet && Private(ip)));
if (internet && Environment.GetEnvironmentVariable("DUEL_APP_CONFIG") == "1")
    InviteAuthentication.Attach(app, code, lobby.Accepts);
app.UseWebSockets(new WebSocketOptions { KeepAliveInterval = TimeSpan.FromSeconds(10), KeepAliveTimeout = TimeSpan.FromSeconds(20) });
app.MapGet("/duel/v2", async (HttpContext context) =>
{
    var ip = context.Connection.RemoteIpAddress;
    if (ip == null || (!IPAddress.IsLoopback(ip) && (internet || !Private(ip))) || !context.WebSockets.IsWebSocketRequest ||
        context.Request.Headers.ContainsKey("Origin") || !capacity.Wait(0))
    {
        context.Response.StatusCode = 403;
        return;
    }
    try
    {
        using var socket = await context.WebSockets.AcceptWebSocketAsync();
        await new Peer(socket, lobby).Run(code, context.RequestAborted);
    }
    finally
    {
        capacity.Release();
    }
});
app.Lifetime.ApplicationStarted.Register(() =>
{
    // The public launcher supplies its route only after the local origin has started.
    _ = Task.Run(() => LocalRoomHost.Listen(internet, bind.ToString(), app.Lifetime.ApplicationStopping));
    if (internet)
    {
        Console.WriteLine("DUEL_LOOPBACK_READY");
        return;
    }
    Console.WriteLine("Private Duel   ·   局域网服务已就绪\n打开真人匹配 → 创建房间 → 复制房间码，发给同一网络的朋友。");
    Console.WriteLine($"\n旧版手动匹配    房主地址留空    客人地址 {bind}    匹配码 {code}\n");
    Console.WriteLine($"限可信局域网使用，TCP {port}。请勿转发公网。关窗或按 Ctrl+C 可停服。");
});
await app.RunAsync();
return 0;

static bool Private(IPAddress a)
{
    if (a.AddressFamily != AddressFamily.InterNetwork) return false;
    byte[] b = a.GetAddressBytes();
    return b[0] == 10 || b[0] == 172 && b[1] is >= 16 and <= 31 || b[0] == 192 && b[1] == 168 ||
           b[0] == 100 && b[1] is >= 64 and <= 127;
}

sealed class Peer(WebSocket socket, Lobby lobby)
{
    private readonly Channel<object> outbound = Channel.CreateBounded<object>(96);
    public string Name { get; private set; } = "";
    // Optional display-only ID. Match state and permissions never depend on the claimed profile.
    public int ProfileId { get; private set; }
    public int Keys { get; private set; }
    public string Mod { get; private set; } = "";
    public Dictionary<int, string> Pool { get; private set; } = [];
    public int[] Opening { get; private set; } = [];
    public bool SupportsDownload { get; private set; }
    public bool SupportsChat { get; private set; }
    public bool SupportsTransfer { get; private set; }
    public readonly HashSet<int> DownloadOnly = [];
    public bool NeedsVersionCheck => Pool.Values.Any(hash => hash.Length == 0);
    public string? RoomKey;
    public Match? Room;
    public int Seat;
    public bool Closed;
    public readonly Dictionary<int, int> Sets = [];

    public void Send(object value)
    {
        if (!outbound.Writer.TryWrite(value)) socket.Abort();
    }

    private async Task WriteLoop(CancellationToken token)
    {
        try
        {
            await foreach (object payload in outbound.Reader.ReadAllAsync(token))
                await socket.SendAsync(JsonSerializer.SerializeToUtf8Bytes(payload).AsMemory(), WebSocketMessageType.Text, true, token);
        }
        catch (Exception) { socket.Abort(); }
    }

    private async Task<JsonElement> Read(int limit, int seconds, CancellationToken token)
    {
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
        deadline.CancelAfter(TimeSpan.FromSeconds(seconds));
        using var data = new MemoryStream();
        var buf = new byte[8192];
        for (;;)
        {
            var r = await socket.ReceiveAsync(buf.AsMemory(), deadline.Token);
            if (r.MessageType != WebSocketMessageType.Text || data.Length + r.Count > limit) throw new InvalidDataException();
            data.Write(buf, 0, r.Count);
            if (r.EndOfMessage) break;
        }
        return JsonSerializer.Deserialize<JsonElement>(data.ToArray(), new JsonSerializerOptions { MaxDepth = 8 });
    }

    public async Task Run(string code, CancellationToken token)
    {
        Task writer = WriteLoop(token);
        try
        {
            var hello = await Read(512, 8, token);
            var mode = hello.TryGetProperty("mode", out var field) ? field.GetString() : "queue";
            string pass = hello.GetProperty("code").GetString()?.ToLowerInvariant() ?? "";
            bool accepted = mode switch
            {
                "create" => LocalRoomHost.EqualsKey(LocalRoomHost.OwnerKey, pass),
                "room" => lobby.Accepts(pass),
                "queue" => LocalRoomHost.EqualsKey(code, pass),
                _ => false,
            };
            if (hello.GetProperty("type").GetString() != "hello" || !accepted)
            {
                await Task.Delay(900, token);
                Send(new { type = "error", reason = mode == "room" ? "房间已关闭或不存在" : "匹配码不正确" });
                return;
            }
            Name = hello.GetProperty("name").GetString()?.Trim() ?? "";
            if (Name.Length is < 1 or > 20 || Name.Any(char.IsControl)) throw new InvalidDataException();
            if (hello.TryGetProperty("profile", out var profile))
            {
                if (profile.ValueKind != JsonValueKind.Number || !profile.TryGetInt32(out int id) || id <= 1)
                    throw new InvalidDataException();
                ProfileId = id;
            }
            Keys = hello.GetProperty("keys").GetInt32();
            Mod = hello.GetProperty("mod").GetString() ?? "";
            if (Keys is < 1 or > 10 || Mod is not ("NM" or "MR" or "HD" or "HT" or "DT")) throw new InvalidDataException();
            if (Mod == "MR") Mod = "NM"; // Mirror is a personal lane preference.
            SupportsDownload = hello.TryGetProperty("deferredMaps", out var capability) && capability.ValueKind == JsonValueKind.True;
            SupportsChat = hello.TryGetProperty("roomChat", out var chat) && chat.ValueKind == JsonValueKind.True;
            SupportsTransfer = hello.TryGetProperty("mapRelay", out var relay) && relay.ValueKind == JsonValueKind.True;
            Send(new { type = "ok", customHand = true, deferredMaps = true });
            var join = await Read(16384, 40, token);
            var maps = join.GetProperty("maps");
            if (join.GetProperty("type").GetString() != "join" || maps.GetArrayLength() is < 10 or > 50)
                throw new InvalidDataException();
            foreach (var pair in maps.EnumerateArray())
            {
                int id = pair[0].GetInt32();
                var hash = pair[1].GetString();
                int set = pair[2].GetInt32();
                bool deferred = SupportsDownload && hash == "" && set >= 0;
                if (id < 1 || hash == null || (!deferred && (set < 1 || hash.Length != 32 || !hash.All(Uri.IsHexDigit))) ||
                    !Pool.TryAdd(id, hash.ToLowerInvariant()))
                    throw new InvalidDataException();
                Sets.Add(id, set);
                if (deferred || pair.GetArrayLength() > 3 && pair[3].ValueKind == JsonValueKind.True)
                    DownloadOnly.Add(id);
            }
            if (join.TryGetProperty("opening", out var hand))
            {
                if (hand.ValueKind != JsonValueKind.Array || hand.GetArrayLength() > 5) throw new InvalidDataException();
                Opening = hand.EnumerateArray().Select(id => id.GetInt32()).ToArray();
                if (Opening.Distinct().Count() != Opening.Length || !Opening.All(Pool.ContainsKey))
                    throw new InvalidDataException();
            }
            if (DownloadOnly.Except(Opening).Any() || Pool.Count - DownloadOnly.Count < 10) throw new InvalidDataException();
            if (!lobby.Join(this, mode!, pass)) return;
            var tick = Stopwatch.StartNew();
            int calls = 0;
            for (;;)
            {
                var msg = await Read(8192, 600, token);
                if (tick.ElapsedMilliseconds >= 1000) { calls = 0; tick.Restart(); }
                if (++calls > 25) throw new InvalidDataException();
                if (!lobby.Handle(this, msg)) break;
            }
        }
        catch (Exception e) when (e is OperationCanceledException or WebSocketException or IOException) { }
        catch (Exception)
        {
            Send(new { type = "error", reason = "联机数据无效或回合不一致，请重新匹配" });
        }
        finally
        {
            lobby.Leave(this);
            outbound.Writer.TryComplete();
            await writer;
            if (socket.State is WebSocketState.Open or WebSocketState.CloseReceived)
            {
                using var timeout = new CancellationTokenSource(1500);
                try { await socket.CloseOutputAsync(WebSocketCloseStatus.NormalClosure, "", timeout.Token); }
                catch (Exception) { socket.Abort(); }
            }
        }
    }
}

// One short critical section serialises all room transitions. No network I/O inside it.
sealed class Lobby
{
    private readonly List<Peer> waiting = [];
    private readonly object gate = new();
    private Peer? findHost(string key) => waiting.FirstOrDefault(p =>
        p.RoomKey != null && LocalRoomHost.EqualsKey(p.RoomKey, key));

    public bool Accepts(string key)
    {
        lock (gate) return key.Length == 16 && findHost(key) != null;
    }

    public bool Join(Peer peer, string mode, string pass)
    {
        lock (gate)
        {
            if (mode == "create")
            {
                string key;
                do key = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(8));
                while (findHost(key) != null);
                peer.RoomKey = key;
                waiting.Add(peer);
                peer.Send(new { type = "created", invite = key });
                return true;
            }
            // Re-check and claim under one lock. A second joiner must never fall back to the queue.
            var first = mode == "room" ? findHost(pass) :
                waiting.FirstOrDefault(p => p.RoomKey == null && p.Keys == peer.Keys && p.Mod == peer.Mod);
            if (mode == "room" && first == null)
            {
                peer.Send(new { type = "error", reason = "房间已关闭或不存在" });
                return false;
            }
            if (first == null)
            {
                waiting.Add(peer);
                Console.WriteLine($"排队人数  {waiting.Count(p => p.RoomKey == null)}");
                return true;
            }
            if (first.Keys != peer.Keys || first.Mod != peer.Mod)
            {
                peer.Send(new { type = "error", reason = "房间键数或 Mod 不一致", keys = first.Keys, mod = first.Mod });
                return false;
            }
            if (first.NeedsVersionCheck && !peer.SupportsDownload || peer.NeedsVersionCheck && !first.SupportsDownload)
            {
                peer.Send(new { type = "error", reason = "待下载牌需要双方更新客户端" });
                return false;
            }
            waiting.Remove(first);
            first.RoomKey = null;
            var room = new Match([first, peer]);
            first.Room = peer.Room = room;
            first.Seat = 0;
            peer.Seat = 1;
            bool roomChat = peer.SupportsChat && first.SupportsChat;
            bool mapRelay = peer.SupportsTransfer && first.SupportsTransfer;
            first.Send(new { type = "paired", opponent = peer.Name, profile = peer.ProfileId, maps = first.Pool.Keys.ToArray(), roomChat, mapRelay });
            peer.Send(new { type = "paired", opponent = first.Name, profile = first.ProfileId, maps = peer.Pool.Keys.ToArray(), roomChat, mapRelay });
            Console.WriteLine($"已配对，两侧牌库分别为 {first.Pool.Count} 和 {peer.Pool.Count} 张。");
            return true;
        }
    }

    public bool Handle(Peer peer, JsonElement msg)
    {
        lock (gate)
        {
            string type = msg.GetProperty("type").GetString() ?? "";
            if (type == "leave" || peer.Closed) return false;
            if (type == "ping") return true;
            if (peer.Room == null) throw new InvalidDataException();
            peer.Room.Apply(peer.Seat, type, msg);
            return true;
        }
    }

    public void Leave(Peer peer)
    {
        lock (gate)
        {
            waiting.Remove(peer);
            peer.Closed = true;
            peer.Room?.Left(peer.Seat);
        }
    }
}

sealed class Match(Peer[] players)
{
    private enum Phase { Loading, Discard, Ready, Pick, AwaitMap, Playing, Results, Done }
    private Phase phase;
    private readonly int[] life = [1000000, 1000000];
    private readonly int[] wins = [0, 0];
    private readonly bool[] received = [false, false];
    private readonly Dictionary<Guid, int>[] hands = [new(), new()];
    private readonly Queue<int>[] decks = [new(), new()];
    private readonly JsonElement?[] results = new JsonElement?[2];
    private int active = Random.Shared.Next(2);
    private int round = 1;
    private int map;
    private readonly (int Set, string Hash)[] versions = new (int, string)[2];
    private readonly bool[] missing = new bool[2];
    private MapRelay? transfer;
    private bool transferUsed;

    // Called only with the lobby lock held. A request never chooses a file or its provider.
    private void OfferMap(int sender)
    {
        int recipient = 1 - sender;
        if (transferUsed || !received[sender] || !missing[recipient] || received[recipient] || players.Any(p => !p.SupportsTransfer)) return;
        transferUsed = true;
        transfer = new MapRelay();
        var (set, hash) = versions[sender];
        players[sender].Send(new { type = "sendMap", round, map, set, hash, ticket = transfer.Upload });
        players[recipient].Send(new { type = "receiveMap", round, map, set, hash, ticket = transfer.Download });
    }

    private void EndTransfer()
    {
        transfer?.Stop();
        transfer = null;
    }
    private int winner = -1;
    private readonly Queue<long>[] recentMessages = [new(), new()];

    // A message belongs to the connected seat and match, independent of game rounds.
    // A client cannot choose a sender, room or recipient. Do not log message contents.
    private void Chat(int seat, JsonElement msg)
    {
        if (phase == Phase.Loading || players.Any(p => p.Closed || !p.SupportsChat) ||
            !msg.TryGetProperty("text", out var field) || field.ValueKind != JsonValueKind.String) return;
        string text = field.GetString()?.Trim() ?? "";
        if (text.Length is < 1 or > 200 || text.Any(c => char.IsControl(c) || c is '\u2028' or '\u2029')) return;
        var recent = recentMessages[seat];
        long now = Environment.TickCount64;
        while (recent.TryPeek(out long t) && now - t >= 3000) recent.Dequeue();
        if (recent.Count >= 4)
        {
            players[seat].Send(new { type = "chatSlow" });
            return;
        }
        recent.Enqueue(now);
        for (int j = 0; j < players.Length; j++)
            players[j].Send(new { type = "chat", own = j == seat, text });
    }

    public void Left(int who)
    {
        EndTransfer();
        if (phase == Phase.Done) return;
        phase = Phase.Done;
        players[1 - who].Send(new { type = "error", reason = "对手离开或连接中断，已结束本局" });
    }

    private void Deal(int i)
    {
        // Even a fully specified opening hand needs a shuffled remainder before the mulligan.
        int[] rest = players[i].Pool.Keys.Except(players[i].Opening).ToArray();
        Random.Shared.Shuffle(rest);
        foreach (int id in players[i].Opening.Concat(rest)) decks[i].Enqueue(id);
        for (int j = 0; j < 5; ++j) Draw(i);
    }

    private void Draw(int i)
    {
        var deck = decks[i];
        if (deck.Count == 0)
        {
            int[] fresh = players[i].Pool.Keys.Where(id => id != map && !hands[i].ContainsValue(id) &&
                !players[i].DownloadOnly.Contains(id)).ToArray();
            Random.Shared.Shuffle(fresh);
            foreach (int id in fresh) deck.Enqueue(id);
        }
        hands[i].Add(Guid.NewGuid(), deck.Dequeue());
    }

    private void Both(string type)
    {
        for (int i = 0; i < 2; i++)
            players[i].Send(new
            {
                type, round, own = i == active,
                hand = hands[i].Select(c => new { key = c.Key, map = c.Value }).ToArray(),
                hidden = hands[1 - i].Keys.ToArray()
            });
    }

    private bool Barrier(int i)
    {
        if (received[i]) throw new InvalidDataException();
        received[i] = true;
        if (!received[1 - i]) return false;
        Array.Clear(received);
        return true;
    }

    private static int Stat(JsonElement msg, string key, int max)
    {
        int val = msg.GetProperty(key).GetInt32();
        if (val < 0 || val > max) throw new InvalidDataException();
        return val;
    }

    public void Apply(int i, string type, JsonElement msg)
    {
        if (type == "chat")
        {
            Chat(i, msg);
            return;
        }
        if (phase == Phase.Done) return;
        if (type is "needMap" or "cancelMap")
        {
            // Late cancellations can race with a manual import or the next round.
            if (phase != Phase.AwaitMap || players.Any(p => !p.SupportsTransfer) ||
                msg.GetProperty("round").GetInt32() != round || msg.GetProperty("map").GetInt32() != map) return;
            if (type == "cancelMap")
            {
                if (transferUsed && transfer == null) return;
                EndTransfer();
                transferUsed = true;
                foreach (var peer in players) peer.Send(new { type = "mapUnavailable", round, map });
            }
            else if (!transferUsed && !received[i] && !missing[i])
            {
                missing[i] = true;
                if (missing[1 - i])
                {
                    // If one player fetches the map first, they can still supply it to the other.
                    foreach (var peer in players) peer.Send(new { type = "mapUnavailable", round, map });
                }
                else OfferMap(1 - i);
            }
            return;
        }
        if (phase != Phase.Loading && msg.GetProperty("round").GetInt32() != round) throw new InvalidDataException();
        switch (phase, type)
        {
            case (Phase.Loading, "loaded"):
                if (!Barrier(i)) break;
                Deal(0);
                Deal(1);
                phase = Phase.Discard;
                Both("deal");
                break;
            case (Phase.Discard, "discard"):
                if (received[i]) throw new InvalidDataException();
                foreach (var id in msg.GetProperty("keys").EnumerateArray())
                    if (!hands[i].Remove(id.GetGuid())) throw new InvalidDataException();
                if (!Barrier(i)) break;
                for (int j = 0; j < 2; j++)
                    while (hands[j].Count < 5) Draw(j);
                phase = Phase.Ready;
                Both("swapped");
                break;
            case (Phase.Ready, "ready"):
                if (!Barrier(i)) break;
                phase = Phase.Pick;
                Both("pick");
                break;
            case (Phase.Pick, "play"):
                Guid key = msg.GetProperty("key").GetGuid();
                if (active != i || !hands[i].Remove(key, out map)) throw new InvalidDataException();
                phase = Phase.AwaitMap;
                Array.Clear(missing);
                transferUsed = false;
                foreach (var peer in players) peer.Send(new { type = "reveal", key, map, round, set = players[i].Sets[map], hash = players[i].Pool[map] });
                break;
            case (Phase.AwaitMap, "prepared"):
                if (msg.GetProperty("map").GetInt32() != map) throw new InvalidDataException();
                bool checkVersion = players[active].Pool[map].Length == 0;
                if (checkVersion)
                {
                    string? hash = msg.GetProperty("hash").GetString();
                    int set = msg.GetProperty("set").GetInt32();
                    if (set <= 0 || hash is not { Length: 32 } || !hash.All(Uri.IsHexDigit) ||
                        players[active].Sets[map] > 0 && set != players[active].Sets[map])
                        throw new InvalidDataException();
                    versions[i] = (set, hash.ToLowerInvariant());
                }
                else versions[i] = (players[active].Sets[map], players[active].Pool[map]);
                missing[i] = false;
                if (!Barrier(i))
                {
                    OfferMap(i);
                    break;
                }
                EndTransfer();
                if (checkVersion && versions[0] != versions[1])
                {
                    foreach (var peer in players) peer.Send(new { type = "versionMismatch", map, round });
                    break;
                }
                phase = Phase.Playing;
                foreach (var peer in players) peer.Send(new { type = "start", map, round });
                break;
            case (Phase.Playing, "live"):
            case (Phase.Playing, "result"):
                if (results[i] != null || msg.GetProperty("map").GetInt32() != map) throw new InvalidDataException();
                int score = Stat(msg, "score", 1000000);
                int combo = Stat(msg, "combo", 1000000);
                int acc = Stat(msg, "acc", 1000000);
                if (type == "live")
                {
                    players[1 - i].Send(new { type, round, score, combo, acc });
                    break;
                }
                Stat(msg, "maxCombo", 1000000);
                foreach (string field in new[] { "stats", "maximum" })
                {
                    int count = 0;
                    foreach (var pair in msg.GetProperty(field).EnumerateObject())
                        if (++count > 64 || pair.Name.Length > 32 || pair.Value.GetInt32() is < 0 or > 1000000)
                            throw new InvalidDataException();
                }
                results[i] = msg;
                players[1 - i].Send(new { type = "live", round, score, combo, acc });
                if (results[0] != null && results[1] != null) Resolve();
                break;
            case (Phase.Results, "next"):
                if (!Barrier(i)) break;
                Array.Clear(results);
                active = 1 - active;
                if (++round >= 3) Draw(active);
                phase = Phase.Pick;
                Both("pick");
                break;
            default: throw new InvalidDataException();
        }
    }

    private void Resolve()
    {
        int diff = results[0]!.Value.GetProperty("score").GetInt32() - results[1]!.Value.GetProperty("score").GetInt32();
        int victor = diff > 0 ? 0 : 1;
        int loser = 1 - victor;
        double multiplier = (round + 1 + wins[victor]) * 0.5;
        if (diff != 0)
        {
            int damage = checked((int)Math.Ceiling(Math.Abs(diff) * multiplier) + 50000);
            life[loser] = Math.Max(life[loser] == 1000000 ? 1 : 0, life[loser] - damage);
            wins[victor]++;
            if (life[loser] == 0) winner = victor;
        }
        phase = winner >= 0 ? Phase.Done : Phase.Results;
        for (int i = 0; i < 2; i++)
            players[i].Send(new
            {
                type = "result", round, map, rival = results[1 - i], mine = life[i], other = life[1 - i],
                won = wins[i], lost = wins[1 - i], ended = winner >= 0, victory = winner == i
            });
        Console.WriteLine($"第 {round} 轮已结算   {life[0]} / {life[1]}");
    }
}
