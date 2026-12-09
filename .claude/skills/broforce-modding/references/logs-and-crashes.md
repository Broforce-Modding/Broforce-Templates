# Logs and Crashes

## Native crash blocks in the player log

On the native Linux player a native crash writes `Receiving unhandled NULL exception` and a native frame list with `mono_*` symbols to the Unity player log.

- A block with no preceding `[<Id>] [Exception] <Type> - <message>` header (UMM's `LogException`, `<Id>` being `Manager` or a mod's Id) means the runtime itself failed.
- A header directly followed by that block, with no exception text, means something stringifying the in-flight exception died: UMM writes the header, then `e.ToString()`.
- The game executable and its `libmono.so` are stripped, so a frame names the nearest exported symbol, not the exact function, and the first frame, `__sigaction`, is only Unity's signal trampoline: identify a crash by its whole stack.
- A native crash at quit whose stack runs from a thread's start (`__clone`) into the signal handler is Mono's thread-suspend signal hitting an exiting thread-pool worker, and is harmless.

## Heap corruption on native Linux

The native Linux build can hang or abort once mods load, with a glibc heap-corruption error in the game's output (`malloc(): invalid next size (unsorted)` or another `malloc()` or `free()` error), the first time a mod runs code in the game, on glibc 2.33 and later. Its likely cause is the game's own Steam library, not a mod: `libsteam_api.so` resolves `$HOME/.steam/steam` with `realpath(path, NULL)` and writes a `/` and a NUL one byte past the exact-size block that call returns, which overruns the block only when the resolved path's length is 16n+7. r2modman's Linux wrapper preloads no allocator, and preloading one (tcmalloc, jemalloc or mimalloc) crashes the game when the GL driver loads LLVM, as AMD's Mesa driver does and NVIDIA's doesn't. Running the Windows build under Proton avoids the native library.

## Player data folder

The player log:

- Windows: `%USERPROFILE%\AppData\LocalLow\Free Lives\Broforce\output_log.txt`
- Native Linux: `~/.config/unity3d/Free Lives/Broforce/Player.log`; for Flatpak Steam `~/.var/app/com.valvesoftware.Steam/.config/unity3d/Free Lives/Broforce/Player.log`, for Snap Steam `~/snap/steam/common/.config/unity3d/Free Lives/Broforce/Player.log`
- Proton: `<Steam library>/steamapps/compatdata/274190/pfx/drive_c/users/steamuser/AppData/LocalLow/Free Lives/Broforce/output_log.txt`

Unity 2017.4's Linux player roots its data folder `~/.config/unity3d` at `$XDG_CONFIG_HOME` when it is set (else `$HOME/.config`), which moves both the prefs and `Player.log`. Unity persists screen-size launch arguments into those prefs, so a shared prefs folder makes the next launch inherit them. Under Proton the LocalLow folder is inside the prefix (`WINEPREFIX`, else `STEAM_COMPAT_DATA_PATH/pfx`).
