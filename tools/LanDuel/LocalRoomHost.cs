using System.IO.Pipes;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

// This channel is separate from the public origin and only accessible to the hosting Windows user.
// The game uses the owner key over loopback. In contrast, a shared invite contains a single room key.
internal static class LocalRoomHost
{
    internal static readonly string OwnerKey = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(16));

    internal static bool EqualsKey(string expected, string input) =>
        CryptographicOperations.FixedTimeEquals(Encoding.UTF8.GetBytes(expected), Encoding.UTF8.GetBytes(input));

    internal static async Task Listen(bool internet, string bind, CancellationToken stop)
    {
        if (!OperatingSystem.IsWindows()) return;
        // Advertise the pipe as soon as the port is bound, including while a manual tunnel starts.
        Task<string?> route = internet ? Task.Run(() => Console.ReadLine()) : Task.FromResult<string?>(bind);
        while (!stop.IsCancellationRequested)
        {
            try
            {
                using var pipe = new NamedPipeServerStream("PrivateDuel.Room.v2.43843", PipeDirection.InOut, 1,
                    PipeTransmissionMode.Byte, PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
                await pipe.WaitForConnectionAsync(stop);
                string? address = await route.WaitAsync(stop);
                if (string.IsNullOrEmpty(address)) return;
                var data = Encoding.UTF8.GetBytes(JsonSerializer.Serialize(new { address, key = OwnerKey }) + "\n");
                using var timeout = CancellationTokenSource.CreateLinkedTokenSource(stop);
                timeout.CancelAfter(2000);
                await pipe.WriteAsync(data, timeout.Token);
                // Wait for the local reader before the server drops the pipe.
                await pipe.ReadExactlyAsync(new byte[1], timeout.Token);
            }
            catch (OperationCanceledException) { }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                await Task.Delay(250, stop);
            }
        }
    }
}
