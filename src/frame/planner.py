"""Draft a shot plan with a language model, then check and revise it with real optics.

The model blocks the scene and picks the shots; Frame works out what each
lens actually sees from where the camera stands. Every round the model gets
the exact problems (who falls out of frame, which shot crosses the line, the
distance a lens needs for the size it wants) and returns a corrected plan.
The best plan seen in any round is kept.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable

from . import optics, plan as plan_mod
from .fountain import Script
from .llm import LLM

SYSTEM = """You are a director of photography drafting a shot plan for one scene. You block \
the actors on a top-down floor plan, choose each shot (size, angle, lens, camera position) \
and say in one line what the shot is for. Frame, a geometry checker, will test your plan \
with real camera optics (Super 35, 16:9) and tell you exactly what fails, so place \
cameras with numbers, not guesses.

Floor plan units are metres: x to the right, y up the page (away from the audience), \
z is height. Put the main action near the origin.

Craft rules:
- Open so the audience knows where they are. Give every line of dialogue at least one \
shot that sees the speaker, unless it plays off-screen on purpose (then say so in note).
- Keep every camera on one side of the line between the two axis characters. A shot \
that must cross sets crosses_line true and explains it in note.
- Pick the lens first, then the distance: the frame covers about distance x 14 / lens \
metres of height. Use the distance table you are given.
- Don't cut between two shots of the same size on the same person from nearly the same \
angle (a jump cut): change the size or move 30 degrees or more.
- Re-use a setup (same camera and lens) for repeated singles.
- Shot durations should roughly add up to the scene's estimated seconds.
- A character who enters later gets a blocking mark from their entrance beat; a \
character who sits gets a new mark with height about 1.2.
- Every shot lists in subjects everything that must be visible, and only that."""

_NUM = {"type": "number"}
_POINT2 = {"type": "array", "items": _NUM}

LLM_SCHEMA = {
    "type": "object",
    "properties": {
        "props": {"type": "array", "items": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "x": _NUM, "y": _NUM, "w": _NUM, "d": _NUM, "h": _NUM, "z": _NUM},
            "required": ["name", "x", "y", "w", "d", "h", "z"], "additionalProperties": False}},
        "blocking": {"type": "array", "items": {
            "type": "object",
            "properties": {"character": {"type": "string"}, "beat": {"type": "integer"}, "x": _NUM, "y": _NUM, "height": _NUM},
            "required": ["character", "beat", "x", "y", "height"], "additionalProperties": False}},
        "axis": {"type": "array", "items": {"type": "string"}},
        "shots": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "beats": {"type": "array", "items": {"type": "integer"}},
                "size": {"type": "string", "enum": list(optics.ORDER)},
                "angle": {"type": "string", "enum": sorted(plan_mod.ANGLES)},
                "movement": {"type": "string"},
                "lens": _NUM,
                "camera": {"type": "array", "items": _NUM, "description": "[x, y] or [x, y, z]"},
                "target": {"type": "string", "description": "a character or prop name, or empty to use target_point"},
                "target_point": {"type": "array", "items": _NUM, "description": "[x, y, z] when target is empty"},
                "subjects": {"type": "array", "items": {"type": "string"}},
                "duration": _NUM,
                "description": {"type": "string"},
                "crosses_line": {"type": "boolean"},
                "note": {"type": "string"},
            },
            "required": ["id", "beats", "size", "angle", "movement", "lens", "camera", "target", "target_point",
                         "subjects", "duration", "description", "crosses_line", "note"],
            "additionalProperties": False}},
        "notes": {"type": "string"},
    },
    "required": ["props", "blocking", "axis", "shots", "notes"],
    "additionalProperties": False,
}


def distance_table() -> str:
    lenses = [18, 24, 35, 50, 85]
    rows = ["size  frame height | " + "  ".join(f"{l}mm" for l in lenses)]
    for size, h in optics.SIZES.items():
        rows.append(f"{size:<4}  {h:>5.2f} m      | " + "  ".join(f"{optics.distance_for(size, l):4.1f}" for l in lenses))
    return "Camera-to-subject distance in metres for each size and lens:\n" + "\n".join(rows)


def _point(values, default: tuple[float, ...]) -> list[float]:
    """Pad a short [x] or [x, y] with the default's remaining coordinates."""
    v = [float(x) for x in (values or [])][: len(default)]
    return v + list(default[len(v):])


def to_shots_json(reply: dict, title: str, scene: int, planner: str) -> dict:
    """The model's flat reply in Frame's shots.json format."""
    blocking: dict[str, list] = {}
    for m in reply.get("blocking", []):
        name = str(m.get("character", "")).upper().strip()
        if not name:
            continue
        blocking.setdefault(name, []).append({
            "beat": int(m.get("beat", 1)), "pos": [float(m.get("x", 0)), float(m.get("y", 0))],
            "height": float(m.get("height", plan_mod.STANDING)) or plan_mod.STANDING})
    for marks in blocking.values():
        marks.sort(key=lambda m: m["beat"])
    shots = []
    for i, s in enumerate(reply.get("shots", []), 1):
        tgt = str(s.get("target", "")).strip()
        shot = {
            "id": str(s.get("id") or i),
            "beats": [int(b) for b in s.get("beats", [])],
            "size": s.get("size", "MS"),
            "angle": s.get("angle", "eye"),
            "movement": s.get("movement", "static") or "static",
            "lens": float(s.get("lens", 35)),
            # [x, y] lets Frame pick the height from the angle; keep z only when given.
            "camera": _point(s.get("camera"), (0.0, -3.0, 0.0))[: max(2, min(3, len(s.get("camera") or [])))],
            "target": tgt if tgt else _point(s.get("target_point"), (0.0, 0.0, 1.5)),
            "subjects": [str(x) for x in s.get("subjects", [])],
            "duration": float(s.get("duration", 0)),
            "description": s.get("description", ""),
        }
        if s.get("crosses_line"):
            shot["crosses_line"] = True
        if s.get("note"):
            shot["note"] = s["note"]
        shots.append(shot)
    props = []
    for p in reply.get("props", []):
        d = {k: p[k] for k in ("name", "x", "y", "w", "d", "h") if k in p}
        if p.get("z"):
            d["z"] = p["z"]
        props.append(d)
    return {
        "title": title,
        "scene": scene,
        "planner": planner,
        "set": {"props": props},
        "blocking": blocking,
        "axis": [str(a).upper() for a in reply.get("axis", [])][:2],
        "shots": shots,
        "notes": reply.get("notes", ""),
    }


def from_shots_json(data: dict) -> dict:
    """shots.json back into the model's flat shape, for a revision prompt."""
    blocking = []
    for name, marks in data.get("blocking", {}).items():
        if isinstance(marks, dict):
            marks = [marks]
        for m in marks:
            blocking.append({"character": name, "beat": m.get("beat", 1), "x": m["pos"][0], "y": m["pos"][1],
                             "height": m.get("height", plan_mod.STANDING)})
    shots = []
    for s in data.get("shots", []):
        tgt = s.get("target")
        shots.append({**{k: v for k, v in s.items() if k != "target"},
                      "target": tgt if isinstance(tgt, str) else "",
                      "target_point": tgt if isinstance(tgt, list) else []})
    props = [{"z": 0, **p} for p in data.get("set", {}).get("props", [])]
    return {"props": props, "blocking": blocking, "axis": data.get("axis", []), "shots": shots,
            "notes": data.get("notes", "")}


def evaluate(data: dict, script: Script) -> plan_mod.Plan:
    p = plan_mod.build(data)
    return plan_mod.check(p, script.scene(p.scene))


def score(p: plan_mod.Plan) -> tuple:
    """Lower is better: things to fix, then things to check."""
    fix = len(p.errors) + sum(len(s.problems) for s in p.shots)
    warn = len(p.warnings) + sum(len(s.warnings) for s in p.shots)
    return (fix, warn)


def problems_text(p: plan_mod.Plan) -> str:
    lines = []
    for s in p.shots:
        for m in s.problems:
            lines.append(f"- shot {s.id} MUST FIX: {m}")
        for m in s.warnings:
            if "marked as intended" not in m:
                lines.append(f"- shot {s.id} should fix: {m}")
    for e in p.errors:
        lines.append(f"- scene MUST FIX: {e}")
    for w in p.warnings:
        lines.append(f"- scene should fix: {w}")
    return "\n".join(lines)


def draft_prompt(script: Script, scene_n: int) -> str:
    from .fountain import brief
    return (
        "Plan the shots for this scene. Beats are numbered; every beat needs a shot.\n\n"
        f"{json.dumps(brief(script, scene_n), ensure_ascii=False, indent=1)}\n\n"
        f"{distance_table()}\n\n"
        "Return props, blocking, axis, shots (in cut order) and notes."
    )


def revise_prompt(current: dict, p: plan_mod.Plan) -> str:
    return (
        "Frame checked your plan. Fix every MUST FIX and as many should-fix items as you can "
        "without breaking anything else. Move cameras or change lenses rather than relabelling "
        "sizes. Return the whole corrected plan.\n\n"
        f"Problems:\n{problems_text(p)}\n\n"
        f"{distance_table()}\n\n"
        f"Your plan:\n{json.dumps(from_shots_json(current), ensure_ascii=False)}"
    )


@dataclass
class Outcome:
    data: dict
    plan: plan_mod.Plan
    rounds: list[dict] = field(default_factory=list)


def plan_scene(
    script: Script,
    llm: LLM,
    scene_n: int = 1,
    rounds: int = 3,
    log: Callable[[str], None] = lambda s: None,
) -> Outcome:
    scene = script.scene(scene_n)
    who = f"{llm.describe()} via frame plan. Draft for the director and DP to review."
    log(f"blocking scene {scene.n} ({len(scene.beats)} beats) with {llm.describe()}")
    data = to_shots_json(llm.json(SYSTEM, draft_prompt(script, scene.n), LLM_SCHEMA), script.title, scene.n, who)
    p = evaluate(data, script)
    best = (score(p), data, p)
    history = [{"round": 0, **p.summary()}]
    log(f"draft: {_fmt(p)}")
    for r in range(1, rounds + 1):
        if not problems_text(p):
            break
        log(f"round {r}: sending {score(p)[0]} problems and {score(p)[1]} warnings back")
        try:
            data = to_shots_json(llm.json(SYSTEM, revise_prompt(data, p), LLM_SCHEMA), script.title, scene.n, who)
        except (KeyError, TypeError, ValueError) as e:
            log(f"round {r}: unusable reply ({e}); keeping the best plan so far")
            break
        p = evaluate(data, script)
        history.append({"round": r, **p.summary()})
        log(f"round {r}: {_fmt(p)}")
        if score(p) < best[0]:
            best = (score(p), data, p)
        else:
            data, p = best[1], best[2]  # revise from the best plan, not a worse one
    return Outcome(data=best[1], plan=best[2], rounds=history)


def _fmt(p: plan_mod.Plan) -> str:
    s = p.summary()
    return f"{s['shots']} shots: {s['ok']} ok, {s['warn']} to check, {s['fix']} to fix, {s['plan_problems']} scene problems"
