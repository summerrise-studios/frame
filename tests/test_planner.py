import copy
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from frame import fountain, llm, planner, web

EX = Path(__file__).resolve().parents[1] / "examples" / "last-train"
SCRIPT = fountain.load(EX / "scene.fountain")
SHOTS = json.loads((EX / "shots.json").read_text(encoding="utf-8"))


class FakeLLM(llm.LLM):
    def __init__(self, replies):
        super().__init__(name="fake", model="scripted")
        self.replies, self.prompts = list(replies), []

    def json(self, system, prompt, schema):
        self.calls += 1
        self.prompts.append(prompt)
        return copy.deepcopy(self.replies.pop(0))


def flat(data):
    return planner.from_shots_json(data)


def test_round_trip_keeps_the_plan():
    again = planner.to_shots_json(flat(SHOTS), SHOTS["title"], 1, "x")
    a = planner.evaluate(SHOTS, SCRIPT).summary()
    b = planner.evaluate(again, SCRIPT).summary()
    assert a == b
    assert again["blocking"]["ARJUN"][1]["height"] == 1.2


def test_short_points_are_padded():
    reply = flat(SHOTS)
    reply["shots"][0]["camera"] = [1.0]
    reply["shots"][0]["target"] = ""
    reply["shots"][0]["target_point"] = [0.5, 0.5]
    out = planner.to_shots_json(reply, "t", 1, "x")
    assert out["shots"][0]["camera"] == [1.0, -3.0]
    assert out["shots"][0]["target"] == [0.5, 0.5, 1.5]


def test_loop_sends_problems_back_and_keeps_the_best_plan():
    broken = flat(SHOTS)
    # Turn shot 2's camera around so Lakshmi is behind it.
    broken["shots"][1]["camera"] = [-0.3, 3.0, 1.45]
    broken["shots"][1]["target"] = ""
    broken["shots"][1]["target_point"] = [-0.3, 6.0, 1.45]
    worse = copy.deepcopy(broken)
    worse["shots"] = worse["shots"][:2]  # drops coverage of most beats
    fake = FakeLLM([broken, worse, flat(SHOTS)])
    out = planner.plan_scene(SCRIPT, fake, 1, rounds=3)
    assert fake.calls == 3
    assert "MUST FIX" in fake.prompts[1] and "LAKSHMI" in fake.prompts[1]
    # The third prompt revises from the best plan so far (broken), not the worse one.
    assert '"id": "6A"' in fake.prompts[2]
    assert planner.score(out.plan) == planner.score(planner.evaluate(SHOTS, SCRIPT))
    assert [r["round"] for r in out.rounds] == [0, 1, 2]


def test_a_clean_draft_needs_no_revision():
    clean = planner.evaluate(SHOTS, SCRIPT)
    fake = FakeLLM([flat(SHOTS)] * 4)
    out = planner.plan_scene(SCRIPT, fake, 1, rounds=3)
    if not planner.problems_text(clean):
        assert fake.calls == 1
    assert out.plan.summary()["shots"] == len(SHOTS["shots"])


def test_distance_table_matches_the_optics():
    table = planner.distance_table()
    assert "MCU" in table and "50mm" in table


def test_llm_schema_is_strict():
    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(planner.LLM_SCHEMA)


@pytest.fixture
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def post(url, data, headers=None):
    req = urllib.request.Request(url, json.dumps(data).encode(), {"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def test_workbench_renders_a_plan(server):
    with urllib.request.urlopen(server + "/") as r:
        assert b"Frame workbench" in r.read()
    text = (EX / "scene.fountain").read_text(encoding="utf-8")
    assert post(server + "/api/scenes", {"script": text})["scenes"][0]["n"] == 1
    res = post(server + "/api/render", {"script": text, "shots": SHOTS})
    assert res["summary"]["shots"] == len(SHOTS["shots"])
    assert "<svg" in res["html"]


def test_workbench_refuses_cross_origin(server):
    with pytest.raises(urllib.error.HTTPError) as e:
        post(server + "/api/scenes", {"script": ""}, {"Origin": "http://evil.example"})
    assert e.value.code == 403
