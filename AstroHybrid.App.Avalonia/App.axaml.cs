using System;
using System.Linq;
using Avalonia;
using Avalonia.Controls.ApplicationLifetimes;
using Avalonia.Markup.Xaml;
using AstroHybrid.App.Avalonia.Services;

namespace AstroHybrid.App.Avalonia;

public partial class App : Application
{
    public override void Initialize() => AvaloniaXamlLoader.Load(this);

    public override void OnFrameworkInitializationCompleted()
    {
        if (ApplicationLifetime is IClassicDesktopStyleApplicationLifetime desktop)
        {
            var args = desktop.Args ?? Array.Empty<string>();
            bool forceDesktop = args.Contains("--desktop", StringComparer.OrdinalIgnoreCase);
            bool forceDeckHome = args.Contains("--deck-home", StringComparer.OrdinalIgnoreCase);
            bool inGamingMode = !string.IsNullOrEmpty(Environment.GetEnvironmentVariable("GAMESCOPE_WAYLAND_DISPLAY")) ||
                                Environment.GetEnvironmentVariable("STEAM_GAMEPADUI") == "1" ||
                                AppSettingsStore.IsSteamDeck();

            desktop.MainWindow = (!forceDesktop && (forceDeckHome || inGamingMode))
                ? new DeckHomeWindow()
                : new MainWindow();
        }

        base.OnFrameworkInitializationCompleted();
    }
}
