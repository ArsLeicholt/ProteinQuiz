// ProteinQuiz <-> Mol* bridge. The app passes structure TEXT (never a URL), so the viewer needs
// no network; the web view additionally blocks every http(s) request.
//
// window.ProteinQuiz.show(opts) opts = {
//   text, format: 'mmcif' | 'sdf',
//   style: 'cartoon' | 'ball-and-stick' | 'surface',
//   color: 'secondary-structure' | 'rainbow' | 'chain' | 'element',
//   background: 'light' | 'dark', orientationSeed: integer | null (null = file orientation),
//   contextText: optional mmCIF of the surrounding residues, drawn muted behind the structure
// }
// Every structure gets the same treatment: one colour scheme, one camera framing rule.
(function () {
  "use strict";
  const SS_COLORS = {            // helix purple, strand yellow, everything else neutral grey
    alphaHelix: 0x8E44AD, threeTenHelix: 0x8E44AD, piHelix: 0x8E44AD,
    betaStrand: 0xF2C230, betaTurn: 0x9A9A9A, coil: 0x9A9A9A, bend: 0x9A9A9A, turn: 0x9A9A9A,
    dna: 0x9A9A9A, rna: 0x9A9A9A, carbohydrate: 0x9A9A9A,
  };
  let viewer = null;
  let ready = null;
  let last = null;

  function post(msg) {
    try { window.webkit.messageHandlers.proteinquiz.postMessage(msg); } catch (e) { /* browser test */ }
    window.__proteinquizLast = msg;
  }

  function mulberry32(a) {   // small seeded PRNG: the same seed gives the same view
    return function () {
      a |= 0; a = a + 0x6D2B79F5 | 0;
      let t = Math.imul(a ^ a >>> 15, 1 | a);
      t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
      return ((t ^ t >>> 14) >>> 0) / 4294967296;
    };
  }

  function colorProps(color) {
    switch (color) {
      case "rainbow": return { color: "sequence-id" };
      case "chain": return { color: "chain-id" };
      case "element": return { color: "element-symbol" };
      default: return { color: "secondary-structure", colorParams: { colors: { name: "custom", params: SS_COLORS } } };
    }
  }

  async function init() {
    viewer = await molstar.Viewer.create("app", {
      layoutIsExpanded: false, layoutShowControls: false, layoutShowRemoteState: false,
      layoutShowSequence: false, layoutShowLog: false, layoutShowLeftPanel: false,
      collapseLeftPanel: true, viewportShowExpand: false, viewportShowSelectionMode: false,
      viewportShowAnimation: false, viewportShowControls: false, viewportShowSettings: false,
      viewportShowTrajectoryControls: false, pdbProvider: "rcsb", emdbProvider: "rcsb",
    });
    document.getElementById("msg").textContent = "";
    post({ event: "ready" });
  }

  async function show(opts) {
    await ready;
    last = opts;
    const plugin = viewer.plugin;
    await plugin.clear();
    const dark = opts.background === "dark";
    plugin.canvas3d?.setProps({ renderer: { backgroundColor: dark ? 0x1E1E1E : 0xFFFFFF },
                                transparentBackground: false,
                                camera: { helper: { axes: { name: "off", params: {} } } } });
    if (opts.contextText) {   // surrounding residues of the parent protein: muted, transparent
      const cdata = await plugin.builders.data.rawData({ data: opts.contextText, label: "context" });
      const ctraj = await plugin.builders.structure.parseTrajectory(cdata, "mmcif");
      const cmodel = await plugin.builders.structure.createModel(ctraj);
      const cstruct = await plugin.builders.structure.createStructure(cmodel);
      const cpoly = await plugin.builders.structure.tryCreateComponentStatic(cstruct, "polymer");
      if (cpoly) await plugin.builders.structure.representation.addRepresentation(cpoly, {
        type: "cartoon", color: "uniform", colorParams: { value: 0xB8B8B8 }, typeParams: { alpha: 0.35 } });
    }
    const data = await plugin.builders.data.rawData({ data: opts.text, label: "structure" });
    const traj = await plugin.builders.structure.parseTrajectory(data, opts.format === "sdf" ? "sdf" : "mmcif");
    const model = await plugin.builders.structure.createModel(traj);
    const structure = await plugin.builders.structure.createStructure(model);
    const R = plugin.builders.structure.representation;
    if (opts.format === "sdf") {
      const all = await plugin.builders.structure.tryCreateComponentStatic(structure, "all");
      if (all) await R.addRepresentation(all, { type: "ball-and-stick", color: "element-symbol" });
    } else {
      const poly = await plugin.builders.structure.tryCreateComponentStatic(structure, "polymer");
      const style = opts.style || "cartoon";
      if (poly) {
        const type = style === "surface" ? "molecular-surface" : style;
        await R.addRepresentation(poly, { type, ...colorProps(opts.color || "secondary-structure") });
      }
      const ions = await plugin.builders.structure.tryCreateComponentStatic(structure, "ion");
      if (ions) await R.addRepresentation(ions, { type: "ball-and-stick", color: "element-symbol",
                                                   typeParams: { sizeFactor: 0.6 } });
    }
    const pts = coordinates(opts.contextText || opts.text, opts.format === "sdf" ? "sdf" : "mmcif");
    framing = pts.length >= 3 ? principalAxes(pts) : null;
    plugin.managers.camera.reset(undefined, 0);   // no animation, sets target and distance
    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
    orient(opts.orientationSeed);
    post({ event: "loaded" });
  }

  // Standard framing, computed here (synchronously) from the coordinates in the text:
  // principal axes of the C-alpha atoms (all atoms for small molecules); the longest axis is
  // horizontal, the shortest points at the viewer. A seeded spin about the horizontal axis
  // (0-360 deg) and a tilt about the vertical axis (at most +-25 deg) vary the view; long
  // structures are therefore never seen end-on. No Mol* camera animation is involved.
  function axisRotate(v, k, a) {           // Rodrigues rotation of v about unit axis k by a
    const c = Math.cos(a), s = Math.sin(a), d = k[0] * v[0] + k[1] * v[1] + k[2] * v[2];
    const x = [k[1] * v[2] - k[2] * v[1], k[2] * v[0] - k[0] * v[2], k[0] * v[1] - k[1] * v[0]];
    return [0, 1, 2].map(i => v[i] * c + x[i] * s + k[i] * d * (1 - c));
  }

  function coordinates(text, format) {
    const pts = [];
    const lines = text.split(/\r?\n/);
    if (format === "sdf") {
      const n = parseInt(lines[3].slice(0, 3), 10);
      for (let i = 4; i < 4 + n; i++) {
        pts.push([parseFloat(lines[i].slice(0, 10)), parseFloat(lines[i].slice(10, 20)), parseFloat(lines[i].slice(20, 30))]);
      }
      return pts;
    }
    const cols = [];
    let inLoop = false;
    for (const line of lines) {
      if (line.startsWith("_atom_site.")) { cols.push(line.trim().slice(11)); inLoop = true; continue; }
      if (inLoop && (line.startsWith("ATOM") || line.startsWith("HETATM"))) {
        const f = line.trim().split(/\s+/);
        if (f[cols.indexOf("label_atom_id")] !== "CA" || f[cols.indexOf("type_symbol")] !== "C") continue;
        pts.push([+f[cols.indexOf("Cartn_x")], +f[cols.indexOf("Cartn_y")], +f[cols.indexOf("Cartn_z")]]);
      } else if (inLoop && cols.length && !line.startsWith("_atom_site.") && line.startsWith("#")) {
        break;
      }
    }
    return pts;
  }

  function principalAxes(pts) {             // Jacobi eigen-decomposition of the 3x3 covariance
    const c = [0, 1, 2].map(i => pts.reduce((s, p) => s + p[i], 0) / pts.length);
    const A = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
    for (const p of pts) for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) A[i][j] += (p[i] - c[i]) * (p[j] - c[j]);
    const V = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
    for (let sweep = 0; sweep < 50; sweep++) {
      let [p, q] = [0, 1];
      for (const [i, j] of [[0, 1], [0, 2], [1, 2]]) if (Math.abs(A[i][j]) > Math.abs(A[p][q])) [p, q] = [i, j];
      if (Math.abs(A[p][q]) < 1e-9) break;
      const th = 0.5 * Math.atan2(2 * A[p][q], A[q][q] - A[p][p]), cs = Math.cos(th), sn = Math.sin(th);
      for (let k = 0; k < 3; k++) {
        const akp = A[k][p], akq = A[k][q];
        A[k][p] = cs * akp - sn * akq; A[k][q] = sn * akp + cs * akq;
      }
      for (let k = 0; k < 3; k++) {
        const apk = A[p][k], aqk = A[q][k];
        A[p][k] = cs * apk - sn * aqk; A[q][k] = sn * apk + cs * aqk;
      }
      for (let k = 0; k < 3; k++) {
        const vkp = V[k][p], vkq = V[k][q];
        V[k][p] = cs * vkp - sn * vkq; V[k][q] = sn * vkp + cs * vkq;
      }
    }
    const order = [0, 1, 2].sort((i, j) => A[j][j] - A[i][i]);      // largest variance first
    return { center: c, axes: order.map(i => [V[0][i], V[1][i], V[2][i]]) };
  }

  let framing = null;
  function orient(seed) {
    if (!framing) return;
    const cam = viewer.plugin.canvas3d.camera;
    const s = cam.getSnapshot();
    const dist = Math.hypot(s.position[0] - s.target[0], s.position[1] - s.target[1], s.position[2] - s.target[2]);
    const [long, mid, short] = framing.axes;
    let view = short.slice(), up = mid.slice();
    if (seed !== null && seed !== undefined) {
      const rnd = mulberry32(seed);
      const spin = rnd() * 2 * Math.PI, tilt = (rnd() - 0.5) * (50 * Math.PI / 180);
      view = axisRotate(view, long, spin); up = axisRotate(up, long, spin);
      view = axisRotate(view, up, tilt);
    }
    const t = framing.center;
    cam.setState({ ...s, target: t, up, position: [t[0] + view[0] * dist, t[1] + view[1] * dist, t[2] + view[2] * dist] }, 0);
    viewer.plugin.canvas3d.requestDraw();
  }

  function resetView() { orient(last ? last.orientationSeed : null); }

  function setSpin(on) {
    viewer.plugin.canvas3d?.setProps({ trackball: { animate: on ? { name: "spin", params: { speed: 0.3 } }
                                                                 : { name: "off", params: {} } } });
  }

  window.ProteinQuiz = {
    show: o => show(o).catch(e => post({ event: "error", message: String(e && e.message || e) })),
    resetView, setSpin,
    camera: () => viewer.plugin.canvas3d.camera.getSnapshot(),   // read-only, for diagnostics
  };
  ready = init().catch(e => { document.getElementById("msg").textContent = "Viewer failed: " + e; post({ event: "error", message: String(e) }); });
})();
