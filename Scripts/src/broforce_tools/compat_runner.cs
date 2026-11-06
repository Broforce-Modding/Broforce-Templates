using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text;

internal sealed class RunnerFailure : Exception
{
    public RunnerFailure(string message) : base(message)
    {
    }
}

internal static class CompatRunner
{
    private const string ScannerTypeName = "RocketLib.Utils.ReferenceScanner";

    private static Assembly dnlib;

    private static int Main()
    {
        var utf8 = new UTF8Encoding(false);
        Console.SetOut(new StreamWriter(Console.OpenStandardOutput(), utf8) { AutoFlush = true, NewLine = "\n" });
        Console.SetError(new StreamWriter(Console.OpenStandardError(), utf8) { AutoFlush = true, NewLine = "\n" });

        try
        {
            using (var input = new StreamReader(Console.OpenStandardInput(), utf8))
            {
                Run(input);
            }
            return 0;
        }
        catch (RunnerFailure ex)
        {
            Console.Error.WriteLine(ex.Message);
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine("Compatibility runner failed: " + Describe(ex));
        }
        return 1;
    }

    private static void Run(TextReader input)
    {
        string scannerPath = null;
        string dnlibPath = null;
        var libraries = new List<string>();
        var game = new List<string>();
        var mods = new List<string[]>();

        string line;
        while ((line = input.ReadLine()) != null)
        {
            string[] fields = line.Split('\t');
            switch (fields[0])
            {
                case "scanner":
                    scannerPath = fields[1];
                    break;
                case "dnlib":
                    dnlibPath = fields[1];
                    break;
                case "lib":
                    libraries.Add(fields[1]);
                    break;
                case "game":
                    game.Add(fields[1]);
                    break;
                case "mod":
                    mods.Add(fields);
                    break;
            }
        }

        if (scannerPath == null || dnlibPath == null)
        {
            throw new RunnerFailure("The runner needs a scanner line and a dnlib line");
        }

        AppDomain.CurrentDomain.AssemblyResolve += (sender, args) =>
            new AssemblyName(args.Name).Name == "dnlib" ? dnlib : null;
        dnlib = Load(dnlibPath);

        // GetType, not GetTypes: RocketLib's Unity types can't load here
        Type scannerType = Load(scannerPath).GetType(ScannerTypeName, false);
        if (scannerType == null)
        {
            throw new RunnerFailure(scannerPath + " has no ReferenceScanner");
        }

        ConstructorInfo constructor = scannerType.GetConstructor(new[] { typeof(string[]), typeof(string[]) });
        MethodInfo scan = scannerType.GetMethod("Scan", new[] { typeof(string) });
        if (constructor == null || scan == null)
        {
            throw new RunnerFailure(scannerPath + " has a ReferenceScanner without the expected constructor or Scan method");
        }

        object scanner = constructor.Invoke(new object[] { libraries.ToArray(), game.ToArray() });
        try
        {
            foreach (string[] mod in mods)
            {
                WriteResult(mod[1], Scan(scan, scanner, mod[2], mod[1]));
            }
        }
        finally
        {
            ((IDisposable)scanner).Dispose();
        }
    }

    private static Assembly Load(string path)
    {
        try
        {
            return Assembly.Load(File.ReadAllBytes(path));
        }
        catch (Exception ex)
        {
            throw new RunnerFailure("Could not load " + path + ": " + Describe(ex));
        }
    }

    private static object Scan(MethodInfo scan, object scanner, string path, string label)
    {
        try
        {
            return scan.Invoke(scanner, new object[] { path });
        }
        catch (TargetInvocationException ex)
        {
            Write("error", label, Describe(ex));
            return null;
        }
    }

    private static void WriteResult(string label, object result)
    {
        if (result == null)
        {
            return;
        }

        if (!(bool)Get(result, "Checked") || (bool)Get(result, "Unreadable"))
        {
            Write("error", label, (string)Get(result, "UncheckedReason"));
            return;
        }

        foreach (object missing in (IEnumerable)Get(result, "Missing"))
        {
            var sites = new List<string>();
            foreach (object site in (IEnumerable)Get(missing, "UsedIn"))
            {
                sites.Add(Clean((string)site));
            }
            Write("missing", label, (string)Get(missing, "Library"), (string)Get(missing, "Target"), string.Join(";", sites.ToArray()));
        }

        foreach (object unresolved in (IEnumerable)Get(result, "Unresolved"))
        {
            Write("unresolved", label, (string)unresolved);
        }
    }

    private static object Get(object target, string name)
    {
        PropertyInfo property = target.GetType().GetProperty(name);
        if (property == null)
        {
            throw new RunnerFailure(target.GetType().FullName + " has no " + name);
        }
        return property.GetValue(target, null);
    }

    private static void Write(params string[] fields)
    {
        for (int i = 0; i < fields.Length; i++)
        {
            fields[i] = Clean(fields[i]);
        }
        Console.Out.WriteLine(string.Join("\t", fields));
    }

    private static string Clean(string value)
    {
        return (value ?? string.Empty).Replace('\t', ' ').Replace('\r', ' ').Replace('\n', ' ');
    }

    private static string Describe(Exception ex)
    {
        Exception cause = ex is TargetInvocationException && ex.InnerException != null ? ex.InnerException : ex;
        return cause.GetType().Name + ": " + cause.Message;
    }
}
