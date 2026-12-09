# Game Runtime

## Mono version

Broforce runs Unity's legacy Mono fork, not MonoBleedingEdge: `libmono.so` reports 2.6.5, built from Unity-Technologies/mono's `unity-2017.4` branch, the same in the GOG and Steam builds. Desktop Mono (mcs, mono 6.x) differs from it on reflection (Unity's `Type.InvokeMember` finds instance methods without `BindingFlags.Instance`, where desktop Mono throws `MissingMethodException`; `GetMethods` order), on exception filters and on which assemblies it segfaults on: verify reflection, IL and crash behavior in the game, not in an out-of-game harness.

## Mods built against an older library

Mono binds a method's callees when it JITs the method, so a mod compiled against an older library fails late and narrowly:

- A changed public signature, even an added trailing optional parameter that keeps source compiling, throws `MissingMethodException` at the first call of the caller, before and outside the caller's own try block: a try/catch around the old call protects nothing, and in a Unity message such as `Awake` it fires before the body runs.
- A type the loaded dependency lacks fails only the methods that use it.
- A member that became internal or private throws `MethodAccessException` or `FieldAccessException`.
- Any of these thrown from a Harmony patch method fires inside the vanilla method it patches, taking that method down.

## Reflection that ends the game

- Walking every member of every loaded assembly can abort the game with `implement type compare for 1b!`: Mono 2.6.5 caches the first function-pointer `Type` and aborts on the second request. UMM's `0Harmony.dll` 2.3.6 declares members with a function-pointer type in their signature (in structs such as `InvokeCompileMethodPtr` and `InvokeAllocMemPtr`, and in `MonoMod.Utils.Helpers`) or their locals. The request comes through a method's `Attributes` or return type, `GetParameters`, a field or property type, or `GetMethodBody().LocalVariables`; `Name`, `MetadataToken`, `MethodHandle` and `GetGenericArguments` are safe.
- Reflection on a method whose signature names an assembly the game doesn't ship (Newtonsoft's `JsonConvert` XNode overloads, which need System.Xml.Linq) can end the game natively instead of throwing: `GetParameters()`, invoking it, `IsGenericMethod`, `ContainsGenericParameters`, `GetGenericArguments`, `MakeGenericMethod` and a property's `GetIndexParameters` all do, as does string-formatting a constructor or getter-less property with such a signature.
- Invoking a generic method through reflection with a type argument outside its constraint kills the game natively instead of throwing.
- `MethodBase.GetMethodBody()` on the runtime method object of a Reflection.Emit method (a `DynamicMethod` stack frame's `GetMethod()`, or a method of an `AssemblyBuilder`) aborts the game natively in `mono_method_body_get_object` (the native Linux player's `Receiving unhandled NULL exception` or a failed `idx < t->rows` assertion), with no managed exception. On the `DynamicMethod` object itself it throws `NotSupportedException`. Reading `Exception.StackTrace` or `ToString()` never calls it and is safe.

## Probing a mod DLL

Never probe a mod's DLL inside the game by forcing its methods to compile: `MethodHandle.GetFunctionPointer()` runs each type's static constructor, which poisons the type; `MethodBase.GetMethodBody()` aborts the process natively for a method that touches an absent assembly; `RuntimeHelpers.PrepareMethod` does nothing. Read the IL and references from the DLL's bytes with dnlib or Cecil instead.

- Mono's `monodis` aborts or segfaults on most mod DLLs, RocketLib and BroMakerLib included, while `ikdasm` disassembles those but fails on `0Harmony.dll`, which `monodis` handles.
- An integer `const` is inlined into its callers as an `ldc.i4` literal, so a byte search for the declaring type's name misses uses of its constants.
