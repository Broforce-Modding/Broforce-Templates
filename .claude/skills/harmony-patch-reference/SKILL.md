---
name: harmony-patch-reference
description: Harmony 2 patch syntax and pitfalls for Broforce mods — prefixes, postfixes, injected parameters such as __instance, __result and ___fields, patch priority, transpilers with CodeMatcher, finalizers, and Traverse. Use whenever writing, reading, reviewing or debugging a Harmony patch or a [HarmonyPatch] class in a Broforce mod, including a patch that doesn't apply, never runs, misses some calls, fails with an IL error, or crashes only the game's Windows build; whenever reading a stack trace, in the UMM log or the player log, with DynamicMethodDefinition _Patch<N> frames; whenever writing a field through Traverse; and when choosing or updating the Harmony version a mod builds or runs against, even when Harmony isn't named.
---

# Harmony Patch Reference

Players run Harmony 2.3.6, the version Thunderstore's UMM package ships, and mods compile against it: use no Harmony API added in a later release, and rely on no later Harmony, which doesn't run on Broforce.

```csharp
[HarmonyPatch(typeof(TargetClass), "MethodName")]
static class TargetClass_MethodName_Patch
{
    static bool Prefix(/* parameters */) { return true; }
    static void Postfix(/* parameters */) { }
}
```

For an overloaded method, add the parameter types: `[HarmonyPatch(typeof(TargetClass), "MethodName", new Type[] { typeof(Param1), typeof(Param2) })]`.

## Prefix and Postfix

- A prefix returning `false` skips the original and every later prefix except a never-skipped one: a `void` prefix whose parameters are all value types (no `ref` or `out`), `__instance`, `__originalMethod` or `__state`. Any reference-type parameter, `__args` included, makes a prefix skippable.
- To replace the result without running the original, set `ref __result` in a prefix and return `false`.
- Postfixes and finalizers run even when a prefix skipped the original.

## Injected Parameters

Declare only the parameters the patch uses, in any order.

| Parameter | Type | Meaning |
|-----------|------|---------|
| `__instance` | the patched class | The instance; null for a static method |
| `__result` | the return type, or a type assignable from it | The return value; `ref` to change it. In a prefix it holds the type's default |
| `__state` | any | Set by the prefix (`out` or `ref`), read by the postfix; both must be in the same class |
| `___fieldName` | the field's type | The instance's field `fieldName`, private included; `ref` to write it |
| `__args` | `object[]` | Every argument; writing an element changes that argument, no `ref` needed |
| `__originalMethod` | `MethodBase` | The method this patch is applied to; it cannot be called |
| `__runOriginal` | `bool` | Read-only: whether the original will run (prefix) or ran (postfix) |
| `__exception` | `Exception` | Finalizers only: the thrown exception, or null |

An original argument is injected by its name, or as `__n` for zero-based index `n`. Its type must be assignable from the argument's (`object` always is); `ref` changes the argument.

## Patch Order

Patches on one method run in descending priority; `[HarmonyPriority(Priority.First)]` (800) runs ahead of the default `Priority.Normal` (400). `[HarmonyBefore("<harmony id>")]` and `[HarmonyAfter("<harmony id>")]` order against another mod's Harmony instance. These go on the patch method or class.

BroMakerLib prefixes `ProjectileController.SpawnGrenadeLocally` and the three `SpawnProjectileLocally` overloads (for a custom projectile prefab, `ICustomProjectile`), and `SpawnGrenadeOverNetwork` and `SpawnProjectileOverNetwork` (for any prefab neither on the game's spawn list nor a BroMakerLib copy of one on it). In those cases they spawn the projectile, set `__result` and return `false` at default priority, so a skippable default-priority prefix in a mod loading after BroMakerLib never runs. To observe those spawns, give the prefix `[HarmonyPriority(Priority.First)]`, or use a postfix: it gets the spawned object in `__result`, and `__runOriginal` tells which path produced it.

## Transpilers

A transpiler rewrites the original's IL, and runs again on the original IL whenever any patch on that method is added or removed, so static state, counters or logging in it repeat when another mod patches the method. Use one only for code mid-method that a prefix or postfix can't reach. Its parameters are matched by type: `IEnumerable<CodeInstruction>` (required), `ILGenerator`, `MethodBase` (the original).

Match against the method's IL, not decompiled C#: the compiler reorders conditions and moves branch bodies.

- With a [Broforce-Source](https://github.com/Broforce-Modding/Broforce-Source) clone whose `decompile.py` has run, read it from `Source/Assembly-CSharp.il`: search for `end of method <Type>::<Method>` at the end of a line; the method's IL runs from the `.method` line above that marker down to it. The repo's root `AGENTS.md` gives how types, constructors and accessors are named in the marker. `<Type>` carries no namespace or outer type, so several types can share a marker: take the match whose nearest unindented `.class` line above names the top-level type, with its namespace, that holds the patched method (for a coroutine's iterator, its outer type). A coroutine's code is in the `MoveNext` of the nested iterator type that the coroutine method's own IL creates with `newobj`.
- Otherwise open the game's `Assembly-CSharp.dll` from `libs/` in ILSpy or dnSpy and switch the view to IL.

```csharp
static IEnumerable<CodeInstruction> Transpiler(IEnumerable<CodeInstruction> instructions, ILGenerator generator)
{
    FieldInfo playerNumField = AccessTools.Field(typeof(NetworkedUnit), "_playerNum");
    if (playerNumField == null) return instructions;

    var codeMatcher = new CodeMatcher(instructions, generator);
    codeMatcher.MatchStartForward(
        new CodeMatch(OpCodes.Ldarg_0),
        new CodeMatch(i => i.Calls(someMethod))
    );
    if (!codeMatcher.IsValid) return instructions;

    // if (this._playerNum >= 0) skip the section
    Label skipLabel = generator.DefineLabel();
    codeMatcher.InsertAndAdvance(
        new CodeInstruction(OpCodes.Ldarg_0).MoveLabelsFrom(codeMatcher.Instruction),
        new CodeInstruction(OpCodes.Ldfld, playerNumField),
        new CodeInstruction(OpCodes.Ldc_I4_0),
        new CodeInstruction(OpCodes.Bge, skipLabel)
    );
    codeMatcher.Advance(sectionLength);
    codeMatcher.Labels.Add(skipLabel);
    return codeMatcher.InstructionEnumeration();
}
```

- `MatchStartForward` leaves the position on the match's first instruction; when nothing matched, `IsValid` is false: return the instructions unchanged. Do the same when any `FieldInfo` or `MethodInfo` is null.
- `Insert` leaves the position on the first inserted instruction; `InsertAndAdvance` on the instruction that was current.
- `Labels` is the current instruction's label list; a branch to a label jumps to its instruction.
- A skipped section must leave the evaluation stack as it found it. For an unconditional skip, insert `OpCodes.Br`.
- Labels on the section's first instruction stay on it unless moved with `MoveLabelsFrom`, so a jump to one of them bypasses the inserted check.
- A call to an inherited method targets its base-class declaration: take the `MethodInfo` from the declaring class.
- `AccessTools.Field` returns null for a property's name. A property compiles to `get_`/`set_` methods and its backing field has its own name, shown by the decompiled getter: `NetworkedUnit.playerNum` reads `_playerNum`. Get the getter with `AccessTools.PropertyGetter`.

## Finalizers

A finalizer wraps the original and every other patch in a try/catch and always runs. It takes a postfix's parameters plus `__exception`. Returning `Exception` controls what is thrown: `null` suppresses, `__exception` rethrows. A `void` finalizer only observes.

For code guaranteed to run at a method's start, use a never-skipped prefix.

## Struct Returns on Windows

On Broforce's Windows build, under Proton too, any patch on an instance method that returns a struct whose size isn't 1, 2, 4 or 8 bytes gets a wrong `__instance`, and each call writes its return value over the object, corrupting memory and crashing the game; unpatching doesn't undo it.

A mod that patches such a method requires RocketLib 2.5.0 or later, which corrects this when it loads:

- `"RocketLib-2.5.0"` in `Info.json`'s `Requirements`.
- `RocketLib-RocketLib-2.5.0` in `manifest.json`'s `dependencies`.

## Debugging

- **Mod logs `Not loaded.` after an exception from `PatchAll`:** a patch class failed, and `PatchAll` applied none of the classes after it. `Undefined target method for patch method`: the name or overload `Type[]` matches nothing, or the class only inherits the method (patch the declaring class). `Parameter "x" not found in method`: an injected name matches no argument and no special name.
- **A patch never runs and nothing is logged:** `PatchAll` silently skips a class with no class-level Harmony attribute, never examining its methods' `[HarmonyPatch]`, and in a patch class drops, with no exception, a method neither named `Prefix`, `Postfix`, `Transpiler`, `Finalizer` or `ReversePatch` nor carrying the matching `Harmony<Type>` attribute (a method named `Patch` with only `[HarmonyPatch]`). `Harmony.GetPatchInfo(method)` returns null for a method never patched since launch (empty lists once every patch is removed), and `CreateClassProcessor(type).Patch()` returns null for a class with no class-level Harmony attribute (an empty list when its `Prepare` returns false).
- **`Wrong null argument: ldfld NULL`:** a null `FieldInfo` reached `CodeInstruction`: a property's name given to `AccessTools.Field`, or a field declared on a subclass of the type passed, or on an unrelated class.
- **`IL Compile Error`**, or `InvalidProgramException` with `Invalid IL code in …`: an unbalanced stack or an opcode with the wrong operand type.
- **``ArgumentException: Label #N is not marked in method `…'``** at patch time, possibly inside a `TargetInvocationException`: a label from `DefineLabel` was never added to an instruction's `labels`.

## References

- [references/pitfalls.md](references/pitfalls.md): a patch that misses some calls or targets an inherited method, a write through `Traverse`, a patched method with several catch clauses or an exception filter, a stack trace with `DynamicMethodDefinition` `_Patch<N>` frames.
