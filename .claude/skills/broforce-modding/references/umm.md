# Unity Mod Manager

## Which UMM players run

Broforce mods support Unity Mod Manager only as Thunderstore's `UMM` package (the Broforce fork, UMM 0.32.4 built for net35) installed through r2modman, which every mod package pulls in as a dependency and which loads Harmony 2.3.6 from `UMM/Core/0Harmony.dll`. The standalone UMM installer isn't supported: never point install instructions at it or at a Nexus Mods UMM page. Upstream UMM releases ship Harmony 2.4.x, which doesn't run on Broforce:

- Harmony 2.4.3 (net35, under UMM 0.32.4) crashes the game's Mono at UMM startup: the player log goes from `[Manager] Mods path:` to the native Linux player's `Receiving unhandled NULL exception`, then the process aborts.
- Upstream UMM 0.33.5, whose `UnityModManager.dll` targets the .NET 2.0 runtime and whose bundled `0Harmony.dll` 2.4.3 is a net48 build, doesn't load: the player log shows `TypeLoadException: A type load exception has occurred. at UnityModManagerNet.Injector.Run (Boolean doorstop)` with no `[Manager]` lines, and the game runs with no mods.

## Requirements and LoadAfter

- A `Requirements` entry is `Id` or `Id-X.Y.Z`, with three numbers: `RocketLib-2.4` is read as a mod named that.
- A missing or too-old required mod stops the load with `Required mod 'X' missing.` or `... must be version 'X.Y.Z' or higher.`. The minimum is compared with the installed mod's `Info.json` `Version`, so a library build still stating an older version is refused by a dependent built against the newer one.
- A switched-off required mod is turned back on.
- `LoadAfter` takes Ids only, and a missing one only logs `Optional mod 'X' not found.` and loads: use it for optional integrations.

## Settings

UMM saves a mod's settings (its `OnSaveGUI`, called for active mods only) when the player clicks Save in the UMM window, before a Reload, and at a normal exit once the UMM UI has spawned at the main menu. A force-closed game loses unsaved settings, and a hand edit to `UMM/Config/<Id>/Settings.xml` made while the game runs is overwritten at exit: edit it with the game closed.

## Finding mods that failed to load

`UnityModManager.modEntries` lists every mod whose `Info.json` parsed with a unique `Id`, switched-off and not-yet-loaded ones included, and a mod whose entry method throws keeps `Enabled` true with `Active` false: find the mods that failed on load with `ErrorOnLoading` (or `Enabled && !Active`), not by scanning `Active` mods.

## UI scale and panel width

- UMM's UI scale sets the font size, button padding and slider heights by value (`UI.ScaleGUI` never touches `GUI.matrix`) and never enters the window width, so a control whose width is fixed or derived from the window width clips its text as the scale rises.
- Read the exact factor with the public static `UnityModManager.UI.Scale(float)` or `Scale(int)`, which truncates; both return the value unscaled when `UI.Instance` is null. `UIScale` is clamped to 0.5-5, and `Settings > Apply` changes it in game.
- The window width is `Params.WindowWidth` clamped between `min(960, Screen.width)` and `Screen.width` (960 px on a fresh install). A mod panel's content width is that minus about 40 px with the Mods list's vertical scrollbar and about 24 px without, and a panel wider than that gives the whole Mods list a horizontal scrollbar.

## dnlib and Cecil

UMM's `Core` folder supplies `dnlib.dll` 3.1.0.0 inside the game process: a mod can compile against it, bind to UMM's copy at run time, ship none, and read other assemblies' references from disk without loading them. The Mono.Cecil inside `0Harmony.dll` is internal and can't be referenced.
