// F4Forge.Records: the records worker of Fallout 4 Forge. JSON request on stdin (or a file path as the
// first argument), JSON result on stdout. Verbs: find, show, override, new, conflicts, overlap, index,
// validate, patch (a plan of override/new/set/add/remove operations), merge-leveled (leveled-list merge).
// It never writes into the game folder: override/new write only the target plugin the caller names.
using System.Reflection;
using System.Text.Json;
using System.Text.Json.Nodes;
using Mutagen.Bethesda;
using Mutagen.Bethesda.Fallout4;
using Mutagen.Bethesda.Plugins;
using Mutagen.Bethesda.Plugins.Aspects;
using Mutagen.Bethesda.Plugins.Binary.Parameters;
using Mutagen.Bethesda.Plugins.Cache;
using Mutagen.Bethesda.Plugins.Records;

internal static class Program
{
    private const string Version = "0.2.0";

    private static int Main(string[] args)
    {
        string text = args.Length > 0 && args[0] != "-" ? File.ReadAllText(args[0]) : Console.In.ReadToEnd();
        JsonObject result;
        int code = 0;
        try
        {
            var req = JsonNode.Parse(text)?.AsObject() ?? throw new Failure("request is not a JSON object");
            var verb = Str(req, "verb") ?? throw new Failure("request has no verb");
            result = verb switch
            {
                "version" => new JsonObject { ["worker"] = Version, ["mutagen"] = typeof(Fallout4Mod).Assembly.GetName().Version?.ToString() },
                "find" => Find(req),
                "show" => Show(req),
                "override" => Override(req),
                "new" => New(req),
                "conflicts" => Conflicts(req),
                "overlap" => Overlap(req),
                "index" => Index(req),
                "validate" => Validate(req),
                "patch" => Patch(req),
                "merge-leveled" => MergeLeveled(req),
                _ => throw new Failure($"unknown verb {verb}")
            };
            if (result["ok"] is JsonValue okv && okv.GetValue<bool>() == false) code = 1;
        }
        catch (Failure f)
        {
            result = new JsonObject { ["ok"] = false, ["error"] = f.Message, ["fix"] = f.Fix };
            code = 2;
        }
        catch (Exception e)
        {
            result = new JsonObject { ["ok"] = false, ["error"] = $"worker exception: {e.GetType().Name}: {e.Message}", ["trace"] = e.StackTrace?.Split('\n').Take(6).Aggregate("", (a, b) => a + b.Trim() + " | ") };
            code = 3;
        }
        Console.OutputEncoding = System.Text.Encoding.UTF8;
        Console.WriteLine(result.ToJsonString(new JsonSerializerOptions { WriteIndented = false }));
        return code;
    }

    private sealed class Failure(string message, string fix = "") : Exception(message)
    {
        public string Fix { get; } = fix;
    }

    private static string? Str(JsonObject o, string k) => o[k] is JsonValue v && v.TryGetValue<string>(out var s) ? s : null;
    private static int Int(JsonObject o, string k, int d) => o[k] is JsonValue v && v.TryGetValue<int>(out var i) ? i : d;
    private static bool Bool(JsonObject o, string k) => o[k] is JsonValue v && v.TryGetValue<bool>(out var b) && b;

    // --- record type registry (signature <-> getter interface), built by reflection over generated registrations

    private static readonly Lazy<List<(string Sig, Type Getter, Type? Setter)>> Types = new(() =>
    {
        var list = new List<(string, Type, Type?)>();
        foreach (var t in typeof(Fallout4Mod).Assembly.GetTypes())
        {
            if (!t.Name.EndsWith("_Registration")) continue;
            var trig = t.GetField("TriggeringRecordType", BindingFlags.Public | BindingFlags.Static);
            var getter = t.GetField("GetterType", BindingFlags.Public | BindingFlags.Static)?.GetValue(null) as Type;
            var setter = t.GetField("SetterType", BindingFlags.Public | BindingFlags.Static)?.GetValue(null) as Type;
            if (trig == null || getter == null || !typeof(IMajorRecordGetter).IsAssignableFrom(getter)) continue;
            var sig = trig.GetValue(null)?.ToString();
            if (string.IsNullOrEmpty(sig) || sig.Length != 4) continue;
            list.Add((sig, getter, setter));
        }
        return list;
    });

    private static Type GetterFor(string sig) =>
        Types.Value.FirstOrDefault(x => x.Sig.Equals(sig, StringComparison.OrdinalIgnoreCase)).Getter
        ?? throw new Failure($"unknown record type {sig}", "use a 4-letter signature such as WEAP, ARMO, MISC, QUST");

    private static string SigOf(IMajorRecordGetter r)
    {
        foreach (var (sig, getter, _) in Types.Value)
            if (getter.IsInstanceOfType(r) && getter.Name == "I" + r.GetType().Name.Replace("BinaryOverlay", "") + "Getter") return sig;
        foreach (var (sig, getter, _) in Types.Value)
            if (getter.IsInstanceOfType(r)) return sig;
        return "????";
    }

    // --- load order

    private static List<IFallout4ModGetter> LoadMods(JsonObject req, out string dataFolder)
    {
        dataFolder = Str(req, "data_folder") ?? throw new Failure("data_folder missing");
        var names = req["load_order"]?.AsArray().Select(n => n!.GetValue<string>()).ToList() ?? throw new Failure("load_order missing");
        var mods = new List<IFallout4ModGetter>();
        foreach (var n in names)
        {
            var path = Path.IsPathRooted(n) ? n : Path.Combine(dataFolder, n);
            if (!File.Exists(path)) throw new Failure($"plugin not found: {path}");
            mods.Add(Fallout4Mod.CreateFromBinaryOverlay(path, Fallout4Release.Fallout4));
        }
        return mods;
    }

    private static JsonObject Brief(IMajorRecordGetter r, string? mod = null)
    {
        var o = new JsonObject
        {
            ["formkey"] = r.FormKey.ToString(),
            ["editor_id"] = r.EditorID,
            ["type"] = SigOf(r),
        };
        try
        {
            if (r is ITranslatedNamedGetter tn && tn.Name?.String is string s) o["name"] = s;
            else if (r is INamedGetter nn && nn.Name is string s2) o["name"] = s2;
        }
        catch (Exception) { /* a missing strings file must not stop a search */ }
        if (mod != null) o["plugin"] = mod;
        return o;
    }

    private static FormKey ParseFormKey(string s) =>
        FormKey.TryFactory(s, out var fk) ? fk : throw new Failure($"not a FormKey: {s}", "use <6 hex digits>:<Plugin.esm>, e.g. 004822:Fallout4.esm");

    // --- verbs

    private static JsonObject Find(JsonObject req)
    {
        var mods = LoadMods(req, out _);
        var edid = Str(req, "edid");
        var name = Str(req, "name");
        var type = Str(req, "type");
        var exact = Bool(req, "exact");
        var limit = Int(req, "limit", 50);
        var only = Str(req, "plugin");
        Type? t = type != null ? GetterFor(type) : null;
        var cache = mods.ToImmutableLinkCache();
        var hits = new JsonArray();
        var seen = new HashSet<FormKey>();
        int scanned = 0;
        foreach (var mod in mods)
        {
            if (only != null && !mod.ModKey.FileName.String.Equals(only, StringComparison.OrdinalIgnoreCase)) continue;
            var recs = t != null ? mod.EnumerateMajorRecords(t) : mod.EnumerateMajorRecords();
            foreach (var r in recs)
            {
                scanned++;
                if (edid != null)
                {
                    var e = r.EditorID ?? "";
                    if (exact ? !e.Equals(edid, StringComparison.OrdinalIgnoreCase) : e.IndexOf(edid, StringComparison.OrdinalIgnoreCase) < 0) continue;
                }
                if (name != null)
                {
                    string? nm = null;
                    try { nm = (r as ITranslatedNamedGetter)?.Name?.String ?? (r as INamedGetter)?.Name; } catch (Exception) { }
                    if (nm == null || nm.IndexOf(name, StringComparison.OrdinalIgnoreCase) < 0) continue;
                }
                if (!seen.Add(r.FormKey)) continue;
                var o = Brief(r);
                var chain = new JsonArray();
                foreach (var ctx in cache.ResolveAllContexts(r.FormKey, t ?? typeof(IMajorRecordGetter)))
                    chain.Add(ctx.ModKey.FileName.String);
                o["winning"] = chain.Count > 0 ? chain[0]!.GetValue<string>() : mod.ModKey.FileName.String;
                o["override_chain"] = chain;
                hits.Add(o);
                if (hits.Count >= limit) break;
            }
            if (hits.Count >= limit) break;
        }
        return new JsonObject { ["ok"] = true, ["plugins"] = mods.Count, ["scanned"] = scanned, ["count"] = hits.Count, ["results"] = hits };
    }

    private static JsonObject Show(JsonObject req)
    {
        var mods = LoadMods(req, out _);
        var fk = ParseFormKey(Str(req, "formkey") ?? throw new Failure("formkey missing"));
        var cache = mods.ToImmutableLinkCache();
        if (!cache.TryResolveContext(fk, typeof(IMajorRecordGetter), out var ctx))
            throw new Failure($"{fk} is not in the load order");
        var r = (IMajorRecordGetter)ctx.Record;
        var o = Brief(r, ctx.ModKey.FileName.String);
        o["ok"] = true;
        o["record_flags"] = r.MajorRecordFlagsRaw;
        o["form_version"] = (r as IFallout4MajorRecordGetter)?.FormVersion;
        o["links"] = new JsonArray(r.EnumerateFormLinks().Select(l => (JsonNode)l.FormKey.ToString()).Distinct().Take(200).ToArray());
        o["text"] = r.ToString();
        return o;
    }

    private static Fallout4Mod OpenOrCreate(string path, JsonObject req)
    {
        if (File.Exists(path)) return Fallout4Mod.CreateFromBinary(path, Fallout4Release.Fallout4);
        var light = Bool(req, "light") || path.EndsWith(".esl", StringComparison.OrdinalIgnoreCase);
        var mod = new Fallout4Mod(ModKey.FromFileName(Path.GetFileName(path)), Fallout4Release.Fallout4, 1.0f, null);
        if (light) mod.IsSmallMaster = true;
        if (Bool(req, "master")) mod.ModHeader.Flags |= Fallout4ModHeader.HeaderFlag.Master;
        return mod;
    }

    private static void Write(Fallout4Mod mod, string path, List<IFallout4ModGetter>? lo)
    {
        var dir = Path.GetDirectoryName(Path.GetFullPath(path))!;
        Directory.CreateDirectory(dir);
        // Mutagen checks the file name against the ModKey, so the temp copy keeps the real name in its own folder.
        var tmpDir = Path.Combine(dir, ".f4forge-write-" + Guid.NewGuid().ToString("N")[..8]);
        Directory.CreateDirectory(tmpDir);
        try
        {
            var tmp = Path.Combine(tmpDir, Path.GetFileName(path));
            var p = new BinaryWriteParameters { MastersListOrdering = lo != null ? new MastersListOrderingByLoadOrder(lo.Select(m => m.ModKey)) : MastersListOrderingOption.NoCheck };
            mod.WriteToBinary(tmp, p);
            File.Move(tmp, path, true);
        }
        finally
        {
            Directory.Delete(tmpDir, true);
        }
    }

    private static JsonObject Override(JsonObject req)
    {
        var mods = LoadMods(req, out _);
        var target = Str(req, "target") ?? throw new Failure("target plugin path missing");
        var fk = ParseFormKey(Str(req, "formkey") ?? throw new Failure("formkey missing"));
        var cache = mods.ToImmutableLinkCache();
        if (!cache.TryResolveContext(fk, typeof(IMajorRecordGetter), out var ctx))
            throw new Failure($"{fk} is not in the load order");
        var mod = OpenOrCreate(target, req);
        if (mod.ModKey == fk.ModKey) throw new Failure("the target plugin owns this record; edit it directly");
        var rec = (IMajorRecordGetter)ctx.Record;
        var copy = rec.DeepCopy();
        var group = mod.GetTopLevelGroup(copy.GetType().GetInterfaces().First(i => i.Name == "I" + copy.GetType().Name));
        group.AddUntyped(copy);
        Write(mod, target, mods);
        return new JsonObject { ["ok"] = true, ["target"] = target, ["override"] = Brief(copy), ["from"] = ctx.ModKey.FileName.String };
    }

    private static JsonObject New(JsonObject req)
    {
        var target = Str(req, "target") ?? throw new Failure("target plugin path missing");
        var sig = Str(req, "type") ?? throw new Failure("type missing");
        var edid = Str(req, "edid") ?? throw new Failure("edid missing");
        List<IFallout4ModGetter>? lo = req["load_order"] != null ? LoadMods(req, out _) : null;
        var mod = OpenOrCreate(target, req);
        if (mod.EnumerateMajorRecords().Any(r => edid.Equals(r.EditorID, StringComparison.OrdinalIgnoreCase)))
            throw new Failure($"EditorID {edid} already exists in {Path.GetFileName(target)}");
        var getter = GetterFor(sig);
        var setter = Types.Value.First(x => x.Getter == getter).Setter ?? throw new Failure($"{sig} has no setter type");
        var group = mod.GetTopLevelGroup(setter);
        var light = ((IModFlagsGetter)mod).IsSmallMaster || target.EndsWith(".esl", StringComparison.OrdinalIgnoreCase);
        var floor = Int(req, "floor", 0x800);
        var next = Math.Max(mod.ModHeader.Stats.NextFormID, (uint)floor);
        var used = mod.EnumerateMajorRecords().Where(r => r.FormKey.ModKey == mod.ModKey).Select(r => r.FormKey.ID).ToHashSet();
        while (used.Contains(next)) next++;
        if (light && next > 0xFFF) throw new Failure("no free light-plugin FormID left (max 0xFFF)", "split the plugin or drop the ESL flag");
        var fk = new FormKey(mod.ModKey, next);
        var concrete = typeof(Fallout4Mod).Assembly.GetType(setter.Namespace + "." + setter.Name.Substring(1))
            ?? throw new Failure($"no concrete class for {setter.Name}");
        var rec = (IMajorRecord)System.Activator.CreateInstance(concrete, fk, Fallout4Release.Fallout4)!;
        rec.EditorID = edid;
        var script = Str(req, "script");
        if (rec is Quest quest)
        {
            if (script != null)
            {
                quest.VirtualMachineAdapter = new QuestAdapter();
                quest.VirtualMachineAdapter.Scripts.Add(new ScriptEntry { Name = script });
            }
            if (Bool(req, "start_enabled"))
            {
                quest.Data ??= new QuestData();
                quest.Data.Flags |= Quest.Flag.StartGameEnabled;
            }
        }
        else if (script != null)
        {
            throw new Failure($"attaching a script on create is supported for QUST here, not {sig}", "attach it in the Creation Kit or override the record");
        }
        group.AddUntyped(rec);
        mod.ModHeader.Stats.NextFormID = next + 1;
        Write(mod, target, lo);
        return new JsonObject { ["ok"] = true, ["target"] = target, ["record"] = Brief(rec), ["light"] = light, ["object_id"] = $"{next:X6}" };
    }

    private static JsonObject Conflicts(JsonObject req)
    {
        var mods = LoadMods(req, out _);
        var plugin = Str(req, "plugin") ?? throw new Failure("plugin missing");
        var limit = Int(req, "limit", 200);
        var idx = mods.FindIndex(m => m.ModKey.FileName.String.Equals(plugin, StringComparison.OrdinalIgnoreCase));
        if (idx < 0) throw new Failure($"{plugin} is not in the load order");
        var later = mods.Skip(idx + 1).ToList();
        var mine = mods[idx].EnumerateMajorRecords().Select(r => r.FormKey).ToHashSet();
        var hits = new JsonArray();
        int total = 0;
        foreach (var m in later)
            foreach (var r in m.EnumerateMajorRecords())
                if (mine.Contains(r.FormKey))
                {
                    total++;
                    if (hits.Count < limit) { var o = Brief(r, m.ModKey.FileName.String); hits.Add(o); }
                }
        return new JsonObject { ["ok"] = true, ["plugin"] = plugin, ["records"] = mine.Count, ["overridden_later"] = total, ["results"] = hits };
    }

    // EditorID index of the whole load order, written as JSON lines (winning override per FormKey).
    private static JsonObject Index(JsonObject req)
    {
        var mods = LoadMods(req, out _);
        var outPath = Str(req, "out") ?? throw new Failure("out path missing");
        var win = new Dictionary<FormKey, (string Edid, string Sig, string Mod)>();
        long scanned = 0;
        foreach (var mod in mods)
        {
            var name = mod.ModKey.FileName.String;
            foreach (var r in mod.EnumerateMajorRecords())
            {
                scanned++;
                string? e;
                try { e = r.EditorID; } catch (Exception) { e = null; }
                if (string.IsNullOrEmpty(e)) continue;
                win[r.FormKey] = (e, SigOf(r), name);
            }
        }
        Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(outPath))!);
        using (var w = new StreamWriter(outPath, false, new System.Text.UTF8Encoding(false)))
        {
            foreach (var (fk, v) in win)
                w.WriteLine(new JsonObject { ["edid"] = v.Edid, ["formkey"] = fk.ToString(), ["type"] = v.Sig, ["winning"] = v.Mod }.ToJsonString());
        }
        return new JsonObject { ["ok"] = true, ["plugins"] = mods.Count, ["scanned"] = scanned, ["records"] = win.Count, ["out"] = outPath };
    }

    // For a plugin outside the load order (a project's build plugin): which installed plugins also override
    // the records it overrides. The target is appended last, as it would load.
    private static JsonObject Overlap(JsonObject req)
    {
        var mods = LoadMods(req, out _);
        var target = Str(req, "target") ?? throw new Failure("target plugin path missing");
        if (!File.Exists(target)) throw new Failure($"plugin not found: {target}", "build it first");
        var mine = Fallout4Mod.CreateFromBinaryOverlay(target, Fallout4Release.Fallout4);
        var all = mods.Where(m => m.ModKey != mine.ModKey).ToList();
        var cache = all.ToImmutableLinkCache();
        var limit = Int(req, "limit", 200);
        var hits = new JsonArray();
        int overrides = 0, contested = 0;
        foreach (var r in mine.EnumerateMajorRecords())
        {
            if (r.FormKey.ModKey == mine.ModKey) continue;
            overrides++;
            var chain = cache.ResolveAllContexts(r.FormKey, typeof(IMajorRecordGetter)).Select(c => c.ModKey.FileName.String).ToList();
            var others = chain.Where(n => !n.Equals(r.FormKey.ModKey.FileName.String, StringComparison.OrdinalIgnoreCase)).ToList();
            if (others.Count == 0) continue;
            contested++;
            if (hits.Count < limit)
            {
                var o = Brief(r);
                o["also_overridden_by"] = new JsonArray(others.Select(x => (JsonNode)x).ToArray());
                o["winning_without_you"] = chain.FirstOrDefault();
                hits.Add(o);
            }
        }
        return new JsonObject { ["ok"] = true, ["target"] = target, ["overrides"] = overrides, ["contested"] = contested, ["results"] = hits };
    }

    private static JsonObject Validate(JsonObject req)
    {
        var mods = LoadMods(req, out var data);
        var target = Str(req, "target") ?? throw new Failure("target plugin path missing");
        if (!File.Exists(target)) throw new Failure($"plugin not found: {target}", "build or create it first");
        var mod = Fallout4Mod.CreateFromBinaryOverlay(target, Fallout4Release.Fallout4);
        var errors = new JsonArray();
        var warnings = new JsonArray();
        var known = mods.Select(m => m.ModKey).ToHashSet();
        foreach (var m in mod.ModHeader.MasterReferences)
            if (!known.Contains(m.Master)) errors.Add(new JsonObject { ["code"] = "MISSING-MASTER", ["message"] = $"master {m.Master} is not in the load order" });
        var all = mods.Where(m => m.ModKey != mod.ModKey).Append(mod).ToList();
        var cache = all.ToImmutableLinkCache();
        var light = ((IModFlagsGetter)mod).IsSmallMaster || target.EndsWith(".esl", StringComparison.OrdinalIgnoreCase);
        var floor = Int(req, "floor", 0x800);
        int records = 0, dangling = 0;
        foreach (var r in mod.EnumerateMajorRecords())
        {
            records++;
            if (r.FormKey.ModKey == mod.ModKey && light && (r.FormKey.ID < floor || r.FormKey.ID > 0xFFF))
                errors.Add(new JsonObject { ["code"] = "LIGHT-RANGE", ["message"] = $"{r.FormKey} ({r.EditorID}) is outside {floor:X3}-FFF" });
            foreach (var l in r.EnumerateFormLinks())
            {
                if (l.IsNull) continue;
                if (!cache.TryResolveIdentifier(l.FormKey, out _))
                {
                    dangling++;
                    if (dangling <= 50) errors.Add(new JsonObject { ["code"] = "DANGLING-LINK", ["message"] = $"{r.FormKey} ({r.EditorID}) links to missing {l.FormKey}" });
                }
            }
        }
        return new JsonObject { ["ok"] = errors.Count == 0, ["target"] = target, ["records"] = records, ["light"] = light, ["dangling_links"] = dangling, ["errors"] = errors, ["warnings"] = warnings };
    }

    // --- patch: a plan of operations applied to one target plugin -------------------------------------------
    // Field paths are Mutagen property names, the same keys Spriggit writes in YAML (BaseDamage, Capacity,
    // Data.Flags, Name). Values: numbers, strings, bools, enum names ("A, B" for flags), FormKeys for links,
    // null to clear a nullable field. add/remove change a list of links (Keywords) or of FormKeys.

    private static JsonObject Patch(JsonObject req)
    {
        var mods = LoadMods(req, out _);
        var target = Str(req, "target") ?? throw new Failure("target plugin path missing");
        var ops = req["operations"]?.AsArray() ?? throw new Failure("operations missing");
        var mod = OpenOrCreate(target, req);
        var cache = mods.Where(m => m.ModKey != mod.ModKey).ToImmutableLinkCache();
        var done = new JsonArray();
        int i = 0;
        foreach (var node in ops)
        {
            i++;
            var op = node?.AsObject() ?? throw new Failure($"operation {i} is not an object");
            var kind = Str(op, "op") ?? throw new Failure($"operation {i} has no op");
            IMajorRecord rec;
            try
            {
                rec = kind switch
                {
                    "override" => EnsureOverride(mod, cache, ParseFormKey(Str(op, "formkey") ?? throw new Failure("formkey missing"))),
                    "edit" => FindInTarget(mod, op),
                    "new" => CreateRecord(mod, op, req),
                    _ => throw new Failure($"unknown op {kind}", "use override, edit or new")
                };
                var changes = new JsonArray();
                if (op["set"] is JsonObject set)
                    foreach (var (path, value) in set) { SetPath(rec, path, value); changes.Add($"set {path}"); }
                // remove before add, so one operation can replace an entry (remove the Reference, add it anew)
                if (op["remove"] is JsonObject rem)
                    foreach (var (path, value) in rem) changes.Add($"remove {path}: {EditList(rec, path, value, false)}");
                if (op["add"] is JsonObject add)
                    foreach (var (path, value) in add) changes.Add($"add {path}: {EditList(rec, path, value, true)}");
                var o = Brief(rec);
                o["op"] = kind;
                o["changes"] = changes;
                done.Add(o);
            }
            catch (Failure f)
            {
                throw new Failure($"operation {i} ({kind}): {f.Message}", f.Fix);
            }
            catch (Exception e) when (e is InvalidOperationException or FormatException or InvalidCastException
                                      or ArgumentException or OverflowException or TargetInvocationException)
            {
                // A value of the wrong type for its field (text for a number, an unknown enum name): a plan
                // error, not a worker bug.
                throw new Failure($"operation {i} ({kind}): {e.GetBaseException().Message}",
                                  "check the value type against the field as f4forge plugin export shows it");
            }
        }
        Write(mod, target, mods);
        return new JsonObject { ["ok"] = true, ["target"] = target, ["operations"] = done.Count, ["results"] = done };
    }

    private static IMajorRecord EnsureOverride(Fallout4Mod mod, ILinkCache<IFallout4Mod, IFallout4ModGetter> cache, FormKey fk)
    {
        var existing = mod.EnumerateMajorRecords().FirstOrDefault(r => r.FormKey == fk);
        if (existing != null) return existing;
        if (mod.ModKey == fk.ModKey) throw new Failure("the target plugin owns this record; use op edit");
        if (!cache.TryResolveContext(fk, typeof(IMajorRecordGetter), out var ctx))
            throw new Failure($"{fk} is not in the load order");
        var copy = ((IMajorRecordGetter)ctx.Record).DeepCopy();
        mod.GetTopLevelGroup(copy.GetType().GetInterfaces().First(x => x.Name == "I" + copy.GetType().Name)).AddUntyped(copy);
        return copy;
    }

    private static IMajorRecord FindInTarget(Fallout4Mod mod, JsonObject op)
    {
        var fks = Str(op, "formkey");
        var edid = Str(op, "edid");
        var r = mod.EnumerateMajorRecords().FirstOrDefault(x =>
            (fks != null && x.FormKey == ParseFormKey(fks)) || (edid != null && edid.Equals(x.EditorID, StringComparison.OrdinalIgnoreCase)));
        return r ?? throw new Failure($"no record {fks ?? edid} in the target plugin", "override or create it first");
    }

    private static IMajorRecord CreateRecord(Fallout4Mod mod, JsonObject op, JsonObject req)
    {
        var sig = Str(op, "type") ?? throw new Failure("type missing");
        var edid = Str(op, "edid") ?? throw new Failure("edid missing");
        var existing = mod.EnumerateMajorRecords().FirstOrDefault(r => edid.Equals(r.EditorID, StringComparison.OrdinalIgnoreCase));
        if (existing != null) return existing; // re-running a plan converges instead of failing
        var getter = GetterFor(sig);
        var setter = Types.Value.First(x => x.Getter == getter).Setter ?? throw new Failure($"{sig} has no setter type");
        var light = ((IModFlagsGetter)mod).IsSmallMaster;
        var floor = Int(req, "floor", 0x800);
        var next = Math.Max(mod.ModHeader.Stats.NextFormID, (uint)floor);
        var used = mod.EnumerateMajorRecords().Where(r => r.FormKey.ModKey == mod.ModKey).Select(r => r.FormKey.ID).ToHashSet();
        while (used.Contains(next)) next++;
        if (light && next > 0xFFF) throw new Failure("no free light-plugin FormID left (max 0xFFF)", "split the plugin or drop the ESL flag");
        var concrete = typeof(Fallout4Mod).Assembly.GetType(setter.Namespace + "." + setter.Name.Substring(1))
            ?? throw new Failure($"no concrete class for {setter.Name}");
        var rec = (IMajorRecord)System.Activator.CreateInstance(concrete, new FormKey(mod.ModKey, next), Fallout4Release.Fallout4)!;
        rec.EditorID = edid;
        mod.GetTopLevelGroup(setter).AddUntyped(rec);
        mod.ModHeader.Stats.NextFormID = next + 1;
        return rec;
    }

    private static (object Owner, PropertyInfo Prop) Walk(object root, string path)
    {
        var parts = path.Split('.');
        object cur = root;
        for (int k = 0; k < parts.Length; k++)
        {
            var p = cur.GetType().GetProperty(parts[k], BindingFlags.Public | BindingFlags.Instance | BindingFlags.IgnoreCase)
                ?? throw new Failure($"{cur.GetType().Name} has no field {parts[k]}", "field names are the keys f4forge plugin export writes");
            if (k == parts.Length - 1) return (cur, p);
            var next = p.GetValue(cur);
            if (next == null)
            {
                var t = Nullable.GetUnderlyingType(p.PropertyType) ?? p.PropertyType;
                if (t.IsInterface || t.IsAbstract || !p.CanWrite) throw new Failure($"{parts[k]} is empty and cannot be created here");
                next = System.Activator.CreateInstance(t)!;
                p.SetValue(cur, next);
            }
            cur = next;
        }
        throw new Failure("empty path");
    }

    private static Type? LinkTarget(Type t)
    {
        foreach (var x in new[] { t }.Concat(t.GetInterfaces()))
            if (x.IsGenericType && x.Name.StartsWith("IFormLink")) return x.GetGenericArguments()[0];
        return null;
    }

    private static object? Convert(JsonNode? value, Type type, object? current)
    {
        var t = Nullable.GetUnderlyingType(type) ?? type;
        if (value == null) return null;
        var link = LinkTarget(t);
        if (link != null)
        {
            var fk = ParseFormKey(value.GetValue<string>());
            var nullable = t.Name.Contains("Nullable");
            var impl = (nullable ? typeof(FormLinkNullable<>) : typeof(FormLink<>)).MakeGenericType(link);
            return System.Activator.CreateInstance(impl, fk);
        }
        if (t.IsEnum) return Enum.Parse(t, value.GetValue<string>().Replace("|", ","), true);
        if (t == typeof(string)) return value.GetValue<string>();
        if (t == typeof(bool)) return value.GetValue<bool>();
        if (t.FullName == "Mutagen.Bethesda.Strings.TranslatedString" || t.Name is "ITranslatedString" or "TranslatedString")
            return System.Activator.CreateInstance(typeof(Mutagen.Bethesda.Strings.TranslatedString), Mutagen.Bethesda.Strings.Language.English, value.GetValue<string>());
        if (t.IsPrimitive || t == typeof(decimal))
        {
            var d = value.GetValue<double>();
            return System.Convert.ChangeType(t == typeof(float) || t == typeof(double) ? d : Math.Round(d), t);
        }
        if (t == typeof(FormKey)) return ParseFormKey(value.GetValue<string>());
        throw new Failure($"cannot set a {t.Name} from JSON here", "edit this field through f4forge plugin export/build (YAML)");
    }

    private static void SetPath(object rec, string path, JsonNode? value)
    {
        var (owner, prop) = Walk(rec, path);
        if (!prop.CanWrite)
        {
            // Link properties are often get-only objects with SetTo(FormKey).
            var cur = prop.GetValue(owner);
            var setTo = cur?.GetType().GetMethod("SetTo", new[] { typeof(FormKey) });
            if (cur != null && setTo != null && value != null) { setTo.Invoke(cur, new object[] { ParseFormKey(value.GetValue<string>()) }); return; }
            throw new Failure($"{path} is read-only");
        }
        prop.SetValue(owner, Convert(value, prop.PropertyType, prop.GetValue(owner)));
    }

    private static int EditList(object rec, string path, JsonNode? value, bool add)
    {
        var (owner, prop) = Walk(rec, path);
        var list = prop.GetValue(owner) as System.Collections.IList;
        if (list == null)
        {
            if (!add) return 0;
            var t = prop.PropertyType;
            var impl = t.IsInterface ? typeof(Noggog.ExtendedList<>).MakeGenericType(t.GetGenericArguments()[0]) : t;
            list = (System.Collections.IList)System.Activator.CreateInstance(impl)!;
            prop.SetValue(owner, list);
        }
        var elem = list.GetType().GetGenericArguments().FirstOrDefault() ?? typeof(object);
        var items = value is JsonArray a ? a.ToList() : new List<JsonNode?> { value };
        int n = 0;
        foreach (var item in items)
        {
            if (item is JsonObject obj)
            {
                // A structured element such as a leveled-list entry: {"Level": 1, "Reference": "<FormKey>", "Count": 1}.
                // Fields not on the element itself go to its Data block. remove matches on Reference.
                if (add)
                {
                    list.Add(BuildElement(elem, obj));
                    n++;
                }
                else
                {
                    var refKey = obj["Reference"] is JsonValue rv ? ParseFormKey(rv.GetValue<string>()) : throw new Failure("remove of an entry needs its Reference");
                    for (int k = list.Count - 1; k >= 0; k--)
                        if (RefOf(list[k]!) == refKey) { list.RemoveAt(k); n++; }
                }
                continue;
            }
            var fk = ParseFormKey(item!.GetValue<string>());
            if (add)
            {
                bool present = list.Cast<object>().Any(x => KeyOf(x) == fk);
                if (present) continue;
                list.Add(Convert(item, elem, null));
                n++;
            }
            else
            {
                for (int k = list.Count - 1; k >= 0; k--)
                    if (KeyOf(list[k]) == fk) { list.RemoveAt(k); n++; }
            }
        }
        return n;
    }

    private static Type Concrete(Type t)
    {
        if (!t.IsInterface && !t.IsAbstract) return t;
        var name = t.Name.StartsWith("I") ? t.Name.Substring(1) : t.Name;
        if (name.EndsWith("Getter")) name = name[..^6];
        return typeof(Fallout4Mod).Assembly.GetType("Mutagen.Bethesda.Fallout4." + name)
            ?? throw new Failure($"no concrete class for {t.Name}");
    }

    private static object BuildElement(Type elem, JsonObject obj)
    {
        var inst = System.Activator.CreateInstance(Concrete(elem))!;
        var dataProp = inst.GetType().GetProperty("Data");
        foreach (var (key, value) in obj)
        {
            var onSelf = inst.GetType().GetProperty(key, BindingFlags.Public | BindingFlags.Instance | BindingFlags.IgnoreCase) != null;
            SetPath(inst, onSelf || dataProp == null ? key : "Data." + key, value);
        }
        return inst;
    }

    private static FormKey? KeyOf(object? x) => x switch
    {
        FormKey f => f,
        IFormLinkGetter l => l.FormKey,
        _ => null
    };

    // --- merge-leveled: one record per contested leveled list, entries merged from every override ------------
    // Wrye Bash semantics (see the loop): additions from every plugin, removals only from Delev plugins, level
    // and count changes only from Relev plugins; mode "all" makes every plugin both. Header fields come from the
    // winning override. Lists whose result equals the winner are skipped.

    private static JsonObject MergeLeveled(JsonObject req)
    {
        var mods = LoadMods(req, out _);
        var target = Str(req, "target") ?? throw new Failure("target plugin path missing");
        var types = req["types"]?.AsArray().Select(n => n!.GetValue<string>().ToUpperInvariant()).ToHashSet() ?? new HashSet<string> { "LVLI", "LVLN" };
        var exclude = req["exclude"]?.AsArray().Select(n => n!.GetValue<string>().ToLowerInvariant()).ToHashSet() ?? new HashSet<string>();
        var limit = Int(req, "limit", 200);
        var all = Str(req, "mode") == "all";
        var relev = req["relev"]?.AsArray().Select(n => n!.GetValue<string>().ToLowerInvariant()).ToHashSet() ?? new HashSet<string>();
        var delev = req["delev"]?.AsArray().Select(n => n!.GetValue<string>().ToLowerInvariant()).ToHashSet() ?? new HashSet<string>();
        var targetName = Path.GetFileName(target).ToLowerInvariant();
        var used = mods.Where(m => !exclude.Contains(m.ModKey.FileName.String.ToLowerInvariant()) && m.ModKey.FileName.String.ToLowerInvariant() != targetName).ToList();
        var cache = used.ToImmutableLinkCache();
        var masters = used.ToDictionary(m => m.ModKey, m => m.ModHeader.MasterReferences.Select(x => x.Master).ToHashSet());
        var mod = OpenOrCreate(target, req);
        var seen = new HashSet<FormKey>();
        var results = new JsonArray();
        int contested = 0, merged = 0, skipped = 0, tooMany = 0;
        foreach (var m in used)
            foreach (var r in m.EnumerateMajorRecords())
            {
                if (r.FormKey.ModKey == m.ModKey || !seen.Add(r.FormKey)) continue; // only overrides, once each
                if (!types.Contains(SigOf(r))) continue;
                var chain = cache.ResolveAllContexts(r.FormKey, typeof(IMajorRecordGetter)).Reverse().ToList(); // origin first
                if (chain.Count < 3) continue; // origin + one override: nothing to merge
                contested++;
                var copies = chain.Select(c => ((IMajorRecordGetter)c.Record).DeepCopy()).ToList();
                var lists = copies.Select(EntriesOf).ToList();
                if (lists.Any(l => l == null)) continue;
                // Wrye Bash semantics: an entry is identified by what it references, and each plugin's changes are
                // read against the version it was made from (its base: the latest earlier version that comes from
                // one of its masters, else the origin). Per override in load order: references it added to its base
                // are added; Delev plugins remove references they dropped from their base; Relev plugins replace the
                // level/count of references whose entries differ from their base. mode "all" = Relev + Delev for all.
                var outList = lists[0]!.Cast<object>().ToList();
                for (int k = 1; k < lists.Count; k++)
                {
                    var name = chain[k].ModKey.FileName.String.ToLowerInvariant();
                    var ov = lists[k]!.Cast<object>().ToList();
                    var ovRefs = ov.Select(RefOf).ToHashSet();
                    var mastersOfK = masters.GetValueOrDefault(chain[k].ModKey) ?? new HashSet<ModKey>();
                    int j = 0;
                    for (int q = k - 1; q > 0; q--) if (mastersOfK.Contains(chain[q].ModKey)) { j = q; break; }
                    var baseList = lists[j]!.Cast<object>().ToList();
                    var baseRefs = baseList.Select(RefOf).ToHashSet();
                    if (all || delev.Contains(name))
                        outList.RemoveAll(e => baseRefs.Contains(RefOf(e)) && !ovRefs.Contains(RefOf(e)));
                    if (all || relev.Contains(name))
                        foreach (var r2 in ovRefs.Where(baseRefs.Contains).ToList())
                        {
                            var mineKeys = ov.Where(e => RefOf(e) == r2).Select(EntryKey).OrderBy(x => x).ToList();
                            var baseKeys = baseList.Where(e => RefOf(e) == r2).Select(EntryKey).OrderBy(x => x).ToList();
                            if (mineKeys.SequenceEqual(baseKeys)) continue; // unchanged by this plugin
                            int at = outList.FindIndex(e => RefOf(e) == r2);
                            outList.RemoveAll(e => RefOf(e) == r2);
                            outList.InsertRange(at < 0 ? outList.Count : Math.Min(at, outList.Count), ov.Where(e => RefOf(e) == r2));
                        }
                    var present = outList.Select(RefOf).ToHashSet();
                    foreach (var e in ov)
                        if (!baseRefs.Contains(RefOf(e)) && !present.Contains(RefOf(e))) outList.Add(e);
                }
                var winner = Count(lists[^1]!);
                var mine = new Dictionary<string, int>();
                foreach (var e in outList) { var key = EntryKey(e); mine[key] = mine.GetValueOrDefault(key) + 1; }
                if (mine.OrderBy(kv => kv.Key).SequenceEqual(winner.OrderBy(kv => kv.Key))) { skipped++; continue; }
                if (outList.Count > 255) { tooMany++; continue; } // the entry count is stored in one byte
                var copy = copies[^1];
                var entries = EntriesOf(copy)!;
                entries.Clear();
                foreach (var e in outList) entries.Add(e);
                var existing = mod.EnumerateMajorRecords().FirstOrDefault(x => x.FormKey == copy.FormKey);
                if (existing != null) mod.Remove(existing.FormKey);
                mod.GetTopLevelGroup(copy.GetType().GetInterfaces().First(x => x.Name == "I" + copy.GetType().Name)).AddUntyped(copy);
                merged++;
                if (results.Count < limit)
                {
                    var o = Brief(copy);
                    o["sources"] = new JsonArray(chain.Select(c => (JsonNode)c.ModKey.FileName.String).ToArray());
                    o["entries"] = new JsonObject { ["origin"] = lists[0]!.Count, ["winner"] = lists[^1]!.Count, ["merged"] = outList.Count };
                    o["refs"] = new JsonArray(outList.Select(e => (JsonNode)RefOf(e).ToString()).ToArray());
                    o["levels"] = new JsonArray(outList.Select(e =>
                    {
                        var data = e.GetType().GetProperty("Data")?.GetValue(e) ?? e;
                        return (JsonNode?)JsonValue.Create(System.Convert.ToInt32(data.GetType().GetProperty("Level")?.GetValue(data) ?? 0));
                    }).ToArray());
                    results.Add(o);
                }
            }
        if (merged > 0) Write(mod, target, mods);
        return new JsonObject { ["ok"] = true, ["target"] = merged > 0 ? target : null, ["contested"] = contested, ["merged"] = merged,
            ["already_consistent"] = skipped, ["skipped_over_255_entries"] = tooMany, ["results"] = results };
    }

    private static FormKey RefOf(object entry)
    {
        var data = entry.GetType().GetProperty("Data")?.GetValue(entry) ?? entry;
        return data.GetType().GetProperty("Reference")?.GetValue(data) is IFormLinkGetter l ? l.FormKey : FormKey.Null;
    }

    private static System.Collections.IList? EntriesOf(object rec) =>
        rec.GetType().GetProperty("Entries")?.GetValue(rec) as System.Collections.IList;

    private static Dictionary<string, int> Count(System.Collections.IList list)
    {
        var d = new Dictionary<string, int>();
        foreach (var e in list) { var k = EntryKey(e!); d[k] = d.GetValueOrDefault(k) + 1; }
        return d;
    }

    // An entry's identity: every public scalar or link value of its Data block (Level, Reference, Count, ...).
    private static string EntryKey(object entry)
    {
        var data = entry.GetType().GetProperty("Data")?.GetValue(entry) ?? entry;
        var parts = new List<string>();
        foreach (var p in data.GetType().GetProperties(BindingFlags.Public | BindingFlags.Instance).OrderBy(p => p.Name))
        {
            if (p.GetIndexParameters().Length > 0) continue;
            object? v;
            try { v = p.GetValue(data); } catch (Exception) { continue; }
            if (v is IFormLinkGetter l) parts.Add($"{p.Name}={l.FormKey}");
            else if (v == null || v is string || v.GetType().IsPrimitive || v.GetType().IsEnum || v is decimal) parts.Add($"{p.Name}={v}");
        }
        return string.Join(";", parts);
    }
}
