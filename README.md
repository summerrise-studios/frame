<img src=".github/banner.png" alt="Frame: AI pre-visualization, by Summer Rise Studios" width="100%">

<p>
  <a href="LICENSE"><img alt="License: AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-ff7445?style=flat-square"></a>
  <img alt="Status: v1 prototype" src="https://img.shields.io/badge/status-v1%20prototype-5e5a53?style=flat-square">
  <a href="https://github.com/summerrise-studios/frame/actions/workflows/tests.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/summerrise-studios/frame/tests.yml?branch=main&label=tests&style=flat-square"></a>
  <a href="https://www.summerrise.studio"><img alt="Website: summerrise.studio" src="https://img.shields.io/badge/web-summerrise.studio-11100f?style=flat-square"></a>
</p>

# Frame

**See the scene before the set.**

Frame helps directors previsualize a scene before the set is built: from a script page to a checked shot plan, a floor plan and a storyboard.

## The idea

Seeing a scene before it's built lets a director make decisions about framing, light, and staging while changes are still cheap.

## The prototype

<img src="docs/previz.png" alt="Frame previz for an example scene: a floor plan with camera positions and fields of view, and storyboard frames for each shot" width="100%">

The first prototype turns one screenplay scene into a shot plan you can check
and see:

- **A language model plans the shots.** It blocks the scene, then chooses each
  shot's size, lens, angle, move and camera position.
- **The `frame` tool checks them with real camera geometry.** It reads the
  script ([Fountain](https://fountain.io) format), works out what each lens
  actually sees from where the camera stands, and flags:
  - subjects that fall outside the frame;
  - a size the lens and distance can't give (a "CU" that's really a medium shot);
  - shots that cross the 180-degree line and would flip screen direction;
  - possible jump cuts, uncovered beats, unseen speakers, and pacing that's far
    off the script's length.
- **The loop revises.** Every problem goes back to the model with the numbers
  (who falls out of frame, the distance a lens needs for the size it wants),
  and the best plan from any round is kept.
- **It draws the result:** a top-down floor plan with every camera and its
  field of view, and a storyboard frame for each shot, projected through that
  shot's lens.

Worked example, an original scene called *Last Train*:
[script](examples/last-train/scene.fountain) ·
[shot plan](examples/last-train/shots.json) ·
[previz page](examples/last-train/previz.html) (download it and open it in a browser).

### Try it

Needs Python 3.10 or newer. The core has no other dependencies.

```bash
git clone https://github.com/summerrise-studios/frame.git
cd frame
pip install -e ".[claude]"
frame serve                                   # the workbench, in your browser
frame plan scenes/my-scene.fountain           # writes shots.json and previz.html
```

`frame serve` opens a local workbench: paste a scene, press *Plan shots with
AI*, then edit the plan and watch the floor plan and storyboard redraw as you
type. Download `shots.json` or the previz page.

The tools that need no model at all:

```bash
frame scene examples/last-train/scene.fountain
frame check examples/last-train/scene.fountain examples/last-train/shots.json
frame render examples/last-train/scene.fountain examples/last-train/shots.json
```

### Which model plans the shots

| Backend | How to use it | Notes |
|---|---|---|
| Claude (default when configured) | set `ANTHROPIC_API_KEY`, `--llm claude` | Claude Opus 5.5 with adaptive thinking and structured outputs. The quality path. |
| Gemini (free tier) | set `GEMINI_API_KEY` from [Google AI Studio](https://aistudio.google.com/api-keys), `--llm gemini` | gemini-3.5-flash by default. Planned the example scene cleanly on the first draft, in about a minute. |
| Ollama (local, free) | install [Ollama](https://ollama.com), `ollama pull qwen2.5:7b`, `--llm ollama --model qwen2.5:7b` | Runs offline. On a 6 GB laptop GPU, qwen2.5:7b planned the example scene in about 5 minutes and passed the check, with plainer coverage (10 shots, mostly singles). |
| Claude Code | open the repo in Claude Code: *"Use the frame skill to plan the shots for scenes/my-scene.fountain"* | The [`frame` skill](.claude/skills/frame/SKILL.md) runs the same loop. |

### Limits

- Storyboard frames are schematic: simple figures and boxes, not rendered images.
- The geometry assumes a Super 35 sensor at 16:9 and people as simple shapes.
- Characters hold one mark per beat; moves within a shot aren't animated yet.
- One scene per shot plan. Lighting isn't modelled yet.
- Only use scripts you wrote or have the rights to.

## Status

**v1 prototype.** Parsing, the camera checks, the planning loop, the drawing
and the workbench work end to end and are tested. Watch this repository, or
[join the list](https://www.summerrise.studio/#contact) to hear about demos,
releases and research notes.

## Contributing

Ideas, feedback, and research pointers are welcome: [open an issue](https://github.com/summerrise-studios/frame/issues/new/choose). Please read the [contributing guide](https://github.com/summerrise-studios/.github/blob/main/CONTRIBUTING.md) and [code of conduct](https://github.com/summerrise-studios/.github/blob/main/CODE_OF_CONDUCT.md) first. To report a security problem, follow the [security policy](https://github.com/summerrise-studios/.github/blob/main/SECURITY.md).

## License

Frame is open source under the [GNU Affero General Public License v3.0](LICENSE).
You can use, study, change, and share it. If you run a modified version as a
network service, you must offer its users the source code of your changes.

For hosted plans, support, or commercial licensing, contact
[jampanikomal@summerrise.studio](mailto:jampanikomal@summerrise.studio).

---

Built by [Summer Rise Studios](https://www.summerrise.studio) · [LinkedIn](https://www.linkedin.com/company/summerrise-studios) · [X](https://x.com/SummerRiseStudi) · [Instagram](https://www.instagram.com/summerrisestudios/)
