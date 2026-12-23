using System.Collections.Concurrent;
using System.IO.Pipelines;
using System.Net;
using System.Security.Cryptography;
using Microsoft.AspNetCore.Http.Features;

// Only two single-use capabilities issued over an already paired socket can reach a pipe.
// No filename, public download URL, disk cache, or access to the host's beatmap library.
internal sealed class MapRelay
{
    private const long limit = 64L * 1024 * 1024;
    private static readonly ConcurrentDictionary<string, MapRelay> tickets = new(StringComparer.Ordinal);
    private readonly CancellationTokenSource deadline = new(TimeSpan.FromMinutes(2));
    private readonly Pipe pipe = new(new PipeOptions(pauseWriterThreshold: 262144, resumeWriterThreshold: 131072));
    private readonly TaskCompletionSource<long> length = new(TaskCreationOptions.RunContinuationsAsynchronously);
    public string Upload { get; } = Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
    public string Download { get; } = Convert.ToHexString(RandomNumberGenerator.GetBytes(32));

    public MapRelay()
    {
        tickets[Upload] = tickets[Download] = this;
        deadline.Token.Register(() =>
        {
            tickets.TryRemove(Upload, out _);
            tickets.TryRemove(Download, out _);
        });
    }

    public void Stop() => deadline.Cancel();

    public static void Attach(WebApplication app, Func<IPAddress, bool> allowed)
    {
        app.MapMethods("/duel/v2/map", ["POST", "GET"], async (HttpContext ctx) =>
        {
            bool upload = HttpMethods.IsPost(ctx.Request.Method);
            string auth = ctx.Request.Headers.Authorization.ToString();
            ctx.Response.Headers.CacheControl = "no-store";
            if (ctx.Connection.RemoteIpAddress is not { } ip || !allowed(ip) || ctx.Request.Headers.ContainsKey("Origin") ||
                auth.Length != 71 || !auth.StartsWith("Bearer ", StringComparison.Ordinal) ||
                !tickets.TryGetValue(auth[7..], out var relay) || relay.deadline.IsCancellationRequested ||
                upload != (relay.Upload == auth[7..]) || !tickets.TryRemove(auth[7..], out _))
            {
                ctx.Response.StatusCode = 403;
                return;
            }

            using var cancel = CancellationTokenSource.CreateLinkedTokenSource(relay.deadline.Token, ctx.RequestAborted);
            var token = cancel.Token;
            try
            {
                if (upload)
                {
                    // A tunnel may re-frame a fixed-length body as a chunked request.
                    long size = ctx.Request.ContentLength ?? (long.TryParse(ctx.Request.Headers["X-Duel-Length"], out var sent) ? sent : 0);
                    if (size is <= 0 or > limit ||
                        ctx.Request.ContentType != "application/octet-stream" || ctx.Request.Headers.ContainsKey("Content-Encoding") ||
                        ctx.Features.Get<IHttpMaxRequestBodySizeFeature>() is not { IsReadOnly: false } feature)
                    {
                        ctx.Response.StatusCode = 413;
                        relay.Stop();
                        return;
                    }
                    feature.MaxRequestBodySize = ctx.Request.ContentLength ?? (limit + 1048576);
                    relay.length.SetResult(size);
                    var buffer = new byte[65536];
                    while (size > 0)
                    {
                        int count = await ctx.Request.Body.ReadAsync(buffer.AsMemory(0, (int)Math.Min(size, buffer.Length)), token);
                        if (count == 0) throw new EndOfStreamException();
                        size -= count;
                        var result = await relay.pipe.Writer.WriteAsync(buffer.AsMemory(0, count), token);
                        if (result.IsCompleted || result.IsCanceled) throw new OperationCanceledException();
                    }
                    ctx.Response.StatusCode = 204;
                }
                else
                {
                    ctx.Response.ContentType = "application/octet-stream";
                    ctx.Response.ContentLength = await relay.length.Task.WaitAsync(token);
                    ctx.Response.Headers["X-Duel-Length"] = ctx.Response.ContentLength.Value.ToString(System.Globalization.CultureInfo.InvariantCulture);
                    await relay.pipe.Reader.CopyToAsync(ctx.Response.Body, token);
                }
            }
            catch (Exception e) when (e is IOException or OperationCanceledException or InvalidOperationException)
            {
                relay.Stop();
                if (!ctx.Response.HasStarted) ctx.Response.StatusCode = 410;
                else ctx.Abort();
            }
            finally
            {
                if (upload) await relay.pipe.Writer.CompleteAsync();
                else await relay.pipe.Reader.CompleteAsync();
            }
        });
    }
}
