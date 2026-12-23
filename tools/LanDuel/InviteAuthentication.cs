// Optional public-invite OAuth exchange. No tokens in log messages, command lines, query strings or databases.
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

internal static class InviteAuthentication
{
    private const string redirect = "http://127.0.0.1:43841/oauth/callback";

    public static void Attach(WebApplication app, string invitation, Func<string, bool> waitingRoom)
    {
        using var config = JsonDocument.Parse(Console.ReadLine() ?? "{}");
        string client = config.RootElement.GetProperty("client").GetString()!;
        string secret = config.RootElement.GetProperty("secret").GetString()!;
        if (!int.TryParse(client, out int id) || id < 1 || string.IsNullOrWhiteSpace(secret))
            throw new InvalidDataException("请重新配置本机应用。");

        var tickets = new Dictionary<string, long>(StringComparer.Ordinal);
        var issued = new Queue<long>();
        var api = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false })
        {
            Timeout = TimeSpan.FromSeconds(25)
        };
        api.DefaultRequestHeaders.Accept.ParseAdd("application/json");
        api.DefaultRequestHeaders.UserAgent.ParseAdd("PrivateDuel/0.2");
        app.Lifetime.ApplicationStopped.Register(api.Dispose);
        app.MapPost("/duel/v2/auth/{action}", async (HttpContext context, string action) =>
        {
            context.Response.Headers.CacheControl = "no-store";
            context.Response.Headers.Pragma = "no-cache";
            context.Response.Headers["X-Content-Type-Options"] = "nosniff";
            if (action is not ("begin" or "exchange") || context.Connection.RemoteIpAddress is not { } ip || !IPAddress.IsLoopback(ip)
                || context.Request.Headers.ContainsKey("Origin") || !context.Request.HasJsonContentType()
                || context.Request.ContentLength is not (>= 1 and <= 8192))
                return Results.StatusCode(403);
            try
            {
                using var body = await JsonDocument.ParseAsync(context.Request.Body, new JsonDocumentOptions { MaxDepth = 3 }, context.RequestAborted);
                var root = body.RootElement;
                string invite = root.GetProperty("invite").GetString() ?? "";
                if (!LocalRoomHost.EqualsKey(invitation, invite) && !waitingRoom(invite))
                    return Results.StatusCode(403);
                lock (tickets)
                {
                    long now = Environment.TickCount64;
                    foreach (var key in tickets.Where(kv => kv.Value < now).Select(kv => kv.Key).ToArray()) tickets.Remove(key);
                    if (action == "begin")
                    {
                        while (issued.TryPeek(out long first) && now - first >= 60000) issued.Dequeue();
                        if (tickets.Count >= 16 || issued.Count >= 10) return Results.StatusCode(429);
                        issued.Enqueue(now);
                        string ticket = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));
                        tickets[ticket] = now + 270000;
                        return Results.Json(new { client, ticket });
                    }
                    string cookie = root.GetProperty("ticket").GetString() ?? "";
                    if (!tickets.Remove(cookie)) return Results.StatusCode(403);
                }
                string code = root.GetProperty("code").GetString() ?? "";
                if (code.Length is < 12 or > 6000 || code.Any(char.IsControl)) return Results.BadRequest();
                using var content = new FormUrlEncodedContent(new Dictionary<string, string>
                {
                    ["client_id"] = client, ["client_secret"] = secret, ["grant_type"] = "authorization_code",
                    ["redirect_uri"] = redirect, ["code"] = code
                });
                using var result = await api.PostAsync("https://osu.ppy.sh/oauth/token", content, context.RequestAborted);
                if (!result.IsSuccessStatusCode) return Results.StatusCode(result.StatusCode == HttpStatusCode.TooManyRequests ? 429 : 400);
                using var grant = JsonDocument.Parse(await result.Content.ReadAsByteArrayAsync(context.RequestAborted));
                string? token = grant.RootElement.GetProperty("access_token").GetString();
                int ttl = grant.RootElement.GetProperty("expires_in").GetInt32();
                if (string.IsNullOrEmpty(token) || ttl < 60) return Results.StatusCode(502);
                // Forward only the user's own short-lived grant. Deliberately discard refresh_token.
                return Results.Json(new { access_token = token, expires_in = Math.Min(86400, ttl) });
            }
            catch (Exception e) when (e is JsonException or KeyNotFoundException or InvalidOperationException)
            {
                return Results.BadRequest();
            }
            catch (Exception)
            {
                return Results.StatusCode(502);
            }
        });
    }
}
