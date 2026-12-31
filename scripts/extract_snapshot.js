const args = (typeof __CLI__ !== 'undefined' && __CLI__.args) || {};

function finite(value) {
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function plain(value) {
  if (value === null || value === undefined) return null;
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') return value;
  if (Array.isArray(value)) return value.map(plain);
  if (typeof value === 'object') {
    const result = {};
    for (const key of Object.keys(value)) {
      try {
        const child = value[key];
        if (typeof child !== 'function') result[key] = plain(child);
      } catch (error) {
        result[key] = null;
      }
    }
    return result;
  }
  return String(value);
}

function walkFlatPath(path) {
  // Flat EasyEDA paths interleave coordinates and command tokens, e.g.
  // [x0, y0, 'L', x1, y1, 'ARC', angleDeg, ex, ey, ...].  ARC carries an extra
  // sweep-angle number before its endpoint, so filtering all numeric values
  // and pairing them would shift every following x/y pair.  Walk the token
  // stream instead: coordinate pairs are points, ARC contributes its endpoint.
  const points = [];
  const isNumber = value => typeof value === 'number' && Number.isFinite(value);
  let index = 0;
  while (index < path.length) {
    const token = path[index];
    if (isNumber(token) && index + 1 < path.length && isNumber(path[index + 1])) {
      points.push({ x: token, y: path[index + 1] });
      index += 2;
      continue;
    }
    if (typeof token === 'string') {
      const command = token.toUpperCase();
      index += 1;
      if (command === 'ARC' || command === 'CARC') {
        if (isNumber(path[index]) && isNumber(path[index + 1]) && isNumber(path[index + 2])) {
          points.push({ x: path[index + 1], y: path[index + 2] });
          index += 3;
        }
      }
      continue;
    }
    index += 1;
  }
  return points;
}

function getPadRow(pad, parentComponentId) {
  const shape = pad.getState_Pad ? pad.getState_Pad() : null;
  let shapeType = null;
  let width = null;
  let height = null;
  if (Array.isArray(shape)) {
    shapeType = shape[0] || null;
    width = finite(shape[1]);
    height = finite(shape[2]);
  } else if (shape && typeof shape === 'object') {
    shapeType = shape.padType || shape.type || null;
    width = finite(shape.width);
    height = finite(shape.height);
  }
  const padTypeRaw = pad.getState_PadType ? pad.getState_PadType() : null;
  const padType = typeof padTypeRaw === 'number'
    ? ['NORMAL', 'TEST', 'MARK_POINT'][padTypeRaw] || String(padTypeRaw)
    : (padTypeRaw || 'NORMAL');
  let holeType = null;
  let holeWidth = null;
  let holeHeight = null;
  try {
    const hole = pad.getState_Hole ? pad.getState_Hole() : null;
    if (Array.isArray(hole) && hole.length >= 2) {
      holeType = String(hole[0] || '') || null;
      holeWidth = finite(hole[1]);
      holeHeight = hole.length >= 3 ? finite(hole[2]) : holeWidth;
    } else if (hole && typeof hole === 'object') {
      holeType = hole.holeType || hole.type || null;
      holeWidth = finite(hole.width ?? hole.diameter ?? hole.holeDiameter);
      holeHeight = finite(hole.height ?? hole.diameter ?? hole.holeDiameter);
    }
  } catch (error) {
    holeType = null;
    holeWidth = null;
    holeHeight = null;
  }
  // Some EasyEDA builds return one pad dimension in millimetres while the
  // other stays in mil (seen on ELLIPSE pads and on OVAL slot pads, e.g.
  // ['OVAL', 1.2, 70.9] for a 1.2 x 1.8 mm slot pad with a 0.8 x 1.2 mm
  // slot).  A pad that cannot contain its own hole is physically impossible;
  // convert the offending dimension when the resulting aspect ratio is
  // plausible and the annular ring becomes non-negative.
  if (width > 0 && height > 0 && holeWidth > 0) {
    const holeHeightValue = holeHeight && holeHeight > 0 ? holeHeight : holeWidth;
    const ringMil = (w, h) => Math.max(
      Math.min(w - holeWidth, h - holeHeightValue),
      Math.min(w - holeHeightValue, h - holeWidth)
    ) / 2;
    if (ringMil(width, height) < 0) {
      const milPerMm = 1 / 0.0254;
      const plausible = (a, b) => a > 0 && b > 0 && a / b <= 10 && b / a <= 10;
      const candidates = [];
      const scaledWidth = width * milPerMm;
      if (plausible(scaledWidth, height) && ringMil(scaledWidth, height) >= 0) {
        candidates.push({ width: scaledWidth, height, ring: ringMil(scaledWidth, height) });
      }
      const scaledHeight = height * milPerMm;
      if (plausible(scaledHeight, width) && ringMil(width, scaledHeight) >= 0) {
        candidates.push({ width, height: scaledHeight, ring: ringMil(width, scaledHeight) });
      }
      if (candidates.length) {
        candidates.sort((a, b) => a.ring - b.ring);
        width = candidates[0].width;
        height = candidates[0].height;
      }
    }
  }
  return {
    id: String(pad.getState_PrimitiveId()),
    parent_component_id: parentComponentId || null,
    number: pad.getState_PadNumber ? String(pad.getState_PadNumber() || '') : '',
    net: pad.getState_Net ? String(pad.getState_Net() || '') : '',
    layer: finite(pad.getState_Layer ? pad.getState_Layer() : null),
    x: finite(pad.getState_X ? pad.getState_X() : null),
    y: finite(pad.getState_Y ? pad.getState_Y() : null),
    rotation: finite(pad.getState_Rotation ? pad.getState_Rotation() : null),
    shape_type: shapeType,
    width: width,
    height: height,
    pad_type: padType,
    plated: pad.getState_Metallization ? !!pad.getState_Metallization() : false,
    hole_type: holeType,
    hole_diameter: holeWidth,
    hole_height: holeHeight,
    locked: pad.getState_PrimitiveLock ? !!pad.getState_PrimitiveLock() : false
  };
}

function getLayerName(layerId, layers) {
  const layer = layers.find(item => Number(item.id) === Number(layerId));
  return layer ? String(layer.name || '') : '';
}

try {
  await eda.dmt_Project.waitForReady();
} catch (error) {
  // Older builds may not expose waitForReady; the retry loop below still helps.
}
let pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
// Reopening immediately after a save can briefly return an empty project tree
// while the editor is still indexing the copied .eprj3 folder.  Very large
// boards (100 MB+ PC motherboards) can take 30-90 s to index, so wait on a
// wall-clock budget instead of a fixed number of polls.
const pcbWaitDeadline = Date.now() + 120000;
while ((!pcbs || !pcbs.length) && Date.now() < pcbWaitDeadline) {
  await new Promise(resolve => setTimeout(resolve, 500));
  pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
}
if (!pcbs || !pcbs.length) throw new Error('NO_PCB');
const pcbInfo = args.pcbUuid ? pcbs.find(item => item.uuid === args.pcbUuid) : pcbs[0];
if (!pcbInfo) throw new Error('PCB_NOT_FOUND');

const tabId = await eda.dmt_EditorControl.openDocument(pcbInfo.uuid);
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId);
if (!ready) throw new Error('PCB_DOCUMENT_NOT_READY');

const project = await eda.dmt_Project.getCurrentProjectInfo();
const layers = await eda.pcb_Layer.getAllLayers();
let stackup = null;
try {
  stackup = await eda.pcb_Layer.getStackup();
} catch (error) {
  stackup = { error: String(error && error.message || error) };
}

const layerNameMap = {};
for (const layer of layers) layerNameMap[Number(layer.id)] = String(layer.name || '');

const nets = [];
try {
  const netDetails = await eda.pcb_Net.getAllNets();
  for (const item of (netDetails || [])) {
    nets.push({
      name: String(item.net || item.name || ''),
      color: item.color || null,
      length: finite(item.length),
    });
  }
} catch (error) {
  const names = await eda.pcb_Net.getAllNetsName();
  for (const name of (names || [])) nets.push({ name: String(name), color: null, length: null });
}
const netRows = nets.filter(item => item.name);

const components = [];
const componentList = await eda.pcb_PrimitiveComponent.getAll();
for (const component of (componentList || [])) {
  const footprint = component.getState_Footprint ? component.getState_Footprint() : null;
  components.push({
    id: String(component.getState_PrimitiveId()),
    designator: String(component.getState_Designator ? component.getState_Designator() || '' : ''),
    name: String(component.getState_Name ? component.getState_Name() || '' : ''),
    footprint: footprint && typeof footprint === 'object'
      ? String(footprint.name || footprint.title || '')
      : String(footprint || ''),
    layer: finite(component.getState_Layer ? component.getState_Layer() : null),
    x: finite(component.getState_X ? component.getState_X() : null),
    y: finite(component.getState_Y ? component.getState_Y() : null),
    rotation: finite(component.getState_Rotation ? component.getState_Rotation() : null),
    locked: component.getState_PrimitiveLock ? !!component.getState_PrimitiveLock() : false,
  });
}

const pads = [];
const seenPads = {};
for (const pad of (await eda.pcb_PrimitivePad.getAll()) || []) {
  const row = getPadRow(pad, null);
  if (!seenPads[row.id]) {
    seenPads[row.id] = true;
    pads.push(row);
  }
}
for (const component of (componentList || [])) {
  try {
    const pins = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(component.getState_PrimitiveId());
    for (const pin of (pins || [])) {
      const row = getPadRow(pin, String(component.getState_PrimitiveId()));
      if (!seenPads[row.id]) {
        seenPads[row.id] = true;
        pads.push(row);
      }
    }
  } catch (error) {
    // A footprint without queryable pads is not a reason to abort the whole snapshot.
  }
}

const lines = [];
for (const line of (await eda.pcb_PrimitiveLine.getAll()) || []) {
  lines.push({
    id: String(line.getState_PrimitiveId()),
    net: String(line.getState_Net ? line.getState_Net() || '' : ''),
    layer: finite(line.getState_Layer ? line.getState_Layer() : null),
    x1: finite(line.getState_StartX ? line.getState_StartX() : null),
    y1: finite(line.getState_StartY ? line.getState_StartY() : null),
    x2: finite(line.getState_EndX ? line.getState_EndX() : null),
    y2: finite(line.getState_EndY ? line.getState_EndY() : null),
    width: finite(line.getState_LineWidth ? line.getState_LineWidth() : null),
    locked: line.getState_PrimitiveLock ? !!line.getState_PrimitiveLock() : false,
  });
}

const arcs = [];
for (const arc of (await eda.pcb_PrimitiveArc.getAll()) || []) {
  arcs.push({
    id: String(arc.getState_PrimitiveId()),
    net: String(arc.getState_Net ? arc.getState_Net() || '' : ''),
    layer: finite(arc.getState_Layer ? arc.getState_Layer() : null),
    x1: finite(arc.getState_StartX ? arc.getState_StartX() : null),
    y1: finite(arc.getState_StartY ? arc.getState_StartY() : null),
    x2: finite(arc.getState_EndX ? arc.getState_EndX() : null),
    y2: finite(arc.getState_EndY ? arc.getState_EndY() : null),
    angle: finite(arc.getState_ArcAngle ? arc.getState_ArcAngle() : null),
    width: finite(arc.getState_LineWidth ? arc.getState_LineWidth() : null),
    locked: arc.getState_PrimitiveLock ? !!arc.getState_PrimitiveLock() : false,
  });
}

const polylines = [];
for (const polyline of (await eda.pcb_PrimitivePolyline.getAll()) || []) {
  let path = null;
  try {
    const polygon = polyline.getState_Polygon();
    path = polygon && polygon.getSource ? polygon.getSource() : null;
  } catch (error) {
    path = null;
  }
  const layerId = finite(polyline.getState_Layer ? polyline.getState_Layer() : null);
  polylines.push({
    id: String(polyline.getState_PrimitiveId()),
    net: String(polyline.getState_Net ? polyline.getState_Net() || '' : ''),
    layer: layerId,
    layer_name: getLayerName(layerId, layers),
    width: finite(polyline.getState_LineWidth ? polyline.getState_LineWidth() : null),
    path: path,
    locked: polyline.getState_PrimitiveLock ? !!polyline.getState_PrimitiveLock() : false,
  });
}

const pours = [];
for (const pour of (await eda.pcb_PrimitivePour.getAll()) || []) {
  let outline = null;
  try {
    const polygon = pour.getState_ComplexPolygon();
    outline = polygon && polygon.getSource ? polygon.getSource() : null;
  } catch (error) {
    outline = null;
  }
  const fills = [];
  try {
    const poured = await pour.getCopperRegion();
    const pourFills = poured && poured.getState_PourFills ? poured.getState_PourFills() : [];
    for (const fill of (pourFills || [])) {
      let fillPath = null;
      try {
        fillPath = fill.path && fill.path.getSource ? fill.path.getSource() : null;
      } catch (error) {
        fillPath = null;
      }
      fills.push({
        fill: !!fill.fill,
        line_width: finite(fill.lineWidth),
        path: fillPath,
      });
    }
  } catch (error) {
    // A pour that has not been rebuilt yet has no fill; keep its outline.
  }
  const layerId = finite(pour.getState_Layer ? pour.getState_Layer() : null);
  const pourType = pour.getState_PourFillMethod ? pour.getState_PourFillMethod() : null;
  pours.push({
    id: String(pour.getState_PrimitiveId()),
    net: String(pour.getState_Net ? pour.getState_Net() || '' : ''),
    layer: layerId,
    layer_name: getLayerName(layerId, layers),
    name: String(pour.getState_PourName ? pour.getState_PourName() || '' : ''),
    width: finite(pour.getState_LineWidth ? pour.getState_LineWidth() : null),
    priority: finite(pour.getState_PourPriority ? pour.getState_PourPriority() : null),
    fill_method: pourType ? String(pourType) : null,
    keep_island: pour.getState_PreserveSilos ? !!pour.getState_PreserveSilos() : false,
    outline: outline,
    fills: fills,
    locked: pour.getState_PrimitiveLock ? !!pour.getState_PrimitiveLock() : false,
  });
}

const vias = [];
for (const via of (await eda.pcb_PrimitiveVia.getAll()) || []) {
  vias.push({
    id: String(via.getState_PrimitiveId()),
    net: String(via.getState_Net ? via.getState_Net() || '' : ''),
    x: finite(via.getState_X ? via.getState_X() : null),
    y: finite(via.getState_Y ? via.getState_Y() : null),
    hole_diameter: finite(via.getState_HoleDiameter ? via.getState_HoleDiameter() : null),
    diameter: finite(via.getState_Diameter ? via.getState_Diameter() : null),
    locked: via.getState_PrimitiveLock ? !!via.getState_PrimitiveLock() : false,
  });
}

const boardOutline = [];
for (const polyline of polylines) {
  const isOutline = Number(polyline.layer) === 11 || /outline|board/i.test(polyline.layer_name || '');
  if (isOutline && polyline.path) {
    const points = [];
    if (Array.isArray(polyline.path) && typeof polyline.path[0] === 'number') {
      // Numeric-first paths may embed 'L' / 'ARC' command tokens; walk the
      // token stream so ARC's sweep-angle number never shifts the coordinates.
      for (const point of walkFlatPath(polyline.path)) points.push(point);
    } else if (Array.isArray(polyline.path) && polyline.path[0] === 'R') {
      const x = Number(polyline.path[1]);
      const y = Number(polyline.path[2]);
      const width = Number(polyline.path[3]);
      const height = Number(polyline.path[4]);
      // EasyEDA rectangle paths use y as the TOP edge (max-y in document space):
      // the rectangle extends DOWN to y - height.  Verified against DIMENSION
      // records and the official easyeda-viewer renderer (collectPathPts).
      points.push({ x, y }, { x: x + width, y }, { x: x + width, y: y - height }, { x, y: y - height });
    } else if (Array.isArray(polyline.path) && ['L', 'P'].includes(String(polyline.path[0]).toUpperCase())) {
      for (let index = 1; index + 1 < polyline.path.length; index += 2) {
        if (typeof polyline.path[index] === 'number' && typeof polyline.path[index + 1] === 'number') {
          points.push({ x: polyline.path[index], y: polyline.path[index + 1] });
        }
      }
    }
    if (points.length >= 3) boardOutline.push(points);
  }
}

let drc = { state: 'notChecked', totalCount: null, failedItems: null, violations: [] };
if (args.includeDrc !== false) {
  try {
    const result = await eda.pcb_Drc.checkDetailed({ includeGroups: true });
    drc = {
      state: result && result.state,
      totalCount: result && result.totalCount,
      failedItems: result && result.failedItems,
      violations: (result && result.violations ? result.violations.slice(0, 100) : []).map(item => ({
        rule: item.ruleName,
        error_type: item.errorType,
        layers: item.layerIds,
        x: item.position && item.position.x,
        y: item.position && item.position.y,
        explanation: item.explanation,
        primitive_id: item.globalIndex,
      })),
    };
  } catch (error) {
    drc = { state: 'error', error: String(error && error.message || error) };
  }
}

let editorVersion = null;
try {
  editorVersion = await eda.sys_Environment.getEditorCurrentVersion();
} catch (error) {
  editorVersion = null;
}

const snapshotPayload = {
  project: {
    name: project && project.name,
    friendlyName: project && project.friendlyName,
    uuid: project && project.uuid,
  },
  pcb: {
    uuid: pcbInfo.uuid,
    name: pcbInfo.name,
    board: pcbInfo.board || null,
    parent: pcbInfo.parent_uuid || '',
  },
  layers: (layers || []).map(layer => ({
    id: layer.id,
    name: layer.name,
    type: layer.type,
    status: layer.layerStatus ?? null,
  })),
  stackup: plain(stackup),
  components: components,
  pads: pads,
  nets: netRows,
  lines: lines,
  arcs: arcs,
  polylines: polylines,
  pours: pours,
  vias: vias,
  board_outline: boardOutline,
  drc: drc,
  extraction_meta: {
    editor_version: editorVersion,
    opened_pcb_uuid: pcbInfo.uuid,
    tab_id: tabId,
    record_counts: {
      layers: layers.length,
      components: components.length,
      pads: pads.length,
      lines: lines.length,
      arcs: arcs.length,
      polylines: polylines.length,
      pours: pours.length,
      vias: vias.length,
    },
  },
};

// Large boards (100 MB+ PC motherboards) can exceed the CLI's 8 MB invoke
// result ceiling (RESULT_TOO_LARGE).  When the caller passes an absolute UTF-8
// output path, write the snapshot through the editor file API and return only
// a small acknowledgement; older clients without the API fall through to the
// inline return value.
if (args.outputFile && eda.sys_FileSystem && typeof eda.sys_FileSystem.saveFileToFileSystem === 'function') {
  try {
    const blob = new Blob([JSON.stringify(snapshotPayload)], { type: 'application/json' });
    const saved = await eda.sys_FileSystem.saveFileToFileSystem(String(args.outputFile), blob);
    if (saved) {
      return {
        ok: true,
        snapshot_file: String(args.outputFile),
        bytes: blob.size,
        extraction_meta: snapshotPayload.extraction_meta,
      };
    }
  } catch (error) {
    // Fall through to the inline payload so small boards still work on
    // clients where the file API is restricted.
  }
}
return snapshotPayload;
