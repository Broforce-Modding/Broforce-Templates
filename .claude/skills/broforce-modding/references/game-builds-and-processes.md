# Game Builds and Processes

## GOG and Steam builds

The GOG and Steam builds report the same game version (1.0.3148) and share the engine, `Broforce.x86_64` and every `Managed` file but `Assembly-CSharp.dll`. Only Steam's declares `SteamController`, `SteamLayer`, `SteamAchievement` and `SteamControllerUser` and holds the Steamworks-calling Workshop, leaderboard and lobby methods (types such as `WorkshopCustomCampaignBrowser` exist on GOG with those methods stripped), and GOG ships no `libsteam_api.so` or `libCSteamworks.so`.

- A mod that references those types or members can fail to load on GOG.
- A `[HarmonyPatch(typeof(SteamLayer), …)]` can't resolve its target on GOG, so `PatchAll` throws and leaves every later patch class unapplied: resolve the target with `AccessTools.TypeByName` in `TargetMethod()`, plus a `Prepare()` that skips the class when it is missing.
- A GOG run logs one harmless `NullReferenceException` in `Player.Start` per level load.

## Shared player log, saves, custom campaigns and DebugConfig.txt

Native Linux Broforce processes (GOG or Steam) under one OS user write the same `Player.log`: a second process truncates it when it starts while the first keeps writing at its old offset, so the file ends up NUL-filled and corrupt. Linux keeps no `Player-prev.log`.

The game reads and writes `Saves/` (`progress.sav` without Steam, `<SteamID64>.sav` when Steam runs) and custom campaigns in `Levels/` relative to the process's working directory. Saves written without Steam use a different encryption key, so a Steam save can't seed a Steam-less launch. `DebugConfig.txt` at the game folder root is read and rewritten whatever the working directory.

## Finding the game's process

On Linux the native game's process comm is `Broforce.x86_64` (15 characters, exactly the kernel's comm limit). Under Proton the game is a Wine process whose argv[0] is a Windows path ending in `Broforce_beta.exe` and whose comm is that name cut to `Broforce_beta.e`. A tool that finds or kills the game matches both forms, not only `Broforce.x86_64`.
