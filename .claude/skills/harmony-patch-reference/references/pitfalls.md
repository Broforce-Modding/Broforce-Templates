# Harmony Pitfalls

## Patches that miss calls or targets

- A patch on a short, simple method (under about 20 bytes of IL, no exception handlers, not virtual) can silently miss calls: Mono's JIT inlines such callees into callers compiled earlier, and Harmony compiles a patched caller's replacement with every not-yet-patched short callee inlined. Harmony marks patched methods no-inline, so patch the short targets first, then give each caller a patch of its own (an empty prefix is enough) so Harmony recompiles the caller with a call to the patched target.
- `[HarmonyPatch]` only finds methods the named class itself declares: a method it inherits fails to apply. Patch the class that declares it and filter by the instance's type (`__instance is Rambro`).

## Traverse writes into structs

A `Traverse` chained past a struct-typed field or property (`Vector2`, `Vector3`, `Color`) works on a boxed copy, so `Traverse.Create(obj).Field("dir").Field("x").SetValue(1f)` changes the copy and leaves the field unchanged with no error. Read the struct, change it, and set the whole field back: `Traverse.Create(obj).Field("dir").SetValue(dir)`.

## Exception clauses in patched methods

Harmony 2.x copies a method's exception clauses wrongly: catch clauses that share one try are emitted as nested trys, so the later catch also catches exceptions thrown in the earlier handler, and an exception filter's handler block is never started. The game has no exception filters, and its only methods with sibling catch clauses are Lidgren's `NetPeer.SendMTUPacket` and `NetPeer.SendPacket`.

## Patched methods in stack traces

A game method with Harmony patches appears in a stack trace as `(wrapper dynamic-method) MonoMod.Utils.DynamicMethodDefinition.<Namespace.Class>.<Method>_Patch<N>`; Unity's player-log trace of an unhandled exception writes `DynamicMethodDefinition:` with a colon. N counts the prefixes, postfixes and finalizers from every mod, but not transpilers. The original's own frame is absent because Harmony copies its code into the wrapper, so the frame above the wrapper, if any, is a patch or a game method it called.
