using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Threading;
using AstroHybrid.App.Avalonia.Services;
using AstroHybrid.App.Models;
using AstroHybrid.App.Services;
using AstroHybrid.App.Services.Trophies;

namespace AstroHybrid.App.Avalonia;

/// <summary>
/// 16:10 (1280x800) Gamepad-first Steam Deck Gaming Mode Home Screen.
/// Navigable 100% by controller (D-pad / Left Stick / A / B / LB / RB) or keyboard,
/// with Play, Options (Deck profile, internal resolution, FPS cap, gyro, prompts, cheats),
/// Trophies, "What's New" + live Auto-Updater (update.sh + build/update.progress), and Quit.
/// </summary>
public sealed class DeckHomeWindow : Window
{
    private static readonly IBrush BgDark = new SolidColorBrush(Color.Parse("#0A1022"));
    private static readonly IBrush PanelBg = new SolidColorBrush(Color.Parse("#131D3A"));
    private static readonly IBrush CardBg = new SolidColorBrush(Color.Parse("#1A274D"));
    private static readonly IBrush Accent = new SolidColorBrush(Color.Parse("#38BDF8"));
    private static readonly IBrush AccentSoft = new SolidColorBrush(Color.Parse("#1E3A5F"));
    private static readonly IBrush SuccessBrush = new SolidColorBrush(Color.Parse("#34D399"));
    private static readonly IBrush WarnBrush = new SolidColorBrush(Color.Parse("#FBBF24"));
    private static readonly IBrush TextPrimary = new SolidColorBrush(Color.Parse("#F8FAFC"));
    private static readonly IBrush TextMuted = new SolidColorBrush(Color.Parse("#94A3B8"));

    private static readonly string[] ProfileKeys = { "balanced", "lcd40", "oled45", "battery", "quality" };
    private static readonly string[] ProfileLabels = { "Balanced (540p / 40)", "LCD 40 Hz (540p / 40)", "OLED 90 Hz (600p / 45)", "Battery (540p / 30)", "Quality (720p / 30)" };
    private static readonly string[] ResKeys = { "540p", "600p", "720p", "dynamic" };
    private static readonly int[] FpsValues = { 30, 40, 45, 60 };

    private enum NavItem { Play, Options, Trophies, Update, Desktop, Quit }
    private enum ActivePane { Home, Options, Trophies }

    private sealed record OptionRow(string Label, Func<string> GetValue, Action<int> Adjust);

    private readonly Backend _backend = new();
    private readonly UpdateService _updates = new();
    private readonly AppSettings _settings;
    private readonly LinuxGamepad _gamepad = new();

    private readonly List<(NavItem Item, Button Button)> _navButtons = new();
    private readonly List<OptionRow> _optionRows = new();
    private readonly List<Border> _optionBorders = new();
    private readonly List<TextBlock> _optionValueTexts = new();

    private ActivePane _pane = ActivePane.Home;
    private bool _focusOnRight;
    private int _navIndex;
    private int _optionIndex;
    private int _trophyScrollIndex;

    private string _deckProfile = "balanced";
    private string _deckRes = "540p";
    private UpdateInfo? _availableUpdate;
    private bool _updating;
    private TrophyLoadResult? _trophies;

    // UI Elements
    private readonly StackPanel _rightContainer = new() { Spacing = 14 };
    private readonly TextBlock _statusLabel = new() { Foreground = TextMuted, FontSize = 14 };
    private readonly TextBlock _updateBadge = new() { Foreground = WarnBrush, FontSize = 13, FontWeight = FontWeight.SemiBold, IsVisible = false };
    private readonly ProgressBar _updateBar = new() { Minimum = 0, Maximum = 100, Height = 10, IsVisible = false };
    private readonly TextBlock _updateMsg = new() { Foreground = TextPrimary, FontSize = 14, IsVisible = false };
    private readonly TextBlock _whatsNewTitle = new() { Text = "Quoi de neuf", FontSize = 22, FontWeight = FontWeight.Bold, Foreground = TextPrimary };
    private readonly TextBlock _whatsNewBody = new() { Text = "Vérification des mises à jour touyoo0/Astro-Deck…", FontSize = 15, Foreground = TextMuted, TextWrapping = TextWrapping.Wrap };
    private readonly TextBlock _summaryLine = new() { FontSize = 14, Foreground = Accent, TextWrapping = TextWrapping.Wrap };
    private Button? _updateNavButton;

    public DeckHomeWindow()
    {
        Title = "Astro-Deck";
        Width = 1280;
        Height = 800;
        Background = BgDark;
        WindowStartupLocation = WindowStartupLocation.CenterScreen;

        bool gamingMode = !string.IsNullOrEmpty(Environment.GetEnvironmentVariable("GAMESCOPE_WAYLAND_DISPLAY")) ||
                          Environment.GetEnvironmentVariable("STEAM_GAMEPADUI") == "1" ||
                          Environment.GetEnvironmentVariable("SteamDeck") == "1";
        if (gamingMode)
        {
            WindowState = WindowState.FullScreen;
            SystemDecorations = SystemDecorations.None;
        }

        _settings = _backend.LoadSettings();
        if (string.IsNullOrWhiteSpace(_settings.GamePath) && Directory.Exists(_backend.DefaultGamePath))
        {
            _settings.GamePath = _backend.DefaultGamePath;
        }
        LoadDeckEnvOverrides();
        BuildOptionsModel();
        Content = BuildLayout();

        KeyDown += OnKeyDown;
        Closed += (_, _) => _gamepad.Dispose();
        _gamepad.Action += action => Dispatcher.UIThread.Post(() => HandleNavAction(action));

        _backend.GameRunningChanged += running => Dispatcher.UIThread.Post(() =>
        {
            _statusLabel.Text = running ? "Astro Bot en cours d'exécution…" : "Prêt à jouer";
            if (!running)
            {
                Activate();
            }
        });

        RenderRightPane();
        UpdateFocusVisuals();
        _ = CheckForUpdatesAsync();
        _ = LoadTrophiesAsync();
    }

    private void LoadDeckEnvOverrides()
    {
        var envPath = Path.Combine(_backend.Root, "astro-deck.env");
        if (!File.Exists(envPath)) return;
        try
        {
            foreach (var raw in File.ReadAllLines(envPath))
            {
                var line = raw.Trim();
                if (line.Length == 0 || line.StartsWith('#')) continue;
                var eq = line.IndexOf('=');
                if (eq <= 0) continue;
                var k = line[..eq].Trim();
                var v = line[(eq + 1)..].Trim().Trim('"', '\'');
                if (k == "ASTRO_DECK_PROFILE" && ProfileKeys.Contains(v)) _deckProfile = v;
                else if (k == "ASTRO_DECK_INTERNAL_RES" && ResKeys.Contains(v)) _deckRes = v;
                else if (k == "ASTROHYBRID_FPS_LIMIT" && int.TryParse(v, out var fps) && FpsValues.Contains(fps)) _settings.FpsLimit = fps;
            }
        }
        catch { }
    }

    private void SaveDeckEnvOverrides()
    {
        _backend.SaveSettings(_settings);
        try
        {
            var envPath = Path.Combine(_backend.Root, "astro-deck.env");
            var lines = new List<string>
            {
                "# Generated by Astro-Deck Home Screen",
                $"ASTRO_DECK_PROFILE={_deckProfile}",
                $"ASTRO_DECK_INTERNAL_RES={_deckRes}",
                $"ASTROHYBRID_FPS_LIMIT={_settings.FpsLimit}",
                $"ASTROHYBRID_PAD_MOTION={(_settings.PadMotion ? "1" : "0")}",
                $"APS5_PAD_TRIGGER_STATE={(_settings.TriggerState ? "1" : "0")}",
            };
            if (!string.IsNullOrEmpty(_settings.Fsr))
            {
                lines.Add($"ASTROHYBRID_FSR={_settings.Fsr}");
            }
            File.WriteAllLines(envPath, lines);
        }
        catch { }
        RefreshSummaryLine();
    }

    private void BuildOptionsModel()
    {
        _optionRows.Clear();
        _optionRows.Add(new OptionRow("Profil Steam Deck",
            () => ProfileLabels[Math.Max(0, Array.IndexOf(ProfileKeys, _deckProfile))],
            delta =>
            {
                int i = (Math.Max(0, Array.IndexOf(ProfileKeys, _deckProfile)) + delta + ProfileKeys.Length) % ProfileKeys.Length;
                _deckProfile = ProfileKeys[i];
                (_deckRes, _settings.FpsLimit) = _deckProfile switch
                {
                    "oled45" => ("600p", 45),
                    "battery" => ("540p", 30),
                    "quality" => ("720p", 30),
                    _ => ("540p", 40),
                };
                SaveDeckEnvOverrides();
            }));
        _optionRows.Add(new OptionRow("Résolution interne",
            () => _deckRes switch
            {
                "540p" => "540p (960×544)",
                "600p" => "600p 16:10 (960×600)",
                "720p" => "720p 16:10 (1152×720)",
                _ => "Dynamique (jeu)",
            },
            delta =>
            {
                int i = (Math.Max(0, Array.IndexOf(ResKeys, _deckRes)) + delta + ResKeys.Length) % ResKeys.Length;
                _deckRes = ResKeys[i];
                SaveDeckEnvOverrides();
            }));
        _optionRows.Add(new OptionRow("Limite FPS (Frame Pacing)",
            () => $"{(_settings.FpsLimit > 0 ? _settings.FpsLimit : 40)} FPS",
            delta =>
            {
                int cur = Array.IndexOf(FpsValues, _settings.FpsLimit);
                if (cur < 0) cur = 1;
                _settings.FpsLimit = FpsValues[(cur + delta + FpsValues.Length) % FpsValues.Length];
                SaveDeckEnvOverrides();
            }));
        _optionRows.Add(new OptionRow("Gyroscope intégré",
            () => _settings.PadMotion ? "Activé" : "Désactivé",
            _ => { _settings.PadMotion = !_settings.PadMotion; SaveDeckEnvOverrides(); }));
        _optionRows.Add(new OptionRow("Icônes des boutons",
            () => _settings.ControllerPrompts == ControllerPrompts.Xbox ? "Xbox / Steam Deck" : "PlayStation",
            _ =>
            {
                _settings.ControllerPrompts = _settings.ControllerPrompts == ControllerPrompts.Xbox
                    ? ControllerPrompts.PlayStation : ControllerPrompts.Xbox;
                SaveDeckEnvOverrides();
            }));
        _optionRows.Add(new OptionRow("Upscaling FSR",
            () => string.IsNullOrEmpty(_settings.Fsr) ? "Auto / Off" : _settings.Fsr.ToUpperInvariant(),
            _ =>
            {
                _settings.Fsr = string.IsNullOrEmpty(_settings.Fsr) ? "fsr3" : "";
                SaveDeckEnvOverrides();
            }));
        _optionRows.Add(new OptionRow("Cheat : Hauteur de saut",
            () => CheatLabel(CheatId.JumpHeight, _settings.CheatJumpHeight),
            delta => { _settings.CheatJumpHeight = CycleCheat(CheatId.JumpHeight, _settings.CheatJumpHeight, delta); SaveDeckEnvOverrides(); }));
        _optionRows.Add(new OptionRow("Cheat : Planeur infini",
            () => CheatLabel(CheatId.InfiniteGlide, _settings.CheatInfiniteGlide),
            delta => { _settings.CheatInfiniteGlide = CycleCheat(CheatId.InfiniteGlide, _settings.CheatInfiniteGlide, delta); SaveDeckEnvOverrides(); }));
        _optionRows.Add(new OptionRow("Cheat : Vie infinie",
            () => CheatLabel(CheatId.InfiniteHealth, _settings.CheatInfiniteHealth),
            delta => { _settings.CheatInfiniteHealth = CycleCheat(CheatId.InfiniteHealth, _settings.CheatInfiniteHealth, delta); SaveDeckEnvOverrides(); }));
        _optionRows.Add(new OptionRow("Cheat : Vitesse",
            () => CheatLabel(CheatId.MovementSpeed, _settings.CheatMovementSpeed),
            delta => { _settings.CheatMovementSpeed = CycleCheat(CheatId.MovementSpeed, _settings.CheatMovementSpeed, delta); SaveDeckEnvOverrides(); }));
        _optionRows.Add(new OptionRow("Cheat : Multiplicateur pièces",
            () => CheatLabel(CheatId.CoinMultiplier, _settings.CheatCoinMultiplier),
            delta => { _settings.CheatCoinMultiplier = CycleCheat(CheatId.CoinMultiplier, _settings.CheatCoinMultiplier, delta); SaveDeckEnvOverrides(); }));
    }

    private static string CheatLabel(CheatId id, int current)
    {
        var def = CheatCatalog.Get(id);
        var match = def.Choices.FirstOrDefault(c => c.Value == current) ?? def.Choices[0];
        return match.Label;
    }

    private static int CycleCheat(CheatId id, int current, int delta)
    {
        var choices = CheatCatalog.Get(id).Choices;
        int idx = Array.FindIndex(choices, c => c.Value == current);
        if (idx < 0) idx = 0;
        return choices[(idx + delta + choices.Length) % choices.Length].Value;
    }

    private Control BuildLayout()
    {
        var rootGrid = new Grid
        {
            RowDefinitions = new RowDefinitions("Auto,*,Auto"),
            ColumnDefinitions = new ColumnDefinitions("360,*"),
            Margin = new Thickness(28, 22, 28, 18),
        };

        // Header bar
        var header = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 16 };
        header.Children.Add(new TextBlock
        {
            Text = "ASTRO-DECK",
            FontSize = 30,
            FontWeight = FontWeight.ExtraBold,
            Foreground = Accent,
            VerticalAlignment = VerticalAlignment.Center,
        });
        header.Children.Add(new TextBlock
        {
            Text = $"v{UpdateService.LauncherVersion} · Steam Deck 16:10",
            FontSize = 15,
            Foreground = TextMuted,
            VerticalAlignment = VerticalAlignment.Center,
        });
        header.Children.Add(_updateBadge);
        Grid.SetRow(header, 0);
        Grid.SetColumnSpan(header, 2);
        rootGrid.Children.Add(header);

        // Left navigation rail
        var leftRail = new StackPanel { Spacing = 10, Margin = new Thickness(0, 22, 24, 0) };
        AddNavButton(leftRail, NavItem.Play, "▶  Jouer");
        AddNavButton(leftRail, NavItem.Options, "⚙  Options Steam Deck");
        AddNavButton(leftRail, NavItem.Trophies, "🏆  Trophées");
        _updateNavButton = AddNavButton(leftRail, NavItem.Update, "⬇  Mettre à jour");
        _updateNavButton.IsVisible = false;
        AddNavButton(leftRail, NavItem.Desktop, "🖥  Mode Bureau");
        AddNavButton(leftRail, NavItem.Quit, "✕  Quitter");

        leftRail.Children.Add(new Border
        {
            Background = PanelBg,
            CornerRadius = new CornerRadius(12),
            Padding = new Thickness(14),
            Margin = new Thickness(0, 14, 0, 0),
            Child = new StackPanel
            {
                Spacing = 6,
                Children = { _statusLabel, _summaryLine },
            }
        });
        RefreshSummaryLine();
        _statusLabel.Text = _backend.HybridReady ? "Prêt à jouer" : "Configuration initiale requise";

        Grid.SetRow(leftRail, 1);
        Grid.SetColumn(leftRail, 0);
        rootGrid.Children.Add(leftRail);

        // Right content panel
        var rightBorder = new Border
        {
            Background = PanelBg,
            CornerRadius = new CornerRadius(16),
            Padding = new Thickness(24),
            Margin = new Thickness(0, 22, 0, 0),
            Child = new ScrollViewer { Content = _rightContainer },
        };
        Grid.SetRow(rightBorder, 1);
        Grid.SetColumn(rightBorder, 1);
        rootGrid.Children.Add(rightBorder);

        // Footer gamepad hints bar
        var footer = new Border
        {
            Background = PanelBg,
            CornerRadius = new CornerRadius(10),
            Padding = new Thickness(18, 10),
            Margin = new Thickness(0, 16, 0, 0),
            Child = new TextBlock
            {
                Text = "[A / Entrée] Sélectionner    ·    [B / Échap] Retour    ·    [◀ ▶] Modifier option    ·    [LB / RB] Onglets    ·    [Y] Mettre à jour",
                FontSize = 13,
                Foreground = TextMuted,
            }
        };
        Grid.SetRow(footer, 2);
        Grid.SetColumnSpan(footer, 2);
        rootGrid.Children.Add(footer);

        return rootGrid;
    }

    private Button AddNavButton(StackPanel parent, NavItem item, string label)
    {
        var btn = new Button
        {
            Content = label,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            HorizontalContentAlignment = HorizontalAlignment.Left,
            Padding = new Thickness(18, 14),
            FontSize = 18,
            FontWeight = FontWeight.SemiBold,
            CornerRadius = new CornerRadius(12),
            Background = PanelBg,
            Foreground = TextPrimary,
        };
        btn.Click += (_, _) => ActivateNavItem(item);
        _navButtons.Add((item, btn));
        parent.Children.Add(btn);
        return btn;
    }

    private void RefreshSummaryLine()
    {
        _summaryLine.Text = $"{_deckRes} · {_settings.FpsLimit} FPS · Gyro {(_settings.PadMotion ? "ON" : "OFF")} · " +
                            $"{(_settings.ControllerPrompts == ControllerPrompts.Xbox ? "Icônes Deck" : "Icônes PS")}";
    }

    private void RenderRightPane()
    {
        _rightContainer.Children.Clear();
        _optionBorders.Clear();
        _optionValueTexts.Clear();

        if (_pane == ActivePane.Home)
        {
            _rightContainer.Children.Add(_whatsNewTitle);
            _rightContainer.Children.Add(_updateBar);
            _rightContainer.Children.Add(_updateMsg);
            _rightContainer.Children.Add(new Border
            {
                Background = CardBg,
                CornerRadius = new CornerRadius(12),
                Padding = new Thickness(18),
                Child = _whatsNewBody,
            });
            _rightContainer.Children.Add(new TextBlock
            {
                Text = "Matériel Steam Deck : 1280×800 · RDNA2 16:10 · 7 Go arène unifiée · CP 1 thread dédié · Micro & Gyro actifs",
                FontSize = 13,
                Foreground = TextMuted,
                TextWrapping = TextWrapping.Wrap,
            });
        }
        else if (_pane == ActivePane.Options)
        {
            _rightContainer.Children.Add(new TextBlock
            {
                Text = "Options Steam Deck (◀ / ▶ ou A pour modifier)",
                FontSize = 22,
                FontWeight = FontWeight.Bold,
                Foreground = TextPrimary,
            });
            for (int i = 0; i < _optionRows.Count; i++)
            {
                var row = _optionRows[i];
                var idx = i;
                var valText = new TextBlock
                {
                    Text = row.GetValue(),
                    FontSize = 16,
                    FontWeight = FontWeight.SemiBold,
                    Foreground = Accent,
                    HorizontalAlignment = HorizontalAlignment.Right,
                };
                var grid = new Grid { ColumnDefinitions = new ColumnDefinitions("*,Auto") };
                grid.Children.Add(new TextBlock { Text = row.Label, FontSize = 16, Foreground = TextPrimary, VerticalAlignment = VerticalAlignment.Center });
                Grid.SetColumn(valText, 1);
                grid.Children.Add(valText);

                var border = new Border
                {
                    Background = CardBg,
                    CornerRadius = new CornerRadius(10),
                    Padding = new Thickness(16, 11),
                    BorderThickness = new Thickness(2),
                    BorderBrush = Brushes.Transparent,
                    Child = grid,
                };
                border.PointerPressed += (_, _) =>
                {
                    _focusOnRight = true;
                    _optionIndex = idx;
                    row.Adjust(1);
                    RefreshOptionValues();
                    UpdateFocusVisuals();
                };
                _optionBorders.Add(border);
                _optionValueTexts.Add(valText);
                _rightContainer.Children.Add(border);
            }
        }
        else if (_pane == ActivePane.Trophies)
        {
            _rightContainer.Children.Add(new TextBlock
            {
                Text = "Trophées Astro Bot",
                FontSize = 22,
                FontWeight = FontWeight.Bold,
                Foreground = TextPrimary,
            });
            var summary = _trophies?.Catalog?.Summary;
            if (summary is null)
            {
                _rightContainer.Children.Add(new TextBlock
                {
                    Text = _trophies?.Message ?? "Aucun trophée chargé (lancez le jeu une première fois).",
                    FontSize = 15,
                    Foreground = TextMuted,
                    TextWrapping = TextWrapping.Wrap,
                });
            }
            else
            {
                _rightContainer.Children.Add(new TextBlock
                {
                    Text = $"{summary.Unlocked} / {summary.Total} débloqués ({summary.CountPercent}%)  ·  " +
                           $"Platine {summary.GradeText(TrophyGrade.Platinum)} · Or {summary.GradeText(TrophyGrade.Gold)} · " +
                           $"Argent {summary.GradeText(TrophyGrade.Silver)} · Bronze {summary.GradeText(TrophyGrade.Bronze)}",
                    FontSize = 15,
                    Foreground = SuccessBrush,
                    TextWrapping = TextWrapping.Wrap,
                });
                _rightContainer.Children.Add(new ProgressBar
                {
                    Minimum = 0,
                    Maximum = 100,
                    Value = summary.CountPercent,
                    Height = 8,
                });
                var rows = _trophies!.Catalog!.Rows;
                int start = Math.Clamp(_trophyScrollIndex, 0, Math.Max(0, rows.Count - 8));
                foreach (var t in rows.Skip(start).Take(8))
                {
                    _rightContainer.Children.Add(new Border
                    {
                        Background = CardBg,
                        CornerRadius = new CornerRadius(10),
                        Padding = new Thickness(14, 10),
                        Opacity = t.Unlocked ? 1.0 : 0.55,
                        Child = new StackPanel
                        {
                            Spacing = 2,
                            Children =
                            {
                                new TextBlock { Text = $"{(t.Unlocked ? "✓" : "○")}  {t.DisplayName}  [{t.GradeLabel}]", FontSize = 15, FontWeight = FontWeight.SemiBold, Foreground = TextPrimary },
                                new TextBlock { Text = t.DisplayDetail, FontSize = 13, Foreground = TextMuted, TextWrapping = TextWrapping.Wrap },
                            }
                        }
                    });
                }
            }
        }
    }

    private void RefreshOptionValues()
    {
        for (int i = 0; i < _optionRows.Count && i < _optionValueTexts.Count; i++)
        {
            _optionValueTexts[i].Text = _optionRows[i].GetValue();
        }
    }

    private List<(NavItem Item, Button Button)> VisibleNavButtons() =>
        _navButtons.Where(x => x.Button.IsVisible).ToList();

    private void UpdateFocusVisuals()
    {
        var visible = VisibleNavButtons();
        if (visible.Count > 0)
        {
            _navIndex = Math.Clamp(_navIndex, 0, visible.Count - 1);
        }
        for (int i = 0; i < visible.Count; i++)
        {
            bool focused = !_focusOnRight && i == _navIndex;
            visible[i].Button.Background = focused ? AccentSoft : PanelBg;
            visible[i].Button.BorderBrush = focused ? Accent : Brushes.Transparent;
            visible[i].Button.BorderThickness = new Thickness(2);
        }
        for (int i = 0; i < _optionBorders.Count; i++)
        {
            bool focused = _focusOnRight && _pane == ActivePane.Options && i == _optionIndex;
            _optionBorders[i].BorderBrush = focused ? Accent : Brushes.Transparent;
            _optionBorders[i].Background = focused ? AccentSoft : CardBg;
        }
    }

    private void OnKeyDown(object? sender, KeyEventArgs e)
    {
        DeckNavAction? action = e.Key switch
        {
            Key.Up or Key.W => DeckNavAction.Up,
            Key.Down or Key.S => DeckNavAction.Down,
            Key.Left or Key.A => DeckNavAction.Left,
            Key.Right or Key.D => DeckNavAction.Right,
            Key.Enter or Key.Space => DeckNavAction.Confirm,
            Key.Escape or Key.Back => DeckNavAction.Back,
            Key.Q => DeckNavAction.PrevTab,
            Key.E or Key.Tab => DeckNavAction.NextTab,
            Key.U => DeckNavAction.Update,
            _ => null,
        };
        if (action is { } act)
        {
            e.Handled = true;
            HandleNavAction(act);
        }
    }

    private void HandleNavAction(DeckNavAction action)
    {
        var visible = VisibleNavButtons();
        if (action == DeckNavAction.Update && _availableUpdate is not null && !_updating)
        {
            _ = RunUpdateAsync();
            return;
        }
        if (action is DeckNavAction.PrevTab or DeckNavAction.NextTab)
        {
            int dir = action == DeckNavAction.NextTab ? 1 : -1;
            _pane = (ActivePane)(((int)_pane + dir + 3) % 3);
            _focusOnRight = _pane != ActivePane.Home;
            RenderRightPane();
            UpdateFocusVisuals();
            return;
        }

        if (_focusOnRight)
        {
            if (action == DeckNavAction.Back)
            {
                _focusOnRight = false;
                UpdateFocusVisuals();
                return;
            }
            if (_pane == ActivePane.Options && _optionRows.Count > 0)
            {
                if (action == DeckNavAction.Up)
                    _optionIndex = (_optionIndex - 1 + _optionRows.Count) % _optionRows.Count;
                else if (action == DeckNavAction.Down)
                    _optionIndex = (_optionIndex + 1) % _optionRows.Count;
                else if (action == DeckNavAction.Left)
                {
                    _optionRows[_optionIndex].Adjust(-1);
                    RefreshOptionValues();
                }
                else if (action is DeckNavAction.Right or DeckNavAction.Confirm)
                {
                    _optionRows[_optionIndex].Adjust(1);
                    RefreshOptionValues();
                }
                UpdateFocusVisuals();
                return;
            }
            if (_pane == ActivePane.Trophies)
            {
                if (action == DeckNavAction.Up && _trophyScrollIndex > 0)
                {
                    _trophyScrollIndex--;
                    RenderRightPane();
                }
                else if (action == DeckNavAction.Down)
                {
                    _trophyScrollIndex++;
                    RenderRightPane();
                }
                return;
            }
        }

        if (visible.Count == 0) return;
        switch (action)
        {
            case DeckNavAction.Up:
                _navIndex = (_navIndex - 1 + visible.Count) % visible.Count;
                SyncPanePreview(visible[_navIndex].Item);
                break;
            case DeckNavAction.Down:
                _navIndex = (_navIndex + 1) % visible.Count;
                SyncPanePreview(visible[_navIndex].Item);
                break;
            case DeckNavAction.Right:
                if (_pane is ActivePane.Options or ActivePane.Trophies)
                {
                    _focusOnRight = true;
                }
                break;
            case DeckNavAction.Confirm:
                ActivateNavItem(visible[_navIndex].Item);
                break;
        }
        UpdateFocusVisuals();
    }

    private void SyncPanePreview(NavItem item)
    {
        var next = item switch
        {
            NavItem.Options => ActivePane.Options,
            NavItem.Trophies => ActivePane.Trophies,
            _ => ActivePane.Home,
        };
        if (next != _pane)
        {
            _pane = next;
            RenderRightPane();
        }
    }

    private void ActivateNavItem(NavItem item)
    {
        switch (item)
        {
            case NavItem.Play:
                LaunchGame();
                break;
            case NavItem.Options:
                _pane = ActivePane.Options;
                _focusOnRight = true;
                RenderRightPane();
                UpdateFocusVisuals();
                break;
            case NavItem.Trophies:
                _pane = ActivePane.Trophies;
                _focusOnRight = true;
                RenderRightPane();
                UpdateFocusVisuals();
                break;
            case NavItem.Update:
                if (!_updating) _ = RunUpdateAsync();
                break;
            case NavItem.Desktop:
                var desktop = new MainWindow();
                desktop.Show();
                Close();
                break;
            case NavItem.Quit:
                Close();
                break;
        }
    }

    private void LaunchGame()
    {
        SaveDeckEnvOverrides();
        try
        {
            ControllerPrompts.Sync(_backend.Root, _settings.ControllerPrompts, null, new[] { _settings.GamePath });
        }
        catch { }

        var entryScript = Path.Combine(_backend.Root, "astro-deck.sh");
        if (File.Exists(entryScript))
        {
            _statusLabel.Text = "Lancement d'Astro Bot…";
            var psi = new ProcessStartInfo("bash")
            {
                WorkingDirectory = _backend.Root,
                UseShellExecute = false,
            };
            psi.ArgumentList.Add(entryScript);
            psi.ArgumentList.Add("--direct");
            psi.ArgumentList.Add("--profile");
            psi.ArgumentList.Add(_deckProfile);
            psi.ArgumentList.Add("--res");
            psi.ArgumentList.Add(_deckRes);
            psi.ArgumentList.Add("--fps");
            psi.ArgumentList.Add(_settings.FpsLimit.ToString());
            try
            {
                var proc = Process.Start(psi);
                if (proc is not null)
                {
                    _ = proc.WaitForExitAsync().ContinueWith(_ =>
                        Dispatcher.UIThread.Post(() =>
                        {
                            _statusLabel.Text = "Prêt à jouer";
                            _ = LoadTrophiesAsync();
                            Activate();
                        }));
                    return;
                }
            }
            catch (Exception ex)
            {
                _statusLabel.Text = $"Erreur lancement : {ex.Message}";
                return;
            }
        }
        _backend.StartGame(_settings);
    }

    private async Task CheckForUpdatesAsync()
    {
        try
        {
            var info = await _updates.CheckAsync();
            await Dispatcher.UIThread.InvokeAsync(() =>
            {
                _availableUpdate = info;
                if (info is not null)
                {
                    _updateBadge.Text = $"• Mise à jour {info.Version} disponible !";
                    _updateBadge.IsVisible = true;
                    if (_updateNavButton is not null)
                    {
                        _updateNavButton.Content = $"⬇  Mettre à jour ({info.Version})";
                        _updateNavButton.IsVisible = true;
                    }
                    _whatsNewTitle.Text = $"Quoi de neuf — {info.Version}";
                    _whatsNewBody.Text = string.IsNullOrWhiteSpace(info.Notes)
                        ? "Nouvelle mise à jour Astro-Deck prête à installer."
                        : info.Notes.Trim();
                }
                else
                {
                    _whatsNewTitle.Text = $"Astro-Deck v{UpdateService.LauncherVersion} — À jour";
                    _whatsNewBody.Text = "Vous disposez de la dernière version d'Astro-Deck pour Steam Deck.\n" +
                                         "Vos sauvegardes, trophées, mods et fichier .pkg sont toujours préservés lors des mises à jour.";
                }
                UpdateFocusVisuals();
            });
        }
        catch
        {
            await Dispatcher.UIThread.InvokeAsync(() =>
            {
                _whatsNewTitle.Text = $"Astro-Deck v{UpdateService.LauncherVersion}";
                _whatsNewBody.Text = "Mode hors-ligne : impossible de vérifier les nouvelles versions sur GitHub.";
            });
        }
    }

    private async Task RunUpdateAsync()
    {
        _updating = true;
        _pane = ActivePane.Home;
        _focusOnRight = false;
        RenderRightPane();
        _updateBar.IsVisible = true;
        _updateBar.IsIndeterminate = true;
        _updateMsg.IsVisible = true;
        _updateMsg.Foreground = TextPrimary;
        _updateMsg.Text = "Démarrage de la mise à jour…";

        var (ok, message) = await UpdateService.RunUpdateScriptAsync(_backend.Root, snap =>
        {
            Dispatcher.UIThread.Post(() =>
            {
                _updateBar.IsIndeterminate = snap.Indeterminate;
                if (!snap.Indeterminate)
                {
                    _updateBar.Value = snap.Fraction * 100.0;
                }
                _updateMsg.Foreground = snap.IsError ? WarnBrush : TextPrimary;
                _updateMsg.Text = snap.Message;
            });
        });

        await Dispatcher.UIThread.InvokeAsync(() =>
        {
            _updating = false;
            _updateBar.IsIndeterminate = false;
            _updateBar.Value = ok ? 100 : 0;
            _updateMsg.Foreground = ok ? SuccessBrush : WarnBrush;
            _updateMsg.Text = message;
            if (ok && _updateNavButton is not null)
            {
                _updateNavButton.IsVisible = false;
                _updateBadge.Text = "• Redémarrez Astro-Deck";
            }
            UpdateFocusVisuals();
        });
    }

    private async Task LoadTrophiesAsync()
    {
        try
        {
            var lang = _settings.Language is >= 0 and <= 30 ? _settings.Language : 1;
            var res = await Task.Run(() => TrophyLoader.Load(_backend.Root, _settings.GamePath, lang));
            await Dispatcher.UIThread.InvokeAsync(() =>
            {
                _trophies = res;
                if (_pane == ActivePane.Trophies)
                {
                    RenderRightPane();
                }
            });
        }
        catch { }
    }
}
