"""Exercise generated meshes, a hostile GLB fixture, and offline WebGL in real Chrome."""
import copy
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from tests.support import ROOT, Sandbox
from packs import three


_NODE = shutil.which("node")
_BROWSER = next((str(x) for x in (
    Path(os.getenv("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
    Path(os.getenv("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    Path(os.getenv("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
    Path(shutil.which("chromium") or shutil.which("google-chrome") or "."),
) if x.is_file()), None)
_JS = ROOT / "vendor_js" / "node_modules"
_HOLE = [[1, 1], [2, 1], [2, 2], [1, 2]]
_PLATE = {"points": [[0, 0], [0, 3], [3, 3], [3, 0], [0, 0]],
          "holes": [_HOLE], "depth": 0.5, "color": "#e75236"}


def _glb(doc, blob):
    chunk = json.dumps(doc).encode()
    chunk += b" " * (-len(chunk) % 4)
    body = (struct.pack("<I4s", len(chunk), b"JSON") + chunk
            + struct.pack("<I4s", len(blob), b"BIN\0") + blob)
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


def _read_glb(path):
    raw = path.read_bytes()
    n = struct.unpack_from("<I", raw, 12)[0]
    return json.loads(raw[20:20+n]), raw[28+n:]


def _triangle():
    # Deliberate interleaving and parent-child transforms, independent of the exporter.
    blob = struct.pack("<12f", 0, 0, 0, 99, 2, 0, 0, 99, 0, 1, 0, 99)
    return {"asset": {"version": "2.0"}, "scenes": [{"nodes": [0]}], "scene": 0,
            "nodes": [{"translation": [3, 4, 5], "children": [1]}, {"mesh": 0, "scale": [2, 1, 1]}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
            "buffers": [{"byteLength": len(blob)}],
            "bufferViews": [{"buffer": 0, "byteLength": len(blob), "byteStride": 16}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                           "min": [0, 0, 0], "max": [2, 1, 0]}]}, blob


class ThreeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ctx = Sandbox(Path(temp.name), {"node": _NODE, "browser": _BROWSER})

    def call(self, operation, **params):
        key = "three." + operation
        out = three.run(key, params, self.ctx)
        json.dumps(out, allow_nan=False)
        self.assertFalse(set(three.SPECS[key]["outputs"]) - out.keys())
        return out

    def model(self, *parts):
        if not _NODE or not (_JS / "earcut").is_dir():
            self.skipTest("Requires bundled earcut and Node.js")
        result = self.call("extrude", parts=list(parts or (_PLATE,)))
        return Path(result["model"]), result

    def fixture(self, doc, blob):
        path = self.ctx.workspace / "模型.glb"
        path.write_bytes(_glb(doc, blob))
        return path.name

    def test_interleaved_positions_and_world_bounds(self):
        src = self.fixture(*_triangle())
        info = self.call("inspect", src=src)
        self.assertEqual(info["bounds"], {"min": [3, 4, 5], "max": [7, 5, 5]})
        self.assertEqual((info["vertices"], info["triangles"]), (3, 1))
        self.assertEqual(json.loads(Path(info["report"]).read_text("utf8"))["triangles"], 1)

    def test_concave_ring_hole_and_bevel(self):
        src, result = self.model(_PLATE, {
            "points": [[0, 0], [3, 0], [3, 2], [1, 2], [1, 3], [0, 3]],
            "depth": .4, "bevel": .06, "position": [0, 0, .5], "rotation": [0, 0, 90]})
        info = self.call("inspect", src=str(src))
        self.assertEqual(info["meshes"], 2)
        self.assertEqual(info["triangles"], result["triangles"])
        self.assertAlmostEqual(info["bounds"]["min"][0], -3.0)
        self.assertAlmostEqual(info["bounds"]["max"][2], .9)
        self.assertAlmostEqual(info["bounds"]["max"][0], 3.0)

    def test_aligned_holes_have_conforming_caps(self):
        holes = [_HOLE, [[3, 1], [4, 1], [4, 2], [3, 2]]]
        _, result = self.model({"points": [[0, 0], [6, 0], [6, 4], [0, 4]], "holes": holes})
        # n + 2h - 2 triangles per cap, plus two faces per boundary edge.
        self.assertEqual(result["triangles"], 2*(12+4-2)+24)

    def test_indexed_normals_volume_and_watertight_edges(self):
        src, result = self.model()
        doc, blob = _read_glb(src)
        prim = doc["meshes"][0]["primitives"][0]

        def data(index, fmt):
            a = doc["accessors"][index]
            v = doc["bufferViews"][a["bufferView"]]
            start = v.get("byteOffset", 0) + a.get("byteOffset", 0)
            return [struct.unpack_from("<" + fmt, blob, start + i*struct.calcsize("<"+fmt))
                    for i in range(a["count"])]

        pos = data(prim["attributes"]["POSITION"], "3f")
        normals = data(prim["attributes"]["NORMAL"], "3f")
        uv = data(prim["attributes"]["TEXCOORD_0"], "2f")
        self.assertTrue(all(0 <= c <= 1 for coords in uv for c in coords))
        idx = [x[0] for x in data(prim["indices"], "H")]
        self.assertLess(len(pos), len(idx))
        self.assertEqual(len(idx), 3 * result["triangles"])
        edges = {}
        volume = 0
        for i in range(0, len(idx), 3):
            a, b, c = [pos[j] for j in idx[i:i+3]]
            u, v = [tuple(x-y for x, y in zip(q, a)) for q in (b, c)]
            cross = (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
            self.assertGreater(sum(x*y for x, y in zip(cross, normals[idx[i]])), 0)
            volume += sum(x*y for x, y in zip(a, cross)) / 6
            for start, end in ((a, b), (b, c), (c, a)):
                edges[(start, end)] = edges.get((start, end), 0) + 1
        self.assertAlmostEqual(volume, 4.0)
        for (a, b), count in edges.items():
            self.assertEqual(count, 1)
            self.assertEqual(edges.get((b, a)), 1)

    def test_reject_invalid_profiles(self):
        for bad in (
            {"points": [[0, 0], [1, 1], [0, 1], [1, 0]]},
            {"points": [[0, 0], [1, 1], [2, 2]]},
            {"points": [[0, 0], [0, 0], [0, 1]]},
            {"holes": [[[0, 0], [1, 1], [1, 2]]]},
            {"holes": [[[4, 4], [5, 5], [4, 5]]]},
            {"holes": [_HOLE, [[1.1, 1.1], [1.3, 1.1], [1.3, 1.3]]]},
            {"bevel": .25}, {"depth": math.inf}, {"depth": True},
            {"color": "url(file:///local)"}, {"script": "alert(1)"},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.call("extrude", parts=[{**_PLATE, **bad}])

    def test_reject_glb_external_resources_cycles_and_bad_buffers(self):
        doc, blob = _triangle()
        for edit in (
            lambda d: d["buffers"][0].update(uri="file:///secrets"),
            lambda d: d.update(images=[{"uri": "https://example.invalid/"}]),
            lambda d: d.update(extensionsUsed=["KHR_draco_mesh_compression"]),
            lambda d: d["nodes"][1].update(children=[0]),
            lambda d: d["nodes"][0].update(children=[1, 1]),
            lambda d: d["nodes"][0].update(scale=[1, 0, 1]),
            lambda d: d["nodes"][0].update(rotation=[1, 2, 3, 4]),
            lambda d: d["nodes"][1].update(mesh=-1),
            lambda d: d["accessors"][0].update(count=2147483647),
            lambda d: d["accessors"][0].update(byteOffset=-4),
            lambda d: d["accessors"][0].update(max=[3, 1, 0]),
            lambda d: d["bufferViews"][0].update(byteStride=5),
            lambda d: d["bufferViews"][0].update(byteLength=4096),
            lambda d: d["meshes"][0]["primitives"][0].update(mode=5),
            lambda d: d["meshes"][0]["primitives"][0].update(indices=0),
        ):
            current = copy.deepcopy(doc)
            edit(current)
            with self.subTest(doc=current), self.assertRaises(ValueError):
                self.call("inspect", src=self.fixture(current, blob))
        with self.assertRaises(ValueError):
            self.call("inspect", src=self.fixture(doc, struct.pack("<f", math.nan) + blob[4:]))
        for data in (b"glTF", _glb(doc, blob)[:-1], _glb(doc, blob)+b"trailing"):
            (self.ctx.workspace / "bad.glb").write_bytes(data)
            with self.assertRaises(ValueError):
                self.call("inspect", src="bad.glb")

    def test_reject_indices_out_of_range(self):
        src, _ = self.model()
        doc, blob = _read_glb(src)
        index = doc["meshes"][0]["primitives"][0]["indices"]
        view = doc["bufferViews"][doc["accessors"][index]["bufferView"]]
        start = view.get("byteOffset", 0)
        broken = blob[:start] + b"\xfe\xff" + blob[start+2:]
        with self.assertRaises(ValueError):
            self.call("inspect", src=self.fixture(doc, broken))

    def test_no_raw_markup_or_unused_metadata_in_viewer(self):
        doc, blob = _triangle()
        doc["nodes"][0]["name"] = "</script><img src=x onerror=alert(17)>"
        doc["extras"] = {"notes": "do-not-copy-this"}
        page = self.call("viewer", src=self.fixture(doc, blob), title="</script><script>alert(18)</script>")
        html = Path(page["html"]).read_text("utf8")
        self.assertIn("Content-Security-Policy", html)
        self.assertIn("connect-src 'none'", html)
        self.assertNotIn("alert(", html)
        self.assertNotIn("do-not-copy-this", html)
        self.assertIn("three.js authors", html.lower())
        self.assertIn("tween.js authors", html.lower())
        self.assertLess(len(html), 1_000_000)

    @unittest.skipUnless(_BROWSER and _NODE and (_JS / "playwright-core").is_dir(), "Chrome and Playwright required")
    def test_real_browser_offline_interaction(self):
        src, _ = self.model()
        result = self.call("viewer", src=str(src), title="方环", autoplay=False)
        runner = self.ctx.workspace / "probe.cjs"
        runner.write_text(_PROBE, "utf8")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("NODE_")}
        process = subprocess.run([_NODE, str(runner), str(_JS), _BROWSER, result["html"]],
                                 capture_output=True, timeout=70, env=env,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(process.returncode, 0, process.stderr.decode("utf8", "replace"))
        self.assertEqual(json.loads(process.stdout), {"network": 0, "mobile": True, "motion": True})

    @unittest.skipUnless(_BROWSER and _NODE and (_JS / "playwright-core").is_dir(), "Chrome and Playwright required")
    def test_real_browser_sprites(self):
        from PIL import Image
        src, _ = self.model()
        result = self.call("sprites", src=str(src), size=144, frames=5, columns=3, fps=10)
        self.assertEqual(len(result["frames"]), 5)
        with Image.open(result["sheet"]) as sheet:
            self.assertEqual(sheet.size, (432, 288))
            self.assertEqual(sheet.mode, "RGBA")
            self.assertEqual(sheet.getpixel((0, 0))[3], 0)
            self.assertIsNotNone(sheet.crop((0, 0, 144, 144)).getbbox())
            self.assertIsNone(sheet.crop((288, 144, 432, 288)).getbbox())
        with Image.open(result["animation"]) as animation:
            self.assertEqual(animation.n_frames, 5)
        self.assertEqual(len(json.loads(Path(result["manifest"]).read_text("utf8"))["frames"]), 5)


_PROBE = r"""
const {chromium} = require(require('node:path').join(process.argv[2], 'playwright-core'));
const {pathToFileURL} = require('node:url');
const assert = require('node:assert/strict');
(async () => {
  const browser = await chromium.launch({executablePath: process.argv[3], headless: true,
    chromiumSandbox:true, args:['--use-angle=swiftshader']});
  try {
    const context = await browser.newContext({offline:true, viewport:{width:1160,height:740}});
    const page = await context.newPage();
    const errors = []; let network = 0;
    page.on('request', r=>{if (/^https?:/.test(r.url())) network++});
    page.on('pageerror', e=>errors.push(String(e)));
    page.on('console', m=>{if (m.type()==='error') errors.push(m.text())});
    page.setDefaultTimeout(18000);
    await page.goto(pathToFileURL(process.argv[4]).href);
    await page.waitForSelector('body[data-status="ready"]');
    assert.equal(await page.locator('h1').innerText(), '方环');
    const first = await page.screenshot({type:'png'});
    await page.click('#front');
    await page.waitForFunction(()=>document.body.dataset.pose==='front');
    const second = await page.screenshot({type:'png'});
    assert.ok(!first.equals(second));
    const download=page.waitForEvent('download');
    await page.click('#save');
    assert.equal((await download).suggestedFilename(), 'studio.png');
    await page.click('#play');
    assert.equal(await page.getAttribute('#play','aria-pressed'),'true');
    await page.mouse.move(550,330); await page.mouse.down();
    await page.mouse.move(650,345,{steps:3}); await page.mouse.up();
    assert.equal(await page.getAttribute('#play','aria-pressed'),'false');
    await page.click('#wire');
    assert.equal(await page.getAttribute('#wire','aria-pressed'),'true');
    await page.setViewportSize({width:360,height:720});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await page.emulateMedia({reducedMotion:'reduce'});
    await page.click('#home');
    await page.waitForFunction(()=>document.body.dataset.pose==='home');
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({network,mobile:true,motion:true}));
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
"""
