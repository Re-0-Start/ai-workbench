"""Game tools. Fixtures are generated locally and do not require a display."""
import base64
import hashlib
import itertools
import json
from pathlib import Path
import random
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from collections import deque

from tests.support import Sandbox
from packs import game
from PIL import Image, ImageSequence


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def brute_force(rows):
    """Independent shortest path oracle over (x, y, remaining stars)."""
    cells = {(x, y): ch for y, row in enumerate(rows) for x, ch in enumerate(row)}
    start = next(pos for pos, ch in cells.items() if ch == "S")
    stars = frozenset(pos for pos, ch in cells.items() if ch == "*")
    seen = {(start, stars)}
    queue = deque([(start, stars, 0)])
    while queue:
        (x, y), stars, cost = queue.popleft()
        if not stars and cells[x, y] == "E":
            return cost
        for pos in ((x, y - 1), (x + 1, y), (x, y + 1), (x - 1, y)):
            state = pos, stars - {pos}
            if cells.get(pos, "#") != "#" and state not in seen:
                seen.add(state)
                queue.append((*state, cost + 1))
    return -1


class GameTools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.ctx = Sandbox(self.root)
        self.serial = itertools.count()

    def run_op(self, name, **params):
        self.ctx.output = self.root / str(next(self.serial))
        self.ctx.output.mkdir()
        op = "game." + name
        result = game.run(op, params, self.ctx)
        self.assertTrue(set(game.SPECS[op]["outputs"]) <= set(result))
        json.dumps(result, allow_nan=False)
        return result

    def write(self, name, data):
        path = self.root / name
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return str(path)

    def png(self, name, size, color=(22, 180, 210, 127)):
        pic = Image.new("RGBA", size, color)
        pic.putpixel((0, 0), (7, 8, 9, 0))
        pic.putpixel((size[0] - 1, size[1] - 1), (228, 198, 17, 255))
        path = self.root / name
        pic.save(path)
        return str(path)

    def test_atlas_roundtrip_no_overlap_extruded_corners(self):
        rnd = random.Random(134)
        names = [self.png(f"精灵-{i}.png", (rnd.randint(2, 31), rnd.randint(3, 24))) for i in range(30)]
        result = self.run_op("atlas_pack", sprites=names, max_size=256, padding=3)
        self.assertTrue(all(dim & (dim - 1) == 0 for dim in result["size"]))
        manifest = read_json(result["manifest"])
        self.assertEqual(list(manifest["frames"]), [Path(path).name for path in names])
        with Image.open(result["atlas"]) as sheet:
            occupied = set()
            for item in manifest["frames"].values():
                r = item["frame"]
                x, y, w, h = (r[k] for k in ("x", "y", "w", "h"))
                for j in range(y - 3, y + h + 3):
                    for i in range(x - 3, x + w + 3):
                        self.assertNotIn((i, j), occupied)
                        occupied.add((i, j))
                        self.assertTrue(0 <= i < sheet.width and 0 <= j < sheet.height)
                self.assertEqual(sheet.getpixel((x - 3, y - 3)), (7, 8, 9, 0))
                self.assertEqual(sheet.getpixel((x + w + 2, y + h + 2)), (228, 198, 17, 255))
        restored = self.run_op("atlas_unpack", atlas=result["atlas"], manifest=result["manifest"])
        self.assertEqual(len(restored["frames"]), len(names))
        for source, dest in zip(names, restored["frames"]):
            with Image.open(source) as a, Image.open(dest) as b:
                self.assertEqual((a.size, a.tobytes()), (b.size, b.tobytes()))

    def test_no_extrusion_and_small_fixed_limit(self):
        sprite = self.png("sample.png", (17, 9))
        result = self.run_op("atlas_pack", sprites=[sprite], padding=1, extrude=False, power_of_two=False)
        self.assertEqual(result["size"], [19, 11])
        with Image.open(result["atlas"]) as sheet:
            self.assertEqual(sheet.getpixel((18, 10)), (0, 0, 0, 0))
        with self.assertRaises(ValueError):
            self.run_op("atlas_pack", sprites=[sprite], max_size=16)
        with self.assertRaises(ValueError):
            self.run_op("atlas_pack", sprites=[sprite, sprite])
        with self.assertRaises(ValueError):
            self.run_op("atlas_pack", sprites=[self.write("broken.png", "not png")])

    def test_untrusted_atlas_names_and_coordinates(self):
        atlas = self.png("atlas.png", (12, 12))
        def unpack(**extra):
            item = {"frame": dict(x=0, y=1, w=2, h=3), **extra}
            data = {"frames": {"../escaped.png": item}, "meta": {"image": "//example.invalid"}}
            return self.run_op("atlas_unpack", atlas=atlas, manifest=self.write("frames.json", data))
        f = Path(unpack()["frames"][0])
        self.assertEqual(f.parent, self.ctx.output)
        self.assertFalse((self.root / "escaped.png").exists())
        for item in ({"rotated": True}, {"trimmed": True}, {"frame": dict(x=-1, y=0, w=1, h=1)},
                     {"frame": dict(x=0, y=0, w=13, h=1)}, {"frame": dict(x=0, y=True, w=3, h=1)}):
            with self.assertRaises(ValueError):
                unpack(**item)
        with self.assertRaises(ValueError):
            self.run_op("atlas_unpack", atlas=atlas, manifest=self.write("partial.json", '{"frames":{},"frames":{}}'))

    def test_sprite_pipeline_gif_timing_and_slice(self):
        sprite = self.run_op("sprite_create", primary="#ef7754", scale=2)
        self.assertEqual(sprite["count"], 8)
        result = self.run_op("sprite_preview", frames=sprite["frames"], scale=2, fps=12, ping_pong=True)
        self.assertEqual(result["count"], 14)
        self.assertEqual(result["duration_ms"], 1170)
        with Image.open(result["animation"]) as gif:
            self.assertEqual(gif.size, tuple(n * 2 for n in sprite["size"]))
            self.assertEqual(gif.info["loop"], 0)
            durations = [frame.info["duration"] for frame in ImageSequence.Iterator(gif)]
            self.assertEqual(sum(durations), result["duration_ms"])
            self.assertGreater(len(durations), 6)
        w, h = sprite["size"]
        restored = self.run_op("sprite_slice", sheet=result["sheet"], width=w, height=h, count=8)
        restored2 = self.run_op("atlas_unpack", atlas=result["sheet"], manifest=result["manifest"])
        for a, b, c in zip(sprite["frames"], restored["frames"], restored2["frames"], strict=True):
            with Image.open(a) as one, Image.open(b) as two, Image.open(c) as three:
                self.assertEqual(one.tobytes(), two.tobytes())
                self.assertEqual(two.tobytes(), three.tobytes())
        with self.assertRaises(ValueError):
            self.run_op("sprite_preview", frames=[sprite["frames"][0], self.png("big.png", (10, 10))])

    def test_grid_padding_and_rejection_of_partial_tiles(self):
        sheet = self.png("sheet.png", (16, 11))
        sliced = self.run_op("sprite_slice", sheet=sheet, width=4, height=4, margin=1, spacing=1)
        self.assertEqual(sliced["count"], 6)
        with self.assertRaises(ValueError):
            self.run_op("sprite_slice", sheet=sheet, width=4, height=3)
        with self.assertRaises(ValueError):
            self.run_op("sprite_slice", sheet=sheet, width=1, height=1)

    def test_levels_are_repeatable_connected_and_exactly_solvable(self):
        for seed in range(16):
            with self.subTest(seed=seed):
                p = dict(seed=seed, width=7 + seed % 8, height=8 + seed % 3, loops=(seed % 4) / 3, beacons=seed % 5)
                a = self.run_op("level_generate", **p)
                b = self.run_op("level_generate", **p)
                data = read_json(a["level"])
                self.assertEqual(read_json(b["level"]), data)
                rows = data["rows"]
                self.assertEqual(len(rows), p["height"])
                self.assertEqual(set(map(len, rows)), {p["width"]})
                self.assertEqual("".join(rows).count("*"), p["beacons"])
                self.assertTrue(all(row[0] == row[-1] == "#" for row in rows))
                self.assertEqual(rows[0], "#" * p["width"])
                self.assertEqual(rows[-1], "#" * p["width"])
                info = self.run_op("level_check", level=a["level"])
                self.assertTrue(info["connected"] and info["solvable"])
                self.assertEqual(info["shortest_steps"], brute_force(rows))
                self.assertEqual(info["shortest_steps"], len(info["solution"]))
                self.assertEqual(info["shortest_steps"], a["shortest_steps"])
                played = self.run_op("level_check", level=a["level"], moves=info["solution"])
                self.assertEqual(played["simulation"]["state"], "won")
                self.assertEqual(played["simulation"]["collected"], p["beacons"])
                self.assertEqual(self.run_op("level_check", level=a["text"])["solution"], info["solution"])

    def test_wall_exit_revisit_energy_boundary_and_terminal_freeze(self):
        path = self.write("edge.json", {"rows": ["SE*", "###", "..."], "budget": 3})
        result = self.run_op("level_check", level=path, moves="uurrlrr")
        self.assertTrue(result["solvable"])
        self.assertFalse(result["connected"])
        self.assertEqual(result["solution"], "RRL")
        self.assertEqual(result["simulation"], dict(state="won", position=[1, 0], collected=1, remaining=0, steps=3, blocked=2))
        lost = self.run_op("level_check", level=path, moves="RLRL")
        self.assertEqual(lost["simulation"]["state"], "lost")
        self.assertEqual(lost["simulation"]["steps"], 3)

    def test_unreachable_and_underbudget_levels_are_diagnosed(self):
        for rows, cost in ((["S#E"], -1), (["S*E"], 2), (["SE#*"], -1)):
            level = self.write("bad.json", dict(rows=rows, budget=1))
            info = self.run_op("level_check", level=level)
            self.assertFalse(info["solvable"])
            self.assertEqual(info["shortest_steps"], cost)
            with self.assertRaises(ValueError):
                self.run_op("export_web", level=level)
        for rows in ([], ["S"], ["S.E", "."], ["SSE"], ["S?E"], ["S*********E"], ["S" + "." * 60 + "E"]):
            with self.assertRaises(ValueError):
                self.run_op("level_check", level=self.write("bad.json", dict(rows=rows)))
        with self.assertRaises(ValueError):
            self.run_op("level_check", level=self.write("bad.txt", "SE"), moves="L<script>")

    def test_tiled_layers_masks_and_archive(self):
        path = self.write("cross.txt", "S#.\n###\n*#E")
        export = self.run_op("tilemap_export", level=path, tile_size=16)
        data = read_json(export["map"])
        self.assertEqual(data["layers"][0]["data"], [17, 5, 17, 3, 16, 9, 17, 2, 17])
        markers = data["layers"][1]["objects"]
        self.assertEqual([obj["type"] for obj in markers], ["spawn", "beacon", "exit"])
        self.assertEqual((markers[-1]["x"], markers[-1]["y"]), (40, 40))
        self.assertEqual(data["nextobjectid"], 4)
        with Image.open(export["tileset"]) as tiles, Image.open(export["preview"]) as preview:
            self.assertEqual(tiles.size, (272, 16))
            self.assertEqual(preview.size, (48, 48))
        with zipfile.ZipFile(export["bundle"]) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(set(archive.namelist()), {Path(export["map"]).name, data["tilesets"][0]["image"]})
        again = self.run_op("tilemap_export", level=path, tile_size=16, tileset=export["tileset"])
        self.assertEqual(Path(again["preview"]).read_bytes(), Path(export["preview"]).read_bytes())
        with self.assertRaises(ValueError):
            self.run_op("tilemap_export", level=path, tileset=self.png("tiny.png", (40, 20)))

    def test_offline_html_contains_data_not_injected_scripts(self):
        title = "</script><script>oops()</script>"
        avatar = self.run_op("sprite_create")
        result = self.run_op("export_web", title=title, frames=avatar["frames"], hints=False)
        html = Path(result["html"]).read_text(encoding="utf-8")
        self.assertNotIn(title, html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertIn("Content-Security-Policy", html)
        self.assertIn("data:image/png;base64,", html)
        payload = json.loads(re.search(r'<script type="application/json" id="course">(.*?)</script>', html, re.S)[1])
        self.assertEqual(payload["title"], title)
        self.assertFalse(payload["hints"])
        self.assertEqual(payload["rows"], read_json(result["level"])["rows"])
        self.assertEqual(payload["budget"], result["budget"])
        self.assertTrue(self.run_op("level_check", level=result["level"])["solvable"])
        script = re.search(r"<script>(.*?)</script>", html, re.S)[1]
        sha = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
        self.assertIn("script-src 'sha256-" + sha + "'", html)

    def test_tiny_and_maximum_supported_levels(self):
        tiny = self.write("tiny.txt", "SE")
        self.assertEqual(self.run_op("level_check", level=tiny, moves="R")["simulation"]["state"], "won")
        seed = 202612
        generated = self.run_op("level_generate", width=49, height=35, seed=seed, beacons=8, loops=0, slack=0)
        info = self.run_op("level_check", level=generated["level"])
        self.assertEqual(info["budget"], len(info["solution"]))
        played = self.run_op("level_check", level=generated["level"], moves=info["solution"])["simulation"]
        self.assertEqual((played["state"], played["remaining"], played["collected"]), ("won", 0, 8))

    def test_published_examples_and_replay(self):
        source = self.ctx.root / "examples" / "game"
        for name in ("level.json", "generate.json", "sprite.json", "replay.json", "export.json"):
            shutil.copyfile(source / name, self.root / name)
        info = self.run_op("level_check", **read_json(self.root / "replay.json"))
        self.assertEqual(info["shortest_steps"], 46)
        self.assertEqual(info["simulation"], dict(state="won", position=[13, 9],
                         collected=3, remaining=17, steps=46, blocked=0))
        self.assertEqual(self.run_op("export_web", **read_json(self.root / "export.json"))["budget"], 63)
        custom = self.run_op("level_generate", **read_json(self.root / "generate.json"))
        drone = self.run_op("sprite_create", **read_json(self.root / "sprite.json"))
        page = self.run_op("export_web", level=custom["level"], frames=drone["frames"])
        self.assertEqual(page["beacons"], 4)
        self.assertEqual(page["shortest_steps"], custom["shortest_steps"])
        example = (source / "tidelight.html").read_text(encoding="utf-8")
        fresh = Path(self.run_op("export_web")["html"]).read_text(encoding="utf-8")
        # Compare source and course rules without depending on a particular zlib release.
        for text in (example, fresh):
            self.assertIn("SIGNAL RECEIVED", text)
        self.assertEqual(re.sub(r'data:image/png;base64,[^"]+', "", example),
                         re.sub(r'data:image/png;base64,[^"]+', "", fresh))

    @unittest.skipUnless(shutil.which("node"), "Optional Node.js runtime for UI events")
    def test_browser_controls_use_bundled_engine(self):
        level = self.write("short.json", {"rows": ["S*E"], "budget": 2})
        result = self.run_op("export_web", level=level)
        html = Path(result["html"]).read_text(encoding="utf-8")
        payload = re.search(r'<script type="application/json" id="course">(.*?)</script>', html, re.S)[1]
        fixture = {"ids": re.findall(r'\bid="(\w+)"', html), "course": payload}
        # A minimal test double exercises event wiring. Browser rendering is not emulated.
        driver = """
const assert = require('node:assert/strict');
const fixture = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const listeners = {}, nodes = {};
const noop = () => {};
const context = new Proxy({}, {get: (obj, key) => obj[key] ?? noop});
const stub = id => ({
  style: {setProperty: noop}, classList: {add: noop, toggle: noop, remove: noop},
  setAttribute: noop, getContext: () => context, setPointerCapture: noop,
  addEventListener: (name, callback) => {listeners[id + '.' + name] = callback;}
});
for (const id of fixture.ids) nodes[id] = stub(id);
nodes.course.textContent = fixture.course;
global.Relay = require('./engine.js');
global.document = {getElementById: id => nodes[id], documentElement: stub('root')};
global.window = {...stub('window'), matchMedia: () => ({matches:true}), requestAnimationFrame: noop};
global.Image = class {set src(value) {this.height = 48; this.onload();}};
require('./view.js');
const press = key => listeners['window.keydown']({key, preventDefault:noop});
assert.equal(nodes.remaining.textContent, 2);
press("h");
assert.match(nodes.message.textContent, /向右/);
press("ArrowRight");
assert.equal(nodes.collected.textContent, "1 / 1");
listeners['keyR.click']();
assert.equal(nodes.overlay.hidden, false);
assert.equal(nodes.signal.textContent, "SIGNAL RECEIVED");
listeners['back.click']();
assert.equal(nodes.overlay.hidden, true);
press("a");
assert.equal(nodes.signal.textContent, "POWER DEPLETED");
press("z");
assert.equal(nodes.remaining.textContent, 1);
listeners['chart.pointerdown']({isPrimary:true, button:0, clientX:0, clientY:0});
listeners['chart.pointerup']({isPrimary:true, clientX:32, clientY:1});
assert.equal(nodes.signal.textContent, "SIGNAL RECEIVED");
press("r");
assert.equal(nodes.remaining.textContent, 2);
assert.equal(nodes.overlay.hidden, true);
"""
        result = subprocess.run([shutil.which("node"), "-e", driver], cwd=self.ctx.root / "resources" / "game",
                                input=json.dumps(fixture), capture_output=True, text=True, encoding="utf-8",
                                timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Optional Node.js runtime for bundled browser logic")
    def test_browser_engine_agrees_with_python_on_wins_losses_and_hints(self):
        node = shutil.which("node")
        resources = self.ctx.root / "resources" / "game"
        opts = dict(capture_output=True, text=True, encoding="utf-8", timeout=20,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for script in ("engine.js", "view.js"):
            check = subprocess.run([node, "--check", str(resources / script)], **opts)
            self.assertEqual(check.returncode, 0, check.stderr)
        cases = []
        for seed in range(4):
            level = self.run_op("level_generate", seed=seed, width=13, height=11, beacons=seed + 1)["level"]
            data = read_json(level)
            solved = self.run_op("level_check", level=level)["solution"]
            first = solved[0]
            opposite = {"L": "R", "R": "L", "U": "D", "D": "U"}[first]
            for moves in (solved, (first + opposite) * data["budget"], "UDLR" * 7, ""):
                simulation = self.run_op("level_check", level=level, moves=moves)["simulation"]
                cases.append(dict(level=data, moves=moves, expected=simulation, optimum=len(solved)))
        # Only fixed, local engine code executes. All fixture input is JSON via stdin.
        driver = """
const assert = require('node:assert/strict');
const Relay = require('./engine.js');
const cases = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
for (const test of cases) {
  const map = Relay.prepare(test.level);
  let s = Relay.start(map);
  for (const m of test.moves) s = Relay.move(map, s, m);
  assert.deepEqual(Relay.summary(map, s), test.expected);
  s = Relay.start(map);
  for (let steps = 0; steps < test.optimum; steps++) {
    const hint = Relay.hint(map, s);
    assert.equal(hint.distance, test.optimum - steps);
    s = Relay.move(map, s, hint.direction);
  }
  assert.equal(s.state, 'won');
}
"""
        result = subprocess.run([node, "-e", driver], cwd=resources, input=json.dumps(cases), **opts)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
