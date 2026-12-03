"""Records patch plans: validated here, applied by the records worker (`patch` verb).

A plan is JSON:

    {"schema": "f4forge-records-patch/1",
     "target": "MyPatch.esp",                      # optional; --target wins
     "light": false,                               # new target only: set the ESL flag
     "operations": [
       {"op": "override", "formkey": "004822:Fallout4.esm", "set": {"BaseDamage": 24, "Capacity": 15}},
       {"op": "override", "formkey": "004822:Fallout4.esm", "add": {"Keywords": ["0A1234:MyMod.esp"]}},
       {"op": "new", "type": "KYWD", "edid": "MyPatch_Kw"},
       {"op": "edit", "edid": "MyPatch_Kw", "set": {"Notes": "made by a plan"}}]}

Field names are the keys `f4forge plugin export` writes in YAML (Mutagen property names); nested fields use dots.
Values: numbers, strings, booleans, enum names ("A, B" for flags), FormKeys for links, null to clear. `add` and
`remove` take a FormKey or a list of them and edit a list of links (Keywords), or entry objects for a leveled
list ({"Entries": [{"Level": 5, "Reference": "<FormKey>", "Count": 1}]}; remove matches the Reference). Anything the plan cannot
express goes through `plugin export` -> edit YAML -> `plugin build`.
"""
from __future__ import annotations

import re
from pathlib import Path

from .util import ForgeError, load_json

SCHEMA = "f4forge-records-patch/1"
FORMKEY = re.compile(r"^[0-9A-Fa-f]{6}:[^:/\\]+\.(esm|esp|esl)$", re.I)  # the worker accepts any letter case
# EditorIDs the game and the worker store without loss (cp1252, no spaces): letters, digits, underscores.
EDID = re.compile(r"^[A-Za-z0-9_]+$")
FIELD = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
OPS = ("override", "new", "edit")


def _err(i, msg, fix=""):
    return {"operation": i, "message": msg, "fix": fix}


def validate(plan: dict) -> list[dict]:
    errs = []
    if not isinstance(plan, dict):
        return [_err(0, "a plan is a JSON object")]
    if plan.get("schema") != SCHEMA:
        errs.append(_err(0, f"schema must be {SCHEMA!r}", f'add "schema": "{SCHEMA}"'))
    ops = plan.get("operations")
    if not isinstance(ops, list) or not ops:
        return errs + [_err(0, "operations must be a non-empty list")]
    for i, op in enumerate(ops, 1):
        if not isinstance(op, dict):
            errs.append(_err(i, "an operation is an object"))
            continue
        kind = op.get("op")
        if kind not in OPS:
            errs.append(_err(i, f"op must be one of {', '.join(OPS)}"))
            continue
        if kind == "override" and not FORMKEY.match(str(op.get("formkey", ""))):
            errs.append(_err(i, "override needs formkey like 004822:Fallout4.esm"))
        if kind == "new":
            if not re.fullmatch(r"[A-Za-z0-9_]{4}", str(op.get("type", ""))):
                errs.append(_err(i, "new needs a 4-letter type such as MISC, KYWD, WEAP"))
            if not EDID.match(str(op.get("edid", ""))):
                errs.append(_err(i, "new needs an edid of letters, digits and underscores"))
        if kind == "edit" and not (FORMKEY.match(str(op.get("formkey", ""))) or op.get("edid")):
            errs.append(_err(i, "edit needs the formkey or edid of a record already in the target"))
        for key in ("set", "add", "remove"):
            block = op.get(key)
            if block is None:
                continue
            if not isinstance(block, dict) or not block:
                errs.append(_err(i, f"{key} must be a non-empty object of field: value"))
                continue
            for field, value in block.items():
                if not FIELD.match(field):
                    errs.append(_err(i, f"{key}: {field!r} is not a field path"))
                if key in ("add", "remove"):
                    vals = value if isinstance(value, list) else [value]

                    def ok(v):
                        if isinstance(v, str):
                            return bool(FORMKEY.match(v))
                        # a structured element (leveled-list entry): needs a Reference FormKey
                        return isinstance(v, dict) and isinstance(v.get("Reference"), str) and bool(FORMKEY.match(v["Reference"]))
                    if not vals or not all(ok(v) for v in vals):
                        errs.append(_err(i, f"{key} {field}: values must be FormKeys or entries with a Reference FormKey"))
        if not any(op.get(k) for k in ("set", "add", "remove")) and kind != "new":
            errs.append(_err(i, f"{kind} without set, add or remove changes nothing"))
    return errs


def load(path: Path) -> dict:
    try:
        plan = load_json(path)
    except (OSError, ValueError) as e:
        raise ForgeError(f"cannot read the plan {path}: {e}", "a plan is a JSON file")
    errs = validate(plan)
    if errs:
        raise ForgeError(f"the plan has {len(errs)} problem(s): " + "; ".join(f"#{e['operation']} {e['message']}" for e in errs[:5]),
                         "f4forge records patch <plan> --check lists them all")
    return plan


def plugins_named(plan: dict) -> list[str]:
    """Plugins the plan's FormKeys point at (to restrict a load order to what the plan needs)."""
    names = []
    for op in plan["operations"]:
        vals = [op.get("formkey")] + [v for k in ("set", "add", "remove") for v in (op.get(k) or {}).values()]
        for v in vals:
            for x in (v if isinstance(v, list) else [v]):
                if isinstance(x, dict):
                    x = x.get("Reference")
                if isinstance(x, str) and FORMKEY.match(x):
                    n = x.split(":", 1)[1]
                    if n not in names:
                        names.append(n)
    return names
