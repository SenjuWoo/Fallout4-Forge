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
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var n in names)
        {
            // Plugin names are case-insensitive: one plugin listed twice would override itself.
            if (!seen.Add(Path.GetFileName(n)))
                throw new Failure($"{Path.GetFileName(n)} is in the load order twice", "name each plugin once (names are case-insensitive)");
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

    // Records the engine creates itself: no plugin holds them, yet links to them are valid. The table is xEdit's
    // Core/Hardcoded/Fallout4.esp at tag xedit-4.1.5f, plus the player reference (00000014).
    private const string EngineRecords =
        "14:PLYR:PlayerRef 1A:EYES:eyeReanimate 1C:BPTD:PlayerBodyPartData 31:DOBJ:DefaultObjectManager " +
        "5B:SMBN:Root 63:GLOB:PlayCredits 176:MESG:HelpChargenTagSkills 179:MESG:HelpDialogue " +
        "276:IPDS:DefaultImpactDataSet 2BC:AVIF:Aggression 2BD:AVIF:Confidence 2BE:AVIF:Energy 2BF:AVIF:Morality " +
        "2C1:AVIF:Assistance 2CA:AVIF:AttackConditionAlt1 2CB:AVIF:AttackConditionAlt2 " +
        "2CE:AVIF:RotationSpeedCondition 2CF:AVIF:AttackConditionAlt3 2D0:AVIF:WorkshopPowerConnection " +
        "2D1:AVIF:WorkshopID 2D2:AVIF:AnimationMult 2D3:AVIF:WeapReloadSpeedMult 2D6:AVIF:UnusedStamina " +
        "2D8:AVIF:ActionPointsRate 2D9:AVIF:ConditionRate 2DB:AVIF:RadsRate 2DD:AVIF:CritChance " +
        "2DE:AVIF:MeleeDamage 2E0:AVIF:Mass 2E2:AVIF:VoiceRate 2E8:AVIF:MagicResist 2EC:AVIF:Suspicious " +
        "2ED:AVIF:BloodyMess 2EE:AVIF:RadHealthMax 2EF:AVIF:PowerArmorHeadCondition " +
        "2F0:AVIF:PowerArmorTorsoCondition 2F1:AVIF:PowerArmorLeftArmCondition 2F2:AVIF:Paralysis " +
        "2F4:AVIF:NightEye 2F5:AVIF:DetectLifeRange 2F7:AVIF:WaterWalking 2F9:AVIF:Fame 2FA:AVIF:Infamy " +
        "2FB:AVIF:JumpingBonus 2FC:AVIF:WardPower 2FD:AVIF:RightItemCharge 2FE:AVIF:ArmorPerks " +
        "2FF:AVIF:ShieldPerks 300:AVIF:WardDeflection 301:AVIF:Variable01 302:AVIF:Variable02 303:AVIF:Variable03 " +
        "304:AVIF:Variable04 305:AVIF:Variable05 306:AVIF:Variable06 307:AVIF:Variable07 308:AVIF:Variable08 " +
        "309:AVIF:Variable09 30A:AVIF:Variable10 30B:AVIF:BowSpeedBonus 30C:AVIF:FavorActive " +
        "30D:AVIF:FavorsPerDay 30E:AVIF:FavorsPerDayTimer 30F:AVIF:LeftItemCharge 310:AVIF:AbsorbChance " +
        "311:AVIF:Blindness 312:AVIF:weaponSpeedMult 313:AVIF:ShoutRecoveryMult 314:AVIF:BowStaggerBonus " +
        "315:AVIF:Telekinesis 316:AVIF:FavorPointsBonus 317:AVIF:LastBribedIntimidated 318:AVIF:LastFlattered " +
        "319:AVIF:MovementNoiseMult 31A:AVIF:BypassVendorStolenCheck 31B:AVIF:BypassVendorKeywordCheck " +
        "31C:AVIF:WaitingForPlayer 31D:AVIF:SkillMagAV01 31E:AVIF:SkillMagAV02 31F:AVIF:SkillMagAV03 " +
        "320:AVIF:SkillMagAV04 321:AVIF:SkillMagAV05 322:AVIF:SkillMagAV06 323:AVIF:SkillMagAV07 " +
        "324:AVIF:SkillMagAV08 325:AVIF:SkillMagAV09 326:AVIF:SkillMagAV10 327:AVIF:SkillMagAV11 " +
        "328:AVIF:SkillMagAV12 329:AVIF:SkillMagAV13 32A:AVIF:SkillMagAV14 32B:AVIF:SkillMagAV15 32C:AVIF:KARMA " +
        "32D:AVIF:Deafness 32E:AVIF:PowerGenerated 32F:AVIF:PowerRadiation 330:AVIF:PowerRequired 331:AVIF:Food " +
        "332:AVIF:Water 334:AVIF:Bed 335:AVIF:Happiness 336:AVIF:Artillery 337:AVIF:WorkshopItemOverlap " +
        "338:AVIF:LogicOperation 339:AVIF:WorkshopItemClampDirection 33A:AVIF:WorkshopItemZOffset " +
        "33B:AVIF:WorkshopActorWounded 33C:AVIF:WorkshopPlayerOwned 33D:AVIF:WorkshopStackableItem " +
        "33E:AVIF:WorkshopSnapPointRadius 33F:AVIF:WorkshopAnythingIsGround 340:AVIF:IgnorePlayerWhileFrenzied " +
        "341:AVIF:leftWeaponSpeedMult 342:AVIF:DragonSouls 343:AVIF:CombatHealthRegenMult " +
        "345:AVIF:FollowerDistance 346:AVIF:FollowerStance 347:AVIF:FollowerStanceAllowCombatOverride " +
        "348:AVIF:WorkshopCurrentTriangles 349:AVIF:WorkshopMaxTriangles 34A:AVIF:WorkshopCurrentDraws " +
        "34B:AVIF:WorkshopMaxDraws 34D:AVIF:WorkshopIgnoreSimpleIntersections " +
        "34E:AVIF:WorkshopAllowUnsupportedStacking 34F:AVIF:Fatigue 350:AVIF:FatigueAPMax 351:AVIF:FatigueRate " +
        "352:AVIF:FatigueRateMult 353:AVIF:LogicOutput 354:AVIF:WorkshopSnapTransmitsPower 355:AVIF:RadsRateMult " +
        "356:AVIF:DragonRend 357:AVIF:AttackDamageMult 359:AVIF:ActionPointsRateMult 35A:AVIF:ConditionRateMult " +
        "35C:AVIF:PowerArmorBattery 35D:AVIF:PowerArmorRightArmCondition 35E:AVIF:PowerArmorLeftLegCondition " +
        "35F:AVIF:ReflectDamage 360:AVIF:CraftingAbilityGeneral 361:AVIF:CraftingAbilityExplosives " +
        "362:AVIF:CraftingAbilityGuns 363:AVIF:CraftingAbilityMechanics 364:AVIF:CraftingAbilityMedicine " +
        "365:AVIF:CraftingAbilityMelee 366:AVIF:CraftingAbilityScience 367:AVIF:CraftingAbilitySurvival " +
        "368:AVIF:ComponentUsageMultChemical 369:AVIF:ComponentUsageMultMetallic " +
        "36A:AVIF:ComponentUsageMultOrganic 36B:AVIF:ComponentUsageMultTechnical 373:AVIF:AvailableCondition1 " +
        "374:AVIF:AvailableCondition2 376:AVIF:OneHandedWeapons 377:AVIF:TwoHandedWeapons 378:AVIF:Marksman " +
        "379:AVIF:Block 37A:AVIF:Smithing 37B:AVIF:HeavyArmor 37C:AVIF:LightArmor 37D:AVIF:PickPocket " +
        "37E:AVIF:Lockpicking 37F:AVIF:Sneak 380:AVIF:Alchemy 381:AVIF:Speechcraft 382:AVIF:Alteration " +
        "383:AVIF:Conjuration 384:AVIF:Destruction 385:AVIF:Illusion 386:AVIF:Restoration 387:AVIF:Enchanting " +
        "388:AVIF:PowerArmorRightLegCondition 389:AVIF:VANSPerk";

    private static readonly HashSet<uint> EngineIds = EngineRecords.Split(' ').Select(x => System.Convert.ToUInt32(x.Split(':')[0], 16)).ToHashSet();

    private static bool IsEngineRecord(FormKey key) =>
        EngineIds.Contains(key.ID) && key.ModKey.FileName.String.Equals("Fallout4.esm", StringComparison.OrdinalIgnoreCase);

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
                var ctxs = cache.ResolveAllContexts(r.FormKey, t ?? typeof(IMajorRecordGetter)).ToList();
                // EditorID and name as the winning override has them, not the version that matched first.
                var o = Brief(ctxs.Count > 0 ? (IMajorRecordGetter)ctxs[0].Record : r);
                var chain = new JsonArray(ctxs.Select(c => (JsonNode)c.ModKey.FileName.String).ToArray());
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
        // The field walk is reflection over every record type: a failure there drops "fields", never the verb.
        try { o["fields"] = ToJson(CopyWithoutChildren(r)); }
        catch (Exception e) { o["fields_error"] = $"{e.GetType().Name}: {e.Message}"; }
        o["text"] = r.ToString();
        return o;
    }

    // A value as JSON: Mutagen property names (the keys plugin export writes and patch "set" paths use), links as
    // FormKeys, enums by name, bytes as hex. Child records (cells, topics, ...) are not part of a record's fields.
    private static readonly HashSet<string> SkipFields = new() { "Registration", "StaticRegistration", "MajorRecordFlagsRaw" };

    private static JsonNode? ToJson(object? v, int depth = 0)
    {
        switch (v)
        {
            case null: return null;
            case string s: return s;
            case bool b: return b;
            case Enum e: return e.ToString();
            case FormKey fk: return fk.IsNull ? null : fk.ToString();
            case IFormLinkGetter l: return l.IsNull ? null : l.FormKey.ToString();
            case Mutagen.Bethesda.Strings.ITranslatedStringGetter ts: return ts.String;
            case IMajorRecordGetter when depth > 0: return null;
            case IEnumerable<byte> bytes: return System.Convert.ToHexString(bytes.Take(4096).ToArray());
            case Type or Delegate: return null;
        }
        var t = v.GetType();
        if (t.IsPrimitive || v is decimal)
        {
            try { return JsonSerializer.SerializeToNode(v, t); } catch (ArgumentException) { return v.ToString(); }
        }
        if (depth > 5) return v.ToString();
        if (v is System.Collections.IEnumerable seq)
            return new JsonArray(seq.Cast<object?>().Where(x => x is not IMajorRecordGetter).Take(500).Select(x => ToJson(x, depth + 1)).ToArray());
        var o = new JsonObject();
        foreach (var p in t.GetProperties(BindingFlags.Public | BindingFlags.Instance).OrderBy(p => p.MetadataToken))
        {
            if (p.GetIndexParameters().Length > 0 || SkipFields.Contains(p.Name)) continue;
            object? val;
            try { val = p.GetValue(v); } catch (Exception) { continue; }
            if (val is IMajorRecordGetter) continue;
            o[p.Name] = ToJson(val, depth + 1);
        }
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
        // A worker killed mid-write leaves its temp folder behind; clear ones older than an hour (never a live one).
        foreach (var old in Directory.EnumerateDirectories(dir, ".f4forge-write-*"))
        {
            try { if (Directory.GetLastWriteTimeUtc(old) < DateTime.UtcNow.AddHours(-1)) Directory.Delete(old, true); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
        }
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
        var mod = OpenOrCreate(target, req);
        var copy = AddOverride(mod, cache, fk, out var from);
        Write(mod, target, mods);
        return new JsonObject { ["ok"] = true, ["target"] = target, ["override"] = Brief(copy), ["from"] = from };
    }

    // The one way a record is overridden into the target (records override and patch op "override"). Nested
    // records (cells, references, topics, responses) go through the link-cache context, which files them under
    // their parent; worldspaces and quests are copied without their child records.
    private static IMajorRecord AddOverride(Fallout4Mod mod, ILinkCache<IFallout4Mod, IFallout4ModGetter> cache, FormKey fk, out string from)
    {
        from = mod.ModKey.FileName.String;
        var existing = mod.EnumerateMajorRecords().FirstOrDefault(r => r.FormKey == fk);
        if (existing != null) return existing;
        if (mod.ModKey == fk.ModKey) throw new Failure("the target plugin owns this record; edit it (patch op edit)");
        if (!cache.TryResolveContext(fk, typeof(IMajorRecordGetter), out var ctx))
            throw new Failure($"{fk} is not in the load order");
        from = ctx.ModKey.FileName.String;
        var rec = (IMajorRecordGetter)ctx.Record;
        if (rec is IWorldspaceGetter or IQuestGetter)
        {
            var copy = CopyWithoutChildren(rec);
            mod.GetTopLevelGroup(copy.GetType().GetInterfaces().First(i => i.Name == "I" + copy.GetType().Name)).AddUntyped(copy);
            return copy;
        }
        var before = mod.EnumerateMajorRecords().Select(r => r.FormKey).ToHashSet();
        var o = ctx.GetOrAddAsOverride(mod);
        StripChildren(o);
        // Parents the context had to add (a quest and topic for an INFO, a cell for a reference) arrive with all their
        // children; a parent new to the target keeps only the path down to this record.
        var child = o.FormKey;
        for (var p = ctx.Parent; p != null; p = p.Parent)
        {
            if (p.Record is not IMajorRecordGetter pg) continue;
            if (!before.Contains(pg.FormKey) && mod.EnumerateMajorRecords().FirstOrDefault(x => x.FormKey == pg.FormKey) is IMajorRecord copy)
                KeepOnly(copy, child);
            child = pg.FormKey;
        }
        return o;
    }

    private static void KeepOnly(IMajorRecord parent, FormKey child)
    {
        switch (parent)
        {
            case Quest q: q.DialogTopics.RemoveAll(x => x.FormKey != child); q.Scenes.RemoveAll(x => x.FormKey != child); q.DialogBranches.RemoveAll(x => x.FormKey != child); break;
            case DialogTopic d: d.Responses.RemoveAll(x => x.FormKey != child); break;
            case Cell c:
                c.Persistent.RemoveAll(x => x.FormKey != child); c.Temporary.RemoveAll(x => x.FormKey != child);
                c.NavigationMeshes.RemoveAll(x => x.FormKey != child);
                if (c.Landscape?.FormKey != child) c.Landscape = null;
                break;
        }
    }

    // A record without its child records: a worldspace's cells, a quest's topics, scenes and branches, a topic's
    // responses, a cell's references, navmeshes and landscape.
    private static IMajorRecord CopyWithoutChildren(IMajorRecordGetter r) => r switch
    {
        IWorldspaceGetter w => w.DeepCopy(new Worldspace.TranslationMask(true) { SubCells = false, TopCell = false }),
        IQuestGetter q => q.DeepCopy(new Quest.TranslationMask(true) { DialogTopics = false, Scenes = false, DialogBranches = false }),
        IDialogTopicGetter d => d.DeepCopy(new DialogTopic.TranslationMask(true) { Responses = false }),
        ICellGetter c => c.DeepCopy(new Cell.TranslationMask(true) { Persistent = false, Temporary = false, Landscape = false, NavigationMeshes = false }),
        _ => r.DeepCopy()
    };

    private static void StripChildren(IMajorRecord r)
    {
        switch (r)
        {
            case Worldspace w: w.SubCells.Clear(); w.TopCell = null; break;
            case Quest q: q.DialogTopics.Clear(); q.Scenes.Clear(); q.DialogBranches.Clear(); break;
            case DialogTopic d: d.Responses.Clear(); break;
            case Cell c: c.Persistent.Clear(); c.Temporary.Clear(); c.Landscape = null; c.NavigationMeshes.Clear(); break;
        }
    }

    private static bool IsLight(IModGetter mod, string target) =>
        ((IModFlagsGetter)mod).IsSmallMaster || target.EndsWith(".esl", StringComparison.OrdinalIgnoreCase);

    // The one FormID allocator (records new and patch op "new"): the next free object ID from 0x800 up. The range below
    // (floor 0x001, only valid with a master) is used when a light plugin is full, not before: a plugin that holds no
    // override yet is written without masters, and its records would then sit outside the allowed range.
    private static IMajorRecord Allocate(Fallout4Mod mod, string target, string sig, string edid, int floor)
    {
        var getter = GetterFor(sig);
        var setter = Types.Value.First(x => x.Getter == getter).Setter ?? throw new Failure($"{sig} has no setter type");
        IGroup group;
        try { group = mod.GetTopLevelGroup(setter); }
        catch (ArgumentException) { throw new Failure($"{sig} records live inside a parent record and cannot be created on their own here", "create them in the Creation Kit"); }
        var next = Math.Max(mod.ModHeader.Stats.NextFormID, 0x800u);
        var used = mod.EnumerateMajorRecords().Where(r => r.FormKey.ModKey == mod.ModKey).Select(r => r.FormKey.ID).ToHashSet();
        while (used.Contains(next)) next++;
        if (IsLight(mod, target) && next > 0xFFF)
        {
            for (next = 0x800; next <= 0xFFF && used.Contains(next); next++) { }
            if (next > 0xFFF) for (next = (uint)floor; next < 0x800 && used.Contains(next); next++) { }
            if (next == 0x800) next = 0x1000;
        }
        if (IsLight(mod, target) && next > 0xFFF) throw new Failure("no free light-plugin FormID left (max 0xFFF)", "split the plugin or drop the ESL flag");
        var concrete = typeof(Fallout4Mod).Assembly.GetType(setter.Namespace + "." + setter.Name.Substring(1))
            ?? throw new Failure($"no concrete class for {setter.Name}");
        var rec = (IMajorRecord)System.Activator.CreateInstance(concrete, new FormKey(mod.ModKey, next), Fallout4Release.Fallout4)!;
        rec.EditorID = edid;
        group.AddUntyped(rec);
        mod.ModHeader.Stats.NextFormID = Math.Max(next + 1, 0x800);
        return rec;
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
        var script = Str(req, "script");
        if (script != null && !sig.Equals("QUST", StringComparison.OrdinalIgnoreCase))
            throw new Failure($"attaching a script on create is supported for QUST here, not {sig}", "attach it in the Creation Kit or override the record");
        var rec = Allocate(mod, target, sig, edid, Int(req, "floor", 0x800));
        var light = IsLight(mod, target);
        var next = rec.FormKey.ID;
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
        // Written beside the index and renamed over it, so a failed run never leaves half an index.
        var tmp = outPath + ".tmp";
        using (var w = new StreamWriter(tmp, false, new System.Text.UTF8Encoding(false)))
        {
            foreach (var (fk, v) in win)
                w.WriteLine(new JsonObject { ["edid"] = v.Edid, ["formkey"] = fk.ToString(), ["type"] = v.Sig, ["winning"] = v.Mod }.ToJsonString());
        }
        File.Move(tmp, outPath, true);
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
        var light = IsLight(mod, target);
        var floor = Int(req, "floor", 0x800);
        int records = 0, dangling = 0, wrongType = 0;
        foreach (var r in mod.EnumerateMajorRecords())
        {
            records++;
            if (r.FormKey.ModKey == mod.ModKey && light && (r.FormKey.ID < floor || r.FormKey.ID > 0xFFF))
                errors.Add(new JsonObject { ["code"] = "LIGHT-RANGE", ["message"] = $"{r.FormKey} ({r.EditorID}) is outside {floor:X3}-FFF" });
            foreach (var l in r.EnumerateFormLinks())
            {
                if (l.IsNull || IsEngineRecord(l.FormKey)) continue;
                if (!cache.TryResolveIdentifier(l.FormKey, out _))
                {
                    dangling++;
                    if (dangling <= 50) errors.Add(new JsonObject { ["code"] = "DANGLING-LINK", ["message"] = $"{r.FormKey} ({r.EditorID}) links to missing {l.FormKey}" });
                }
                else if (!cache.TryResolve(l.FormKey, l.Type, out _))
                {
                    wrongType++;
                    if (wrongType <= 50) errors.Add(new JsonObject { ["code"] = "WRONG-TYPE", ["message"] = $"{r.FormKey} ({r.EditorID}) links to {l.FormKey}, which is not a {l.Type.Name[1..].Replace("Getter", "")}" });
                }
            }
        }
        return new JsonObject { ["ok"] = errors.Count == 0, ["target"] = target, ["records"] = records, ["light"] = light, ["dangling_links"] = dangling, ["wrong_type_links"] = wrongType, ["errors"] = errors, ["warnings"] = warnings };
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
                    "override" => AddOverride(mod, cache, ParseFormKey(Str(op, "formkey") ?? throw new Failure("formkey missing")), out _),
                    "edit" => FindInTarget(mod, op),
                    "new" => CreateRecord(mod, target, op, req),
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

    private static IMajorRecord FindInTarget(Fallout4Mod mod, JsonObject op)
    {
        var fks = Str(op, "formkey");
        var edid = Str(op, "edid");
        var r = mod.EnumerateMajorRecords().FirstOrDefault(x =>
            (fks != null && x.FormKey == ParseFormKey(fks)) || (edid != null && edid.Equals(x.EditorID, StringComparison.OrdinalIgnoreCase)));
        return r ?? throw new Failure($"no record {fks ?? edid} in the target plugin", "override or create it first");
    }

    private static IMajorRecord CreateRecord(Fallout4Mod mod, string target, JsonObject op, JsonObject req)
    {
        var sig = Str(op, "type") ?? throw new Failure("type missing");
        var edid = Str(op, "edid") ?? throw new Failure("edid missing");
        var existing = mod.EnumerateMajorRecords().FirstOrDefault(r => edid.Equals(r.EditorID, StringComparison.OrdinalIgnoreCase));
        if (existing != null)
        {
            // Re-running a plan converges instead of failing, but only onto a record of the same type.
            if (SigOf(existing).Equals(sig, StringComparison.OrdinalIgnoreCase)) return existing;
            throw new Failure($"EditorID {edid} already belongs to a {SigOf(existing)} record ({existing.FormKey}) in the target, not a {sig.ToUpperInvariant()}",
                              "pick another EditorID");
        }
        return Allocate(mod, target, sig, edid, Int(req, "floor", 0x800));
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

    private static object? Convert(JsonNode? value, Type type)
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
            // Link properties are often get-only objects with SetTo(FormKey) / SetToNull().
            var cur = prop.GetValue(owner);
            var setTo = cur?.GetType().GetMethod("SetTo", new[] { typeof(FormKey) });
            if (cur != null && setTo != null && value != null) { setTo.Invoke(cur, new object[] { ParseFormKey(value.GetValue<string>()) }); return; }
            var setNull = cur?.GetType().GetMethod("SetToNull", Type.EmptyTypes);
            if (cur != null && setNull != null && value == null) { setNull.Invoke(cur, null); return; }
            throw new Failure($"{path} is read-only");
        }
        // SetValue(null) on a plain value type would silently store 0.
        if (value == null && prop.PropertyType.IsValueType && Nullable.GetUnderlyingType(prop.PropertyType) == null)
            throw new Failure($"{path} cannot be null (it is a {prop.PropertyType.Name})", "set a value instead");
        prop.SetValue(owner, Convert(value, prop.PropertyType));
    }

    private static bool IsListType(Type t) =>
        typeof(System.Collections.IList).IsAssignableFrom(t) || (t.IsGenericType && t.GetGenericTypeDefinition() == typeof(IList<>));

    private static int EditList(object rec, string path, JsonNode? value, bool add)
    {
        var (owner, prop) = Walk(rec, path);
        if (!IsListType(prop.PropertyType))
            throw new Failure($"{path} is not a list field; {(add ? "add" : "remove")} edits lists such as Keywords or Entries", "use set for a single value");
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
                list.Add(Convert(item, elem));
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

    // --- merge-leveled: Wrye Bash's leveled-list merger, one record per contested list ---------------------------
    // Ported from wrye-bash Mopy/bash/patcher/patchers/mergers.py (ListsMerger.scanModFile) and
    // Mopy/bash/brec/common_records.py (AMreLeveledList.merge_list). Versions are merged in load order, origin
    // first, against a running entry list and a set of "known" references:
    //  - Relev plugin: drops earlier entries for the references it lists and re-adds its own (so it restores a
    //    reference a Delev plugin removed), and copies every header field and the flags;
    //  - Delev plugin: removes the references its masters' versions list and it does not; they stay known, so a
    //    later untagged plugin that still lists them does not bring them back;
    //  - every plugin adds the references not known yet; untagged plugins copy the header fields they set and OR
    //    their flags in.
    // mode "all" tags every plugin Relev + Delev. A list is written only when the result differs in meaning from
    // the winning override (entries by reference, level, count, chance none; header fields; flags).

    // Wrye Bash's _top_copy_attrs for FO4 LVLI/LVLN, by Mutagen property name; absent ones are skipped per type.
    private static readonly string[] HeaderFields = { "ChanceNone", "MaxCount", "Global", "FilterKeywordChances", "EpicLootChance", "OverrideName", "Model" };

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
        // master names lower-cased: plugins write master names in any letter case
        var masters = used.ToDictionary(m => m.ModKey, m => m.ModHeader.MasterReferences.Select(x => x.Master.FileName.String.ToLowerInvariant()).ToHashSet());
        var mod = OpenOrCreate(target, req);
        var seen = new HashSet<FormKey>();
        var written = new HashSet<FormKey>();
        var results = new JsonArray();
        var over255 = new JsonArray();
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
                // A list without entries (the placeholder lists mods inject into) is an empty list, not a skip.
                var lists = copies.Select(c => EntriesOf(c)?.Cast<object>().ToList() ?? new List<object>()).ToList();
                var outList = new List<object>(lists[0]);
                var known = outList.Select(RefKey).ToHashSet();
                var header = HeaderOf(copies[0]);
                for (int k = 1; k < lists.Count; k++)
                {
                    var name = chain[k].ModKey.FileName.String.ToLowerInvariant();
                    var mine = lists[k].Select(RefKey).ToHashSet();
                    var re = all || relev.Contains(name) ? mine : new HashSet<string>();
                    var de = new HashSet<string>();
                    if (all || delev.Contains(name))
                    {
                        var mastersOfK = masters.GetValueOrDefault(chain[k].ModKey) ?? new HashSet<string>();
                        for (int q = 0; q < k; q++)
                            if (mastersOfK.Contains(chain[q].ModKey.FileName.String.ToLowerInvariant())) de.UnionWith(lists[q].Select(RefKey));
                        de.ExceptWith(mine);
                    }
                    MergeHeader(header, copies[k], re.Count > 0);
                    if (de.Count > 0 || re.Count > 0)
                    {
                        var gone = known.Where(x => de.Contains(x) || re.Contains(x)).ToHashSet();
                        outList.RemoveAll(e => gone.Contains(RefKey(e)));
                        known.UnionWith(de);
                        known.ExceptWith(re);
                    }
                    var added = lists[k].Where(e => !known.Contains(RefKey(e))).ToList();
                    if (added.Count > 0)
                    {
                        outList.AddRange(added);
                        known.UnionWith(added.Select(RefKey));
                        outList = outList.OrderBy(LevelOf).ToList(); // stable: equal levels keep their order
                    }
                }
                var winnerHeader = HeaderOf(copies[^1]);
                var headerDiff = header.Keys.Where(f => Canon(header[f]) != Canon(winnerHeader[f])).ToList();
                if (headerDiff.Count == 0 && SameEntries(outList, lists[^1])) { skipped++; continue; }
                if (outList.Count > 255) // the entry count is stored in one byte
                {
                    tooMany++;
                    over255.Add(new JsonObject { ["formkey"] = r.FormKey.ToString(), ["editor_id"] = copies[^1].EditorID, ["entries"] = outList.Count });
                    continue;
                }
                var copy = copies[^1];
                ApplyHeader(copy, header);
                var entries = EntriesOf(copy) ?? NewEntries(copy);
                entries.Clear();
                foreach (var e in outList) entries.Add(e);
                var existing = mod.EnumerateMajorRecords().FirstOrDefault(x => x.FormKey == copy.FormKey);
                if (existing != null) mod.Remove(existing.FormKey);
                mod.GetTopLevelGroup(copy.GetType().GetInterfaces().First(x => x.Name == "I" + copy.GetType().Name)).AddUntyped(copy);
                written.Add(copy.FormKey);
                merged++;
                if (results.Count < limit)
                {
                    var o = Brief(copy);
                    o["sources"] = new JsonArray(chain.Select(c => (JsonNode)c.ModKey.FileName.String).ToArray());
                    o["entries"] = new JsonObject { ["origin"] = lists[0].Count, ["winner"] = lists[^1].Count, ["merged"] = outList.Count };
                    o["header_changed"] = new JsonArray(headerDiff.Select(x => (JsonNode)x).ToArray());
                    o["refs"] = new JsonArray(outList.Select(e => (JsonNode)RefOf(e).ToString()).ToArray());
                    o["levels"] = new JsonArray(outList.Select(e => (JsonNode)JsonValue.Create(LevelOf(e))).ToArray());
                    results.Add(o);
                }
            }
        // A reused target keeps nothing from an earlier run: an override of a merged type that this run did not write
        // (the list is no longer contested, already consistent, or over 255 entries now) is removed. Records the target
        // defines itself and records of other types are kept.
        var stale = mod.EnumerateMajorRecords()
            .Where(x => x.FormKey.ModKey != mod.ModKey && types.Contains(SigOf(x)) && !written.Contains(x.FormKey))
            .Select(x => x.FormKey).ToList();
        foreach (var fk in stale) mod.Remove(fk);
        var removed = new JsonArray(stale.Select(fk => (JsonNode)fk.ToString()).Take(limit).ToArray());
        var wrote = merged > 0 || stale.Count > 0;
        if (wrote) Write(mod, target, mods);
        // contested = merged + already_consistent + skipped_over_255_entries
        return new JsonObject { ["ok"] = true, ["target"] = wrote ? target : null, ["contested"] = contested, ["merged"] = merged,
            ["already_consistent"] = skipped, ["skipped_over_255_entries"] = tooMany, ["over_255"] = over255,
            ["removed_stale"] = stale.Count, ["removed"] = removed, ["results"] = results };
    }

    private static Dictionary<string, object?> HeaderOf(object rec)
    {
        var h = new Dictionary<string, object?>();
        foreach (var f in HeaderFields.Append("Flags"))
            if (rec.GetType().GetProperty(f) is PropertyInfo p) h[f] = p.GetValue(rec);
        return h;
    }

    // Relev: every header field and the flags as this plugin has them. Otherwise: the fields it sets, flags OR'd.
    private static void MergeHeader(Dictionary<string, object?> header, object rec, bool relev)
    {
        foreach (var (f, v) in HeaderOf(rec))
        {
            if (f == "Flags" && !relev && v != null && header[f] != null)
                header[f] = Enum.ToObject(v.GetType(), System.Convert.ToInt64(header[f]) | System.Convert.ToInt64(v));
            // Wrye Bash copies a field unless it is None; a list field (filter keyword chances) is never None there,
            // an absent one is an empty list, so it is always copied.
            else if (relev || f == "FilterKeywordChances" || !(v == null || v is IFormLinkGetter { IsNull: true }))
                header[f] = v;
        }
    }

    private static void ApplyHeader(object rec, Dictionary<string, object?> header)
    {
        foreach (var (f, v) in header)
        {
            var p = rec.GetType().GetProperty(f)!;
            if (p.CanWrite) p.SetValue(rec, v);
            else if (p.GetValue(rec) is { } cur) // a get-only link object
            {
                if (v is IFormLinkGetter { IsNull: false } l) cur.GetType().GetMethod("SetTo", new[] { typeof(FormKey) })?.Invoke(cur, new object[] { l.FormKey });
                else cur.GetType().GetMethod("SetToNull", Type.EmptyTypes)?.Invoke(cur, null);
            }
        }
    }

    // Comparable text of a header value; an empty list means the same as an absent one.
    private static string Canon(object? v) => v is System.Collections.ICollection { Count: 0 } ? "null" : ToJson(v)?.ToJsonString() ?? "null";

    private static System.Collections.IList NewEntries(object rec)
    {
        var p = rec.GetType().GetProperty("Entries")!;
        var t = Nullable.GetUnderlyingType(p.PropertyType) ?? p.PropertyType;
        var impl = t.IsInterface ? typeof(Noggog.ExtendedList<>).MakeGenericType(t.GetGenericArguments()[0]) : t;
        var list = (System.Collections.IList)System.Activator.CreateInstance(impl)!;
        p.SetValue(rec, list);
        return list;
    }

    private static object EntryData(object entry) => entry.GetType().GetProperty("Data")?.GetValue(entry) ?? entry;

    private static FormKey RefOf(object entry) =>
        EntryData(entry).GetType().GetProperty("Reference")?.GetValue(EntryData(entry)) is IFormLinkGetter l ? l.FormKey : FormKey.Null;

    // FormKey text with the plugin name lower-cased: plugins write master names in any letter case.
    private static string RefKey(object entry) => RefOf(entry).ToString().ToLowerInvariant();

    private static int LevelOf(object entry)
    {
        var d = EntryData(entry);
        return System.Convert.ToInt32(d.GetType().GetProperty("Level")?.GetValue(d) ?? 0);
    }

    private static System.Collections.IList? EntriesOf(object rec) =>
        rec.GetType().GetProperty("Entries")?.GetValue(rec) as System.Collections.IList;

    // An entry's meaning: reference, level, count, chance none. Padding bytes and master-name case are not part of it.
    private static string EntryKey(object entry)
    {
        var d = EntryData(entry);
        string F(string n) => d.GetType().GetProperty(n)?.GetValue(d)?.ToString() ?? "";
        return $"{RefKey(entry)}|{F("Level")}|{F("Count")}|{F("ChanceNone")}";
    }

    private static bool SameEntries(List<object> a, List<object> b) =>
        a.Count == b.Count && a.Select(EntryKey).OrderBy(x => x, StringComparer.Ordinal).SequenceEqual(b.Select(EntryKey).OrderBy(x => x, StringComparer.Ordinal));
}
