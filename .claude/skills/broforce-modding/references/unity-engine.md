# Unity Engine Behavior

## Serialized values

- A serialized field's live value is the one set on its prefab or scene object, not the C# initializer in the decompiled source, and `Awake` can overwrite it again: Brochete's `knifeSpraySpeed` reads 320 in source and 400 on the prefab, and a field with no initializer may be set only on the prefab (the Rambro prefab sets `useNewFrames` true). Read the live value (inspector tooling, the prefab, or extracted game data) before copying a decompiled default, and take a field the class mutates at run time from the prefab asset, not a live scene object.
- A custom component added with `AddComponent` to an instantiated vanilla bro prefab starts every field at its C# default: values serialized only on the prefab (`canUnFreeze`, `specialGrenade`, layout flags, parachute) are lost unless copied from the vanilla component beside it.

## Draw order at equal depth

Renderers at identical depth with the same shader (`Unlit/Depth Cutout With ColouredImage`: `ZTest Less`, `ZWrite On`, queue Background), sorting layer and sorting order draw in ascending order of the low 12 bits of their materials' instance ids, and the first drawn wins. Bro Caesar's minigun, whose run-time material `TestVanDammeAnim.Awake` makes right after the body's, draws in front of his body, while Broney Ross's gun, 0.01 nearer through its sprite offset, never ties. No other vanilla bro's body and gun tie at idle.

## FindObjectOfType cost

The engine's object-id table never reuses a destroyed object's slot, so it only grows over a launch, and every `FindObjectOfType` or `FindObjectsOfType` call walks all of it: about 2 ms at launch, about 15 ms after some 126 level loads. The game's singleton getters, such as `HeroController.Instance` and `GameModeController.Instance`, search on every read while no instance exists. Only relaunching the game shrinks the table: cache what you look up instead of searching every frame.

## Screen captures

`ScreenCapture.CaptureScreenshot` keeps one pending request per frame and writes only the frame's last one, dropping the earlier ones with no error, so code that requests a capture every frame makes every other caller's capture vanish. Read the frame yourself, with `Texture2D.ReadPixels` after `WaitForEndOfFrame` or by rendering the screen cameras into a `RenderTexture`, not with a back-buffer read during the GUI repaint.

## Reading texture pixels

- `GetPixels`/`GetPixels32` on a texture whose pixels were written only on the GPU (a `new Texture2D` filled by `Graphics.ConvertTexture`, as RocketLib's `ResourcesController.GetTexture`, `CreateMaterial` and `CreateTexture` do unless `CreateTexture` is passed `readable: true`) return one flat color without throwing, and Unity 2017.4 has no `Texture.isReadable` to test first, so game code that reads a mod texture's pixels (the level generator's `Layout`) gets wrong colors.
- The game's own sheets are mostly imported non-readable, and `GetPixels` on them throws `UnityException: Texture '…' is not readable`: export them by blitting into a RenderTexture and reading that back.

## Full-screen effects and time slow

Put a full-screen post effect for a bro or mod on the game's effects camera, `CameraController.instance.effectsamera` (depth 6, clearing depth only): an `OnRenderImage` there covers the whole level but not the HUD, which the UI cameras at depth 10 and 25 draw afterward. That camera already carries the time-slow color grade (`ColorShiftController.specialEffectScript`, an `AmplifyColorEffect`) and the flash, vignette and bloom effects. `ColorShiftController.SlowTimeEffect` only blends that grade in; a real world slow needs `HeroController.TimeBroBoost` (`Time.timeScale` 0.35), which `HeroController.AllBrosUseSteroids` calls beside it.
