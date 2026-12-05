using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

namespace AstroHybrid.App.Avalonia.Services;

public enum DeckNavAction
{
    Up,
    Down,
    Left,
    Right,
    Confirm,
    Back,
    PrevTab,
    NextTab,
    Update,
}

/// <summary>
/// Lightweight Linux /dev/input/js* gamepad reader for Steam Deck Gaming Mode.
/// Uses the kernel's 8-byte js_event stream directly (no native SDL dependency),
/// supporting both Steam Input virtual Xbox 360 pads and Steam Deck Neptune controls.
/// </summary>
public sealed class LinuxGamepad : IDisposable
{
    private const byte JsEventButton = 0x01;
    private const byte JsEventAxis = 0x02;
    private const byte JsEventInit = 0x80;
    private const short AxisThreshold = 16000;
    private const short AxisRelease = 8000;

    private readonly CancellationTokenSource _cts = new();
    private readonly Task _loop;

    public event Action<DeckNavAction>? Action;

    public LinuxGamepad()
    {
        _loop = Task.Run(() => RunAsync(_cts.Token));
    }

    private async Task RunAsync(CancellationToken ct)
    {
        while (!ct.IsCancellationRequested)
        {
            var device = FindJoystickDevice();
            if (device is null)
            {
                try { await Task.Delay(1000, ct); } catch (OperationCanceledException) { break; }
                continue;
            }

            try
            {
                await ReadDeviceAsync(device, ct);
            }
            catch (OperationCanceledException)
            {
                break;
            }
            catch
            {
                // Controller disconnected; wait briefly and scan again.
                try { await Task.Delay(500, ct); } catch (OperationCanceledException) { break; }
            }
        }
    }

    private static string? FindJoystickDevice()
    {
        for (int i = 0; i < 4; i++)
        {
            var path = $"/dev/input/js{i}";
            if (File.Exists(path))
            {
                return path;
            }
        }
        return null;
    }

    private async Task ReadDeviceAsync(string path, CancellationToken ct)
    {
        await using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite, 64, useAsync: true);
        var buf = new byte[8];
        int lastX = 0;
        int lastY = 0;

        while (!ct.IsCancellationRequested)
        {
            int got = 0;
            while (got < 8)
            {
                int n = await stream.ReadAsync(buf.AsMemory(got, 8 - got), ct);
                if (n <= 0)
                {
                    return;
                }
                got += n;
            }

            short value = BitConverter.ToInt16(buf, 4);
            byte type = buf[6];
            byte number = buf[7];

            if ((type & JsEventInit) != 0)
            {
                continue;
            }

            byte kind = (byte)(type & ~JsEventInit);
            if (kind == JsEventButton && value == 1)
            {
                DeckNavAction? act = number switch
                {
                    0 => DeckNavAction.Confirm, // A / Cross
                    1 => DeckNavAction.Back,    // B / Circle
                    3 => DeckNavAction.Update,  // Y / Triangle
                    4 => DeckNavAction.PrevTab, // LB / L1
                    5 => DeckNavAction.NextTab, // RB / R1
                    _ => null,
                };
                if (act is { } a)
                {
                    Action?.Invoke(a);
                }
            }
            else if (kind == JsEventAxis)
            {
                // Axis 0 / 6: Left Stick X / D-pad X
                if (number is 0 or 6)
                {
                    int dir = value > AxisThreshold ? 1 : value < -AxisThreshold ? -1 :
                              Math.Abs((int)value) < AxisRelease ? 0 : lastX;
                    if (dir != lastX)
                    {
                        lastX = dir;
                        if (dir < 0) Action?.Invoke(DeckNavAction.Left);
                        else if (dir > 0) Action?.Invoke(DeckNavAction.Right);
                    }
                }
                // Axis 1 / 7: Left Stick Y / D-pad Y
                else if (number is 1 or 7)
                {
                    int dir = value > AxisThreshold ? 1 : value < -AxisThreshold ? -1 :
                              Math.Abs((int)value) < AxisRelease ? 0 : lastY;
                    if (dir != lastY)
                    {
                        lastY = dir;
                        if (dir < 0) Action?.Invoke(DeckNavAction.Up);
                        else if (dir > 0) Action?.Invoke(DeckNavAction.Down);
                    }
                }
            }
        }
    }

    public void Dispose()
    {
        _cts.Cancel();
        try { _loop.Wait(200); } catch { }
        _cts.Dispose();
    }
}
