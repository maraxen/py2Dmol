"""Camera view API (getView/setView/onViewChange), iframe postMessage relay, Python set_view, and bundle checks."""
import json
import math
import os
import re
import shutil
import subprocess
import sys
import types
import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import IPython.display  # noqa: F401
except ImportError:
    _disp = types.ModuleType("IPython.display")
    for _fn in ("display", "HTML", "Javascript", "update_display"):
        setattr(_disp, _fn, lambda *a, **k: None)
    _ip = types.ModuleType("IPython")
    _ip.display = _disp
    sys.modules["IPython"] = _ip
    sys.modules["IPython.display"] = _disp

import py2Dmol  # noqa: E402


def _find_node():
    found = shutil.which("node")
    if found:
        return found
    nvm_dir = os.path.join(os.path.expanduser("~"), ".nvm", "versions", "node")
    if os.path.isdir(nvm_dir):
        versions = sorted(os.listdir(nvm_dir))
        for ver in reversed(versions):
            cand = os.path.join(nvm_dir, ver, "bin", "node")
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return cand
    return None


def _run_node(script: str):
    node = _find_node()
    if not node:
        pytest.skip("node binary not available in environment")
    proc = subprocess.run(
        [node, "-e", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"node failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    return proc.stdout.strip()


# ---------------------------------------------------------------------------
# Python set_view(...) validation, serialization, and live command transport
# ---------------------------------------------------------------------------


def test_python_set_view_accepts_dict_and_kwargs():
    v = py2Dmol.view(id="view_test_1")
    rot = [[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]
    ret = v.set_view(
        {
            "rotation": rot,
            "zoom": 1.75,
            "ortho": 0.25,
            "focalLength": 180.0,
            "center": {"x": 1.5, "y": -2.0, "z": 3.25},
            "extent": 22.5,
            "extentAspect": {"x": 1.0, "y": 0.8},
        }
    )
    assert ret is v
    assert v._view_request == {
        "rotation": rot,
        "zoom": 1.75,
        "ortho": 0.25,
        "focalLength": 180.0,
        "center": {"x": 1.5, "y": -2.0, "z": 3.25},
        "extent": 22.5,
        "extentAspect": {"x": 1.0, "y": 0.8},
    }

    # Keyword-only + list/alias inputs + kwargs override
    v.set_view(
        {"zoom": 1.0, "ortho": 1.0},
        zoom=2,
        center=[4, 5, 6],
        extent_aspect=[0.9, 1.0],
        focal_length=250,
    )
    assert v._view_request == {
        "zoom": 2.0,
        "ortho": 1.0,
        "center": {"x": 4.0, "y": 5.0, "z": 6.0},
        "extentAspect": {"x": 0.9, "y": 1.0},
        "focalLength": 250.0,
    }

    # perspective boolean helper
    v.set_view(perspective=True, center=None, extent=None, extentAspect=None)
    assert v._view_request == {
        "ortho": 0.5,
        "center": None,
        "extent": None,
        "extentAspect": None,
    }
    v.set_view(perspective=False)
    assert v._view_request == {"ortho": 1.0}


@pytest.mark.parametrize(
    "args,kwargs,exc",
    [
        (([],), {}, TypeError),
        (("not-a-dict",), {}, TypeError),
        (({},), {}, ValueError),
        ((None,), {}, ValueError),
        (({"unknown": 1},), {}, ValueError),
        (({"rotation": [[1, 0, 0]], "zoom": 1},), {}, ValueError),
        (({"rotation": [[1, 0, 0], [0, 1, 0], [0, 0, "bad"]]},), {}, ValueError),
        (({"rotation": [[1, 0, 0], [0, 1, 0], [0, 0, True]]},), {}, ValueError),
        (({"rotation": [[1, 0, 0], [0, 1, 0], [0, 0, float("nan")]]},), {}, ValueError),
        (({"zoom": 0},), {}, ValueError),
        (({"zoom": -1.5},), {}, ValueError),
        (({"zoom": True},), {}, ValueError),
        (({"zoom": float("inf")},), {}, ValueError),
        (({"ortho": -0.1},), {}, ValueError),
        (({"ortho": 1.1},), {}, ValueError),
        (({"ortho": False},), {}, ValueError),
        (({"perspective": "yes"},), {}, TypeError),
        (({"ortho": 0.5, "perspective": True},), {}, ValueError),
        (({"focalLength": 0},), {}, ValueError),
        (({"focalLength": 100, "focal_length": 200},), {}, ValueError),
        (({"center": [1, 2]},), {}, ValueError),
        (({"center": {"x": 1, "y": 2}},), {}, ValueError),
        (({"center": {"x": 1, "y": 2, "z": 3, "w": 4}},), {}, ValueError),
        (({"center": [1, 2, float("nan")]},), {}, ValueError),
        (({"center": "origin"},), {}, TypeError),
        (({"extent": -3},), {}, ValueError),
        (({"extent": False},), {}, ValueError),
        (({"extentAspect": [1, 0]},), {}, ValueError),
        (({"extentAspect": {"x": 1}},), {}, ValueError),
        (({"rotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "rotation_matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]},), {}, ValueError),
        (({"extentAspect": [1, 1], "extent_aspect": [1, 1]},), {}, ValueError),
    ],
)
def test_python_set_view_rejects_invalid_inputs_atomically(args, kwargs, exc):
    v = py2Dmol.view(id="view_invalid")
    v.set_view(zoom=1.25)
    prior = dict(v._view_request)
    with pytest.raises(exc):
        v.set_view(*args, **kwargs)
    assert v._view_request == prior


def test_python_set_view_static_config_and_clear():
    v = py2Dmol.view(id="view_static")
    v.add(np.array([[0.0, 0.0, 0.0], [3.8, 0.0, 0.0], [7.6, 1.0, 0.0]]))
    v.set_view(zoom=1.5, ortho=0.2, center=[1.0, 2.0, 3.0])
    html = v.to_html(bundle="bundle.js")
    m = re.search(r"window\.py2dmol_configs\['view_static'\] = (\{.*?\});", html, re.S)
    assert m, "config script missing from to_html()"
    cfg = json.loads(m.group(1))
    assert cfg["view"] == {
        "zoom": 1.5,
        "ortho": 0.2,
        "center": {"x": 1.0, "y": 2.0, "z": 3.0},
    }
    assert v._view_request is None

    # Viewer without set_view must not invent a 'view' key
    plain = py2Dmol.view(id="view_plain")
    plain.add(np.array([[0.0, 0.0, 0.0], [3.8, 0.0, 0.0], [7.6, 1.0, 0.0]]))
    plain_html = plain.to_html(bundle="bundle.js")
    m2 = re.search(r"window\.py2dmol_configs\['view_plain'\] = (\{.*?\});", plain_html, re.S)
    assert "view" not in json.loads(m2.group(1))

    # clear() resets queued _view_request
    v.set_view(zoom=2.0)
    assert v._view_request is not None
    v.clear()
    assert v._view_request is None


def test_python_set_view_live_transport():
    v = py2Dmol.view(id="view_live")
    v.add(np.array([[0.0, 0.0, 0.0], [3.8, 0.0, 0.0], [7.6, 1.0, 0.0]]))
    v.to_html(bundle="bundle.js")

    emitted = []

    def capture(html_content, payload_json=None, update_last_add=False):
        emitted.append({"html": html_content, "payload_json": payload_json})

    v._emit_to_output = capture
    v._is_live = True

    view_payload = {
        "rotation": [[0.0, 0.0, 1.0], [0.0, 1.0, 0.0], [-1.0, 0.0, 0.0]],
        "zoom": 1.8,
        "ortho": 0.4,
        "center": [0.0, 1.0, 2.0],
        "extent": 18.0,
    }
    v.set_view(view_payload)
    assert len(emitted) == 1
    msg = json.loads(emitted[0]["payload_json"])
    assert msg["viewer"]["view"] == {
        "rotation": [[0.0, 0.0, 1.0], [0.0, 1.0, 0.0], [-1.0, 0.0, 0.0]],
        "zoom": 1.8,
        "ortho": 0.4,
        "center": {"x": 0.0, "y": 1.0, "z": 2.0},
        "extent": 18.0,
    }
    assert "BroadcastChannel" in emitted[0]["html"]
    assert "handleIncrementalStateUpdate" in emitted[0]["html"]
    assert v._view_request is None

    # Sending the exact same view a second time still emits (action semantics)
    v.set_view(view_payload)
    assert len(emitted) == 2


# ---------------------------------------------------------------------------
# Bundle freshness and API inclusion checks
# ---------------------------------------------------------------------------


def test_bundles_include_view_api_and_manifest_checks():
    check = subprocess.run(
        [sys.executable, os.path.join(ROOT, "tools", "bundle.py"), "check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert check.returncode == 0, check.stdout + check.stderr

    required_tokens = (
        "getView",
        "setView",
        "onViewChange",
        "py2dmol:viewChange",
        "py2dmol:setView",
    )
    bundle_dir = os.path.join(ROOT, "py2Dmol", "resources", "bundles")
    for target in ("notebook", "embed", "embed.cpu", "web", "full"):
        path = os.path.join(bundle_dir, f"py2Dmol.{target}.min.js")
        assert os.path.isfile(path), f"missing bundle: {path}"
        text = open(path, encoding="utf-8").read()
        for tok in required_tokens:
            assert tok in text, f"{path} missing {tok!r}"

    # Verify notebook bundle inlined into to_html() carries the API
    v = py2Dmol.view(id="view_bundle_inline")
    v.add(np.array([[0.0, 0.0, 0.0], [3.8, 0.0, 0.0], [7.6, 1.0, 0.0]]))
    html = v.to_html(bundle="inline")
    for tok in required_tokens:
        assert tok in html, f"inlined notebook HTML missing {tok!r}"


# ---------------------------------------------------------------------------
# JS behavior checks via Node (source + built bundle)
# ---------------------------------------------------------------------------


def test_js_view_api_and_postmessage_relay():
    script = r"""
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const norm = (x) => JSON.parse(JSON.stringify(x));

function makeEnv(options = {}) {
    const winListeners = {};
    const parentPosts = [];
    let rafId = 0;
    const rafQueue = [];

    const parentWin = options.parentWin || {
        postMessage(msg, targetOrigin) {
            parentPosts.push({ msg, targetOrigin });
        }
    };

    const windowObj = {
        parent: parentWin,
        py2dmol_configs: {},
        py2dmol_viewers: {},
        py2dmolMolParts: [],
        py2dmol_customColors: {},
        addEventListener(type, fn) {
            (winListeners[type] = winListeners[type] || []).push(fn);
        },
        removeEventListener(type, fn) {
            if (!winListeners[type]) return;
            winListeners[type] = winListeners[type].filter(f => f !== fn);
        },
        dispatchEvent(ev) {
            const list = winListeners[ev.type] || [];
            for (const fn of [...list]) fn(ev);
        }
    };
    if (options.selfParent) windowObj.parent = windowObj;
    windowObj.window = windowObj;

    const canvasListeners = {};
    const ctx = {
        canvas: null,
        clearRect() {},
        fillRect() {},
        beginPath() {},
        closePath() {},
        moveTo() {},
        lineTo() {},
        arc() {},
        stroke() {},
        fill() {},
        save() {},
        restore() {},
        scale() {},
        translate() {},
        rotate() {},
        setTransform() {},
        drawImage() {},
        fillText() {},
        strokeText() {},
        measureText: () => ({ width: 10 }),
        createLinearGradient: () => ({ addColorStop() {} }),
        createRadialGradient: () => ({ addColorStop() {} }),
        getImageData: () => ({ data: new Uint8ClampedArray(4) }),
    };
    const canvas = {
        width: 400,
        height: 400,
        style: { width: '400px', height: '400px' },
        isConnected: true,
        getClientRects: () => [{ width: 400, height: 400 }],
        getContext: () => ctx,
        addEventListener(type, fn) {
            (canvasListeners[type] = canvasListeners[type] || []).push(fn);
        },
        removeEventListener(type, fn) {
            if (!canvasListeners[type]) return;
            canvasListeners[type] = canvasListeners[type].filter(f => f !== fn);
        },
        dispatchCanvas(type, ev) {
            const list = canvasListeners[type] || [];
            for (const fn of [...list]) fn(ev);
        }
    };
    ctx.canvas = canvas;

    const docListeners = {};
    const makeEl = (tag) => ({
        tagName: String(tag || 'DIV').toUpperCase(),
        style: {},
        children: [],
        value: '',
        options: [],
        classList: { toggle() {}, add() {}, remove() {} },
        setAttribute() {},
        getAttribute() { return null; },
        appendChild(ch) { this.children.push(ch); return ch; },
        querySelector() { return null; },
        querySelectorAll() { return []; },
        addEventListener() {},
        removeEventListener() {},
        dispatchEvent() {},
        getContext: () => ctx,
    });

    const documentObj = {
        head: makeEl('head'),
        body: makeEl('body'),
        createElement: (t) => makeEl(t),
        createDocumentFragment: () => makeEl('fragment'),
        getElementById: () => null,
        querySelector: () => null,
        querySelectorAll: () => [],
        addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); },
        removeEventListener() {},
        dispatchEvent() {},
    };

    const sb = {
        window: windowObj,
        self: windowObj,
        document: documentObj,
        console,
        performance: { now: () => 0 },
        navigator: {},
        Event: function (type) { this.type = type; },
        CustomEvent: function (type, init) { this.type = type; this.detail = init && init.detail; },
        requestAnimationFrame(cb) { rafQueue.push(cb); return ++rafId; },
        cancelAnimationFrame() {},
        setTimeout: () => 1,
        clearTimeout() {},
    };
    sb.globalThis = sb;
    vm.createContext(sb);
    return { sb, windowObj, parentWin, parentPosts, canvas, winListeners, rafQueue };
}

// 1. Test against source files (all embed.cpu modules in manifest load order)
{
    const env = makeEnv();
    const { sb, windowObj, parentWin, parentPosts, canvas, rafQueue } = env;
    for (const rel of [
        'src/io/math.js',
        'src/io/sidechains.js',
        'src/io/bonds.js',
        'src/io/parse.js',
        'src/core/objstate.js',
        'src/parts/viewport.js',
        'src/parts/shadow.js',
        'src/parts/clip.js',
        'src/parts/focus.js',
        'src/parts/sidechains.js',
        'src/parts/multi.js',
        'src/parts/orient.js',
        'src/parts/slots.js',
        'src/parts/embed.js',
        'src/parts/plugins.js',
        'src/core/mol.js',
    ]) {
        vm.runInContext(fs.readFileSync(rel, 'utf8'), sb, { filename: rel });
    }
    sb.wireEmbedUI = windowObj.wireEmbedUI;

    const container = {
        id: 'v_src',
        clientWidth: 320,
        clientHeight: 320,
        innerHTML: '',
        children: [],
        appendChild(el) { this.children.push(el); },
        querySelector(sel) { return sel === '#canvas' ? canvas : null; },
        querySelectorAll() { return []; },
    };
    windowObj.py2dmol_configs['v_src'] = { embed: true, viewer_id: 'v_src', display: { size: [320, 320] } };
    sb.initializePy2DmolViewer(container, 'v_src');
    const r = windowObj.py2dmol_viewers['v_src'].renderer;
    assert(r, 'renderer initialized');

    // getView returns clean snapshot without aliasing viewerState
    const snap0 = r.getView();
    assert.deepStrictEqual(norm(snap0.rotation), [[1, 0, 0], [0, 1, 0], [0, 0, 1]]);
    assert.strictEqual(snap0.zoom, 1.0);
    snap0.rotation[0][0] = 999;
    assert.strictEqual(r.getView().rotation[0][0], 1);

    // Register onViewChange + verify unsubscribe
    const events = [];
    const unsub = r.onViewChange((view, info) => events.push({ view, info }));
    assert.strictEqual(typeof unsub, 'function');

    // Valid setView (non-silent) updates state, triggers render, notifies listener & posts to parent
    let renderCalls = 0;
    const origRender = r.render.bind(r);
    r.render = (reason) => { renderCalls++; return origRender(reason); };

    const targetView = {
        rotation: [[0, -1, 0], [1, 0, 0], [0, 0, 1]],
        zoom: 2.25,
        ortho: 0.3,
        focalLength: 140,
        center: { x: 1, y: 2, z: 3 },
        extent: 15,
        extentAspect: { x: 0.8, y: 1.0 },
    };
    assert.strictEqual(r.setView(targetView), true);
    assert.strictEqual(renderCalls, 1);
    assert.deepStrictEqual(norm(r.getView()), targetView);
    assert.strictEqual(events.length, 1);
    assert.deepStrictEqual(norm(events[0].view), targetView);
    assert.strictEqual(parentPosts.length, 1);
    assert.strictEqual(parentPosts[0].msg.type, 'py2dmol:viewChange');
    assert.strictEqual(parentPosts[0].msg.viewerId, 'v_src');
    assert.deepStrictEqual(norm(parentPosts[0].msg.view), targetView);
    assert.strictEqual(parentPosts[0].targetOrigin, '*');

    // Silent setView updates camera & renders, but suppresses onViewChange and postMessage (anti-echo)
    const silentView = { zoom: 1.4, ortho: 0.9, center: [4, 5, 6] };
    assert.strictEqual(r.setView(silentView, { silent: true }), true);
    assert.strictEqual(renderCalls, 2);
    assert.strictEqual(r.getView().zoom, 1.4);
    assert.strictEqual(r.getView().ortho, 0.9);
    assert.deepStrictEqual(norm(r.getView().center), { x: 4, y: 5, z: 6 });
    assert.strictEqual(events.length, 1, 'silent setView must not emit onViewChange');
    assert.strictEqual(parentPosts.length, 1, 'silent setView must not emit postMessage');

    // Invalid inputs rejected safely without mutating state or rendering
    const beforeBad = norm(r.getView());
    for (const bad of [
        null, undefined, 'bad', 42, [], {}, { unknown: 1 },
        { rotation: [[1, 0, 0]] },
        { rotation: [[1, 0, 0], [0, 1, 0], [0, 0, NaN]] },
        { zoom: 0 }, { zoom: -2 }, { zoom: Infinity }, { zoom: '2' },
        { ortho: -0.1 }, { ortho: 1.2 }, { ortho: NaN },
        { perspective: 'true' },
        { focalLength: -10 },
        { center: [1, 2] }, { center: { x: 1, y: NaN, z: 3 } },
        { extent: 0 }, { extent: -1 },
        { extentAspect: { x: 0, y: 1 } },
    ]) {
        assert.strictEqual(r.setView(bad), false, 'expected rejection for ' + JSON.stringify(bad));
    }
    assert.deepStrictEqual(norm(r.getView()), beforeBad);
    assert.strictEqual(renderCalls, 2);
    assert.strictEqual(events.length, 1);

    // Interactive mouse drag rotation + pan + wheel zoom emit viewChange
    canvas.dispatchCanvas('mousedown', { target: canvas, button: 0, clientX: 100, clientY: 100, preventDefault() {} });
    windowObj.dispatchEvent({ type: 'mousemove', target: canvas, clientX: 112, clientY: 105 });
    assert.strictEqual(events.length, 2);
    assert.strictEqual(events[1].info.source, 'rotate');
    windowObj.dispatchEvent({ type: 'mouseup', target: canvas, clientX: 112, clientY: 105 });

    // Pan (ctrl + drag)
    r._viewScale = 10;
    r._viewCenter = { x: 0, y: 0, z: 0 };
    canvas.dispatchCanvas('mousedown', { target: canvas, button: 0, ctrlKey: true, clientX: 100, clientY: 100, preventDefault() {} });
    windowObj.dispatchEvent({ type: 'mousemove', target: canvas, clientX: 110, clientY: 100 });
    assert.strictEqual(events.length, 3);
    assert.strictEqual(events[2].info.source, 'pan');
    windowObj.dispatchEvent({ type: 'mouseup', target: canvas, clientX: 110, clientY: 100 });

    // Wheel zoom (coalesced in rAF)
    canvas.dispatchCanvas('wheel', { deltaY: -100, preventDefault() {} });
    for (const cb of rafQueue.splice(0)) cb();
    assert.strictEqual(events.length, 4);
    assert.strictEqual(events[3].info.source, 'zoom');

    // Incoming postMessage py2dmol:setView applies silently and rejects malformed payloads
    const countBeforeMsg = events.length;
    const postsBeforeMsg = parentPosts.length;
    // Opaque "null" sandboxed iframe origin from legitimate window.parent works
    windowObj.dispatchEvent({
        type: 'message',
        origin: 'null',
        source: parentWin,
        data: { type: 'py2dmol:setView', viewerId: 'v_src', view: { zoom: 3.1, ortho: 0.7 } },
    });
    assert.strictEqual(r.getView().zoom, 3.1);
    assert.strictEqual(r.getView().ortho, 0.7);
    assert.strictEqual(events.length, countBeforeMsg, 'incoming setView must not re-emit onViewChange');
    assert.strictEqual(parentPosts.length, postsBeforeMsg, 'incoming setView must not echo postMessage');

    // Default iframe mode rejects third-party sources (event.source !== window.parent)
    for (const badSource of [null, undefined, { thirdParty: true }, windowObj]) {
        windowObj.dispatchEvent({
            type: 'message',
            origin: 'https://host.example',
            source: badSource,
            data: { type: 'py2dmol:setView', viewerId: 'v_src', view: { zoom: 4.5 } },
        });
    }
    assert.strictEqual(r.getView().zoom, 3.1, 'third-party event.source !== window.parent must be rejected');

    // Extreme zoom values clamp safely to viewer bounds [0.1, 5]
    assert.strictEqual(r.setView({ zoom: 100 }, { silent: true }), true);
    assert.strictEqual(r.getView().zoom, 5);
    assert.strictEqual(r.setView({ zoom: 0.001 }, { silent: true }), true);
    assert.strictEqual(r.getView().zoom, 0.1);
    assert.strictEqual(r.setView({ zoom: 3.1 }, { silent: true }), true);

    // Malformed / wrong-viewerId postMessages are ignored safely
    for (const msg of [
        null, 'str', [], {}, { type: 'other', view: { zoom: 2 } },
        { type: 'py2dmol:setView', view: null },
        { type: 'py2dmol:setView', view: 'bad' },
        { type: 'py2dmol:setView', view: [] },
        { type: 'py2dmol:setView', view: { zoom: -1 } },
        { type: 'py2dmol:setView', viewerId: 'wrong_id', view: { zoom: 1.1 } },
    ]) {
        windowObj.dispatchEvent({ type: 'message', source: parentWin, data: msg });
    }
    assert.strictEqual(r.getView().zoom, 3.1);

    // Unsubscribe stops listener notifications
    unsub();
    r.setView({ zoom: 1.5 });
    assert.strictEqual(events.length, countBeforeMsg, 'unsubscribed listener must not be called');
    // Parent still receives outgoing postMessage on non-silent setView
    assert.strictEqual(parentPosts.length, postsBeforeMsg + 1);
}

// 2. Origin/source validation when configured + two-iframe anti-echo sync test
{
    const postsA = [];
    const postsB = [];
    const parentA = { postMessage(msg, targetOrigin) { postsA.push({ msg, targetOrigin }); } };
    const parentB = { postMessage(msg, targetOrigin) { postsB.push({ msg, targetOrigin }); } };
    const envA = makeEnv({ parentWin: parentA });
    const envB = makeEnv({ parentWin: parentB });

    for (const env of [envA, envB]) {
        for (const rel of [
            'src/core/objstate.js',
            'src/parts/shadow.js',
            'src/parts/clip.js',
            'src/parts/multi.js',
            'src/core/mol.js',
        ]) {
            vm.runInContext(fs.readFileSync(rel, 'utf8'), env.sb, { filename: rel });
        }
    }

    const setupOne = (env, id, cfg) => {
        const container = {
            id, clientWidth: 200, clientHeight: 200,
            querySelector: (sel) => sel === '#canvas' ? env.canvas : null,
            querySelectorAll: () => [],
        };
        env.windowObj.py2dmol_configs[id] = Object.assign({
            viewer_id: id,
            display: { size: [200, 200] },
        }, cfg);
        // Stub wireViewerUI minimally to construct renderer
        env.sb.wireViewerUI = (el, vid, Cls) => {
            const r = new Cls(env.canvas, env.windowObj.py2dmol_configs[vid]);
            r.viewerId = vid;
            env.windowObj.py2dmol_viewers[vid] = { renderer: r };
        };
        env.sb.initializePy2DmolViewer(container, id);
        return env.windowObj.py2dmol_viewers[id].renderer;
    };

    const rA = setupOne(envA, 'A', { viewSync: { origin: 'https://trusted.app', requireParent: true } });
    const rB = setupOne(envB, 'B', { viewSync: { origin: 'https://trusted.app', requireParent: true } });

    // Rejects untrusted origin or wrong source
    envB.windowObj.dispatchEvent({
        type: 'message',
        origin: 'https://evil.example',
        source: parentB,
        data: { type: 'py2dmol:setView', view: { zoom: 4.0 } },
    });
    assert.strictEqual(rB.getView().zoom, 1.0);

    envB.windowObj.dispatchEvent({
        type: 'message',
        origin: 'https://trusted.app',
        source: { other: true },
        data: { type: 'py2dmol:setView', view: { zoom: 4.0 } },
    });
    assert.strictEqual(rB.getView().zoom, 1.0);

    // User rotates A -> A posts py2dmol:viewChange to parentA -> parent forwards py2dmol:setView to B -> B updates with ZERO echo
    envA.canvas.dispatchCanvas('mousedown', { target: envA.canvas, button: 0, clientX: 50, clientY: 50, preventDefault() {} });
    envA.windowObj.dispatchEvent({ type: 'mousemove', target: envA.canvas, clientX: 70, clientY: 60 });
    assert.strictEqual(postsA.length, 1);
    assert.strictEqual(postsA[0].targetOrigin, 'https://trusted.app');

    envB.windowObj.dispatchEvent({
        type: 'message',
        origin: 'https://trusted.app',
        source: parentB,
        data: { type: 'py2dmol:setView', view: postsA[0].msg.view },
    });
    assert.deepStrictEqual(norm(rB.getView()), norm(rA.getView()));
    assert.strictEqual(postsB.length, 0, 'synced viewer B must never echo back to parent');
}

// 2b. Top-level (window.parent === window) fails closed against cross-origin popups/frames
{
    const envTop = makeEnv({ selfParent: true });
    envTop.windowObj.location = { origin: 'https://app.example' };
    for (const rel of [
        'src/core/objstate.js',
        'src/parts/shadow.js',
        'src/parts/clip.js',
        'src/parts/multi.js',
        'src/core/mol.js',
    ]) {
        vm.runInContext(fs.readFileSync(rel, 'utf8'), envTop.sb, { filename: rel });
    }
    envTop.windowObj.py2dmol_configs['top'] = { viewer_id: 'top', display: { size: [200, 200] } };
    envTop.sb.wireViewerUI = (el, vid, Cls) => {
        const r = new Cls(envTop.canvas, envTop.windowObj.py2dmol_configs[vid]);
        r.viewerId = vid;
        envTop.windowObj.py2dmol_viewers[vid] = { renderer: r };
    };
    envTop.sb.initializePy2DmolViewer({ id: 'top', querySelector: () => envTop.canvas, querySelectorAll: () => [] }, 'top');
    const rTop = envTop.windowObj.py2dmol_viewers['top'].renderer;

    // Cross-origin popup / foreign source rejected
    envTop.windowObj.dispatchEvent({
        type: 'message',
        origin: 'https://evil.example',
        source: { popup: true },
        data: { type: 'py2dmol:setView', view: { zoom: 4.2 } },
    });
    assert.strictEqual(rTop.getView().zoom, 1.0);

    // Opaque null origin from foreign source rejected
    envTop.windowObj.dispatchEvent({
        type: 'message',
        origin: 'null',
        source: { sandbox: true },
        data: { type: 'py2dmol:setView', view: { zoom: 4.2 } },
    });
    assert.strictEqual(rTop.getView().zoom, 1.0);

    // Same-origin accepted
    envTop.windowObj.dispatchEvent({
        type: 'message',
        origin: 'https://app.example',
        source: { sameOriginFrame: true },
        data: { type: 'py2dmol:setView', view: { zoom: 2.2 } },
    });
    assert.strictEqual(rTop.getView().zoom, 2.2);

    // Self-source accepted
    envTop.windowObj.dispatchEvent({
        type: 'message',
        origin: 'null',
        source: envTop.windowObj,
        data: { type: 'py2dmol:setView', view: { zoom: 2.7 } },
    });
    assert.strictEqual(rTop.getView().zoom, 2.7);
}

// 3. Built embed bundle smoke check for getView/setView/onViewChange
{
    const env = makeEnv();
    const { sb, windowObj, parentPosts, canvas } = env;
    vm.runInContext(fs.readFileSync('py2Dmol/resources/bundles/py2Dmol.embed.min.js', 'utf8'), sb, { filename: 'embed.min.js' });
    sb.wireEmbedUI = windowObj.wireEmbedUI;
    const el = {
        id: 'embed_built',
        clientWidth: 240,
        clientHeight: 240,
        innerHTML: '',
        children: [],
        appendChild(ch) { this.children.push(ch); },
        querySelector(sel) { return sel === '#canvas' ? canvas : null; },
        querySelectorAll() { return []; },
    };
    const pdb = [
        'ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 50.00           C',
        'ATOM      2  CA  ALA A   2       3.800   0.000   0.000  1.00 50.00           C',
        'ATOM      3  CA  ALA A   3       7.600   1.000   0.000  1.00 50.00           C',
        'END',
    ].join('\n');
    const v = windowObj.py2Dmol.show(el, pdb, { width: 240, height: 240 });
    assert.strictEqual(typeof v.getView, 'function');
    assert.strictEqual(typeof v.setView, 'function');
    assert.strictEqual(typeof v.onViewChange, 'function');
    // Initial show() orient must not emit spurious postMessage
    assert.strictEqual(parentPosts.length, 0);
    const seen = [];
    v.onViewChange((snap) => seen.push(snap));
    assert.strictEqual(v.setView({ zoom: 2.0 }), true);
    assert.strictEqual(v.getView().zoom, 2.0);
    assert.strictEqual(seen.length, 1);
    assert.strictEqual(parentPosts.length, 1);
    assert.strictEqual(parentPosts[0].msg.type, 'py2dmol:viewChange');
}

console.log('JS_VIEW_API_OK');
"""
    out = _run_node(script)
    assert out == "JS_VIEW_API_OK"
