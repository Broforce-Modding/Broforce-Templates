---
name: broforce-modding
description: Facts about Broforce that mod work runs into and the game's code doesn't show — its Unity 2017.4, Mono and .NET 3.5 runtime, Unity Mod Manager loading and settings, Unity engine behavior, building and releasing through Thunderstore and r2modman, logs and native crashes, multiplayer testing, assets, sprites and shaders, and the game's GOG and Steam builds and processes. Use whenever writing, building, loading, debugging, testing or releasing any Broforce mod, bro, library or tool that runs in or reads the game, including a compile error in mod code, a mod that won't load or crashes the game, a log or stack trace to read, a mod setting that doesn't stick, an online or local co-op test, a sprite sheet, texture, font or asset bundle, a Thunderstore package or its dependencies, and a tool that finds, launches or kills the game, even when the skill isn't named.
---

# Broforce Modding

- The game runs Unity 2017.4.7f1 on both its Windows and Linux builds, on Mono with the .NET Framework 3.5 class library (`mscorlib` 2.0): target .NET Framework 3.5, which compiles as C# 7.3 by default, and use only Unity 2017.4 APIs.
- In code compiled for the game, `string.Join` has only its `string[]` overloads: pass `list.ToArray()`, not a `List<string>` or `IEnumerable<string>`.
- The game's own `Math` class, in the global namespace, hides `System.Math`, so `Math.Min`, `Math.Max` and any other member that class lacks fail with CS0117: write `System.Math.X` or use `Mathf`.

## References

Read the file whose tasks match the work:

- [references/runtime.md](references/runtime.md): reflection, IL or crash behavior to verify, a mod built against an older library version, reflection calls that end the game natively (`GetParameters`, `GetMethodBody`, `MakeGenericMethod`, walking every member of every loaded assembly), probing a mod DLL inside the game, disassembling a mod or Harmony DLL, finding a constant's uses in a DLL.
- [references/umm.md](references/umm.md): which Unity Mod Manager players run, `Info.json` `Requirements` and `LoadAfter`, mod settings saving, finding mods that failed to load, a settings panel's width and UI scale, dnlib.
- [references/unity-engine.md](references/unity-engine.md): prefab-serialized field values, `AddComponent` on a bro prefab, draw order at equal depth, `FindObjectOfType` cost, screen captures, reading texture pixels, full-screen post effects and time slow.
- [references/build-and-release.md](references/build-and-release.md): r2modman profile folders, building under Mono or on Windows, Thunderstore dependencies and release order, AI-use disclosure on mod sites.
- [references/logs-and-crashes.md](references/logs-and-crashes.md): a native crash or heap-corruption abort on Linux, reading a native crash block in the player log, where the Windows, Linux and Proton player logs and the Linux prefs live.
- [references/multiplayer-testing.md](references/multiplayer-testing.md): testing online with a second player, Steam and non-Steam transports, local co-op tests, checking the P2P link, seeing what a peer is sent.
- [references/assets-and-sprites.md](references/assets-and-sprites.md): sprite sheet layouts, swapping sheets and materials, resizing or offsetting a sprite, frame flags and a gun left mirrored after pushing, acid, freeze and invulnerability tints, HUD avatars, the game's fonts, asset bundles and extracting assets, file name case, custom shaders, PNG gamma.
- [references/game-builds-and-processes.md](references/game-builds-and-processes.md): GOG and Steam build differences, two game processes sharing one `Player.log`, where saves, custom campaigns and `DebugConfig.txt` live, finding or killing the game's process.
