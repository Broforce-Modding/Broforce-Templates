# Assets and Sprites

## Sheet layouts

Body sheets and most gun sheets are grids of 32x32 cells. A sheet's cell size is its prefab's `SpriteSM.pixelDimensions`, which `TestVanDammeAnim.Awake` caches, so regular mooks such as `mook2_anim` share the bro layout while big mooks use 36x32 or 48x48 cells, and a few vanilla bros' gun sheets, BroveHeart's, Xebro's and ScorpionBro's among them, use other cell sizes. The game cuts each frame from a fixed cell position, so a redrawn sheet keeps the vanilla layout.

| Sheet | Size | Layout |
|---|---|---|
| Body | 1024x512 (1024x256 for the seven Expendabros bros) | 32x16 cells, row 0 at the top |
| Gun with 32x32 cells | 1024x64 | 32x2 cells: row 0 firing; row 1 running, duck-running, pushing and ceiling hanging; some vanilla gun sheets add rows their own class reads |
| HUD avatar | 128x64 | Four 32x64 faces: calm, angry, firing, dead |
| Special icon | 16x16 | |
| Intro cutscene portrait | 256x256 | |

## Swapping sheets and resizing sprites

- A sprite computes cell positions from the texture size it measured in its own `Awake` or at its last `RecalcTexture()`, so a sheet of another size swapped in without `RecalcTexture()` shows the wrong cells.
- `SpriteBase` (`SpriteSM`) rebuilds its mesh vertices from `width`, `height` and `offset` only in `SetSize` and `RefreshVertices`. `SetSize` is called by `SetOffset`, `SetAnchor`, `CalcSize` and the `Init` that `SpriteSM.Awake` runs, and once from `Start` through `SetCamera` → `CalcSize`, `Start` running on the first frame the sprite's GameObject is active. A direct write to those fields shows only after one of those runs, and `UpdateUVs()` rebuilds no vertices. `SetSize` adds `offset` into the vertices: assign `offset` before it, or use `SetOffset`.

## Frame flags

Frame flags on the bro (`useNewFrames`, `useNewDuckingFrames`, `useNewPushingFrames`, `useNewLadderClimbingFrames`, the other `useNew*Frames`, `useDuckingFrames` and `useDashFrames`) choose which cells an animation reads and whether the gun shows, and every vanilla bro and enemy prefab has the pushing and ladder flags off. `AnimatePushing` mirrors the gun's `localScale` to (-1,1,1) after its own `SetGunPosition` call, and only `TestVanDammeAnim.SetGunPosition` and a few class overrides set it back to (1,1,1), so turning `useNewPushingFrames` on in a class whose `SetGunPosition` override doesn't reset the scale, as most vanilla overrides and BroMaker's `CustomHero` don't, leaves the gun mirrored after a push.

## Acid, freeze and invulnerability tints

- A bro covered in acid gets the shared `EffectsController.broCoveredInAcidMaterial` on its body (texture `Bro_Covered_In_Acid`: a green whole bro on the normal 1024x512 grid, with cells in rows 0-7 only) and re-measures the texture.
- The frozen look builds its materials once per bro, at its first freeze (the body's from `defaultMaterial.mainTexture`, the gun's from the gun renderer's texture), so a later sheet change leaves freezes on the old sheet. In vanilla only `Map.FreezeUnits` freezes a bro, from Demolition Bro's freeze bomb in DeathMatch, BroDown and SuicideHorde.
- While a bro is frozen, `Update` reads `_Frozen` from the body renderer's current material and writes it to body and gun, so a body material replaced during a freeze shows no tint on either and logs `Material doesn't have a float or range property '_Frozen'` every frame, and one reassigned every frame also leaks a Material per frame.
- While a bro is invulnerable or disabled, the level isn't finished and `HeroController.forceInvulnerability` is off, its `InvulnerabilityFlash.LateUpdate` sets the body and gun materials' `_TintColor` to `0.5 + sin(Time.time * 25) * 0.23` (0.5 otherwise), spawn invulnerability included. The bro shader `Unlit/Depth Cutout With ColouredImage` draws texel x tint x 2, so a screenshot or capture of a freshly spawned or swapped-in bro shows its colors scaled 0.54x to 1.46x off its sheet. With `Time.timeScale` 0 the invulnerability countdown never ends and the flash holds at the phase it had when time stopped.

## HUD avatars

The HUD face and special icons come from the bro's `HeroType` entry in `HeroController.heroList` and `PlayerHUD`, not from the bro object, and `PlayerHUD.SetAvatar` re-measures the face sprite while `GoToDoubleAvatarMode` does not.

## The game's fonts

- The game's 13 pixel fonts (`04B_11`, two fonts named exactly `04B_11__`, `04B_11__ White` and the other `04B_11__*` variants, all dynamic and sharing one 97-glyph TTF, in the `sharedtextures` bundle) are found by name with `Resources.FindObjectsOfTypeAll<Font>()` and drawn with the font's own `material`; every font material is named `Font Material`, so a Material can't be found by the font's name.
- They enter memory only partway through the game's persistent prefab loading: after the main menu appears when the intro is skipped, before it when the intro plays. An IMGUI style built earlier keeps a null font (styles copied from `GUI.skin.label` start with one) and draws in a fallback font, and `Map.Start` code can't take the font from the HUD because the players' HUDs are instantiated after it.
- The TTF has no `×` (U+00D7, which still draws from another font), `→` (U+2192) or `✕` (U+2715); `Font.HasCharacter` returns true for U+2715, which draws nothing.

## Where assets live

The decompiled C# shows only field defaults. Serialized prefab values, campaigns, levels, themes, sprites and sounds live in Unity asset bundles in `StreamingAssets` under the data folder (`Broforce_beta_Data` on Windows and under Proton, `Broforce_Data` on native Linux), with a few hundred more assets in `resources.assets`:

| Bundle | Holds |
|---|---|
| `networkobjects` | Unit and bro prefabs |
| `expendabros` | Expendabros |
| `levels` | Campaigns and levels |
| `scenesmain` | The world map |
| `themeholders`, `sharedassets` | Theme prefabs |
| `sharedtextures` | Body and gun sheets (bros under `assets/world/heroes/`) |
| `sharedsounds` | Sound clips |
| `scenesshared` | The intro portraits |

Avatars, special icons and cutscene sprites are separate Texture2Ds, and textures with the same name and size but different content exist, so an export named by name and size overwrites some. Read the bundles offline with `uv run --with UnityPy` (`UnityPy.load(<data folder>)`) or live with `AssetBundle.GetAllLoadedAssetBundles()`.

## Asset tooling

- In UnityPy 1.25.4 a loaded bundle's top-level `BundleFile` has no `.objects`: iterate `env.objects` or the bundle's inner `SerializedFile`s.
- The player data files (`level0`, `level1`, `resources.assets`, `sharedassets0.assets`) carry no typetrees, so their MonoBehaviour typetrees mostly fail with "Expected to read N bytes" until `env.typetree_generator` is a `TypeTreeGenerator` loaded from the data folder's `Managed` folder (needs the `TypeTreeGeneratorAPI` package); it then reads all of `level0` and `level1`, nearly all of `resources.assets` and about half of `sharedassets0.assets`.
- `globalgamemanagers`' `BuildSettings.scenes` lists only `Startup` and `LoadingScreen`, because every other scene ships in a `scenes*.assetbundle`.

## File name case

Asset file names are case-sensitive on the native Linux build: a bro JSON or code reference whose case differs from the shipped file (`Error.png` vs `error.png`) logs `Material file not found` or a `FileNotFoundException` on Linux and loads on Windows. Sweep every asset reference for exact case and subfolder.

## PNG gamma

Unity 2017.4's runtime `Texture2D.LoadImage` applies a PNG's `gAMA` or `sRGB` chunk against an assumed display gamma of 2.0 (each channel value v, scaled to 0-1, becomes v^(1/(gAMA x 2.0)), so the usual gAMA of 1/2.2 or an `sRGB` chunk gives v^1.1), ignores `iCCP`, and logs nothing. A sheet saved with either chunk, as Aseprite does by default (`sRGB`), draws darker than authored, while a copy with both chunks stripped draws at its file values.

## Custom shaders

- A custom shader ships as an AssetBundle built with a Unity 2017.4 editor in batch mode. 2017.4.7f1 matches the player; bundles from a later 2017.4 patch load too.
- Build one bundle per platform, chosen at run time by `Application.platform` and compiled for that player's graphics APIs: StandaloneWindows64 for Direct3D11, the Windows player's only API; StandaloneLinux64 for OpenGLCore and Vulkan. Each target other than the editor's own OS needs its build-support module, and the Linux editor tarball, published for 2017.4.6f1 and later, holds only Linux support.
- Batch mode exits 0 and still writes the bundle when a shader fails to compile, so the build script must fail on a `Shader error in` log line.
