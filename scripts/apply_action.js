const args = (typeof __CLI__ !== 'undefined' && __CLI__.args) || {};
const actions = Array.isArray(args.actions) ? args.actions : [];
if (!actions.length) throw new Error('EMPTY_ACTION_LIST');

// The CLI command may open a brand-new session for every action.  In that
// case no PCB document is active yet and primitive-create calls return null.
// Open the PCB explicitly and wait until the editor document is ready.
try {
  await eda.dmt_Project.waitForReady();
} catch (error) {
  // Older builds may not expose waitForReady.
}
let pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
for (let attempt = 0; (!pcbs || !pcbs.length) && attempt < 60; attempt += 1) {
  await new Promise(resolve => setTimeout(resolve, 500));
  pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
}
if (!pcbs || !pcbs.length) throw new Error('NO_PCB');
const pcbTabId = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
const pcbReady = await eda.dmt_EditorControl.waitForDocumentReady(pcbTabId);
if (!pcbReady) throw new Error('PCB_DOCUMENT_NOT_READY');

const results = [];

function num(value, field) {
  const number = Number(value);
  if (!Number.isFinite(number)) throw new Error('INVALID_NUMBER:' + field);
  return number;
}

async function verifyPad(id, expected, fallback) {
  const all = await eda.pcb_PrimitivePad.getAll();
  const pad = (all || []).find(item => String(item.getState_PrimitiveId()) === String(id)) || fallback;
  if (!pad) throw new Error('PAD_READBACK_MISSING:' + id);
  const state = {
    id: String(pad.getState_PrimitiveId()),
    layer: Number(pad.getState_Layer()),
    number: String(pad.getState_PadNumber()),
    net: String(pad.getState_Net()),
    x: Number(pad.getState_X()),
    y: Number(pad.getState_Y()),
    rotation: Number(pad.getState_Rotation()),
    padType: Number(pad.getState_PadType())
  };
  for (const key of Object.keys(expected)) {
    if (typeof expected[key] === 'number') {
      // The editor snaps geometry to the active design grid (0.5 mil in the
      // generated fixture); allow one grid step in readback comparisons.
      if (Math.abs(Number(state[key]) - Number(expected[key])) > 0.51) {
        throw new Error('PAD_READBACK_MISMATCH:' + key + ':' + state[key] + '!=' + expected[key]);
      }
    } else if (String(state[key]) !== String(expected[key])) {
      throw new Error('PAD_READBACK_MISMATCH:' + key + ':' + state[key] + '!=' + expected[key]);
    }
  }
  return state;
}

async function verifyLine(id, fallback) {
  const all = await eda.pcb_PrimitiveLine.getAll();
  const line = (all || []).find(item => String(item.getState_PrimitiveId()) === String(id)) || fallback;
  if (!line) throw new Error('LINE_READBACK_MISSING:' + id);
  return {
    id: String(line.getState_PrimitiveId()),
    net: String(line.getState_Net()),
    layer: Number(line.getState_Layer()),
    x1: Number(line.getState_StartX()),
    y1: Number(line.getState_StartY()),
    x2: Number(line.getState_EndX()),
    y2: Number(line.getState_EndY()),
    width: Number(line.getState_LineWidth())
  };
}

try {
  for (const action of actions) {
    const op = String(action.op || '');
    const p = action.params || {};
    if (op === 'add_test_point') {
      const pad = await eda.pcb_PrimitivePad.create(
        num(p.layer, 'layer'),
        String(p.pad_number || 'TP'),
        num(p.x, 'x'),
        num(p.y, 'y'),
        0,
        ['ELLIPSE', num(p.diameter, 'diameter'), num(p.diameter, 'diameter')],
        String(p.net),
        null,
        0,
        0,
        0,
        false,
        num(p.pad_type === undefined ? 1 : p.pad_type, 'pad_type')
      );
      const padId = String(pad.getState_PrimitiveId());
      const padState = await verifyPad(padId, {
        net: String(p.net),
        layer: num(p.layer, 'layer'),
        x: num(p.x, 'x'),
        y: num(p.y, 'y'),
        padType: 1
      }, pad);
      let lineState = null;
      if (p.connect) {
        const line = await eda.pcb_PrimitiveLine.create(
          String(p.net),
          num(p.layer, 'layer'),
          num(p.connect.x1, 'connect.x1'),
          num(p.connect.y1, 'connect.y1'),
          num(p.connect.x2, 'connect.x2'),
          num(p.connect.y2, 'connect.y2'),
          num(p.connect.width, 'connect.width'),
          false
        );
        lineState = await verifyLine(String(line.getState_PrimitiveId()));
      }
      results.push({ op, pad: padState, connect_line: lineState });
    } else if (op === 'change_trace_width') {
      const targetWidth = num(p.target_width, 'target_width');
      const layer = num(p.layer, 'layer');
      const net = String(p.net);
      const oldWidths = [];
      for (const item of (p.primitives || [])) {
        const value = Number(item.before_width);
        if (Number.isFinite(value) && !oldWidths.some(width => Math.abs(width - value) <= 0.5)) {
          oldWidths.push(value);
        }
      }
      if (!oldWidths.length) throw new Error('LINE_WIDTH_READBACK_MISSING:before_width');

      const isOldWidth = width => oldWidths.some(value => Math.abs(width - value) <= 0.5);
      const isTargetWidth = width => Math.abs(width - targetWidth) <= 0.5;
      const collectNetLines = async () => {
        const all = (await eda.pcb_PrimitiveLine.getAll()) || [];
        return all.filter(
          item =>
            String(item.getState_Net()) === net &&
            Number(item.getState_Layer()) === layer
        );
      };

      // The 4.1.128 editor splits a track at pad boundaries when its width is
      // modified and may also renumber the neighbouring primitive.  Primitive
      // IDs therefore become stale mid-operation.  Converge by re-querying
      // the real net/layer/width state after every edit instead of trusting
      // the IDs captured in the pre-change snapshot.
      let lastTargetCount = (await collectNetLines()).filter(
        item => isTargetWidth(Number(item.getState_LineWidth()))
      ).length;
      const maxRounds = Math.max(32, (p.primitives || []).length * 12);
      for (let round = 0; round < maxRounds; round += 1) {
        const candidates = (await collectNetLines()).filter(item => {
          const width = Number(item.getState_LineWidth());
          return isOldWidth(width) && !isTargetWidth(width);
        });
        if (!candidates.length) break;
        const candidateId = String(candidates[0].getState_PrimitiveId());
        await eda.pcb_PrimitiveLine.modify(candidateId, { lineWidth: targetWidth });
        const afterRound = await collectNetLines();
        const targetCount = afterRound.filter(
          item => isTargetWidth(Number(item.getState_LineWidth()))
        ).length;
        if (targetCount <= lastTargetCount) {
          throw new Error(
            'LINE_WIDTH_READBACK_MISMATCH:no_progress:' +
              candidateId +
              ':targets=' +
              targetCount
          );
        }
        lastTargetCount = targetCount;
      }

      const finalNetLines = await collectNetLines();
      const remainingOld = finalNetLines.filter(item => {
        const width = Number(item.getState_LineWidth());
        return isOldWidth(width) && !isTargetWidth(width);
      });
      const targetLines = finalNetLines.filter(
        item => isTargetWidth(Number(item.getState_LineWidth()))
      );
      if (remainingOld.length) {
        throw new Error('LINE_WIDTH_READBACK_MISMATCH:old_width_remains:' + remainingOld.length);
      }
      if (!targetLines.length) throw new Error('LINE_WIDTH_READBACK_MISMATCH:target_not_found');
      results.push({
        op,
        net,
        layer,
        target_width: targetWidth,
        primitives: targetLines.map(item => ({
          id: String(item.getState_PrimitiveId()),
          net: String(item.getState_Net()),
          layer: Number(item.getState_Layer()),
          width: Number(item.getState_LineWidth())
        }))
      });
    } else if (op === 'add_isolation_copper') {
      const polygon = eda.pcb_MathPolygon.createPolygon([
        'R',
        num(p.x, 'x'),
        num(p.y, 'y'),
        num(p.width, 'width'),
        num(p.height, 'height'),
        0,
        0
      ]);
      const pour = await eda.pcb_PrimitivePour.create(
        String(p.net),
        num(p.layer, 'layer'),
        polygon,
        'solid',
        false,
        String(p.name || 'ISO_POUR'),
        num(p.priority === undefined ? 5 : p.priority, 'priority'),
        8,
        false
      );
      const pourId = String(pour.getState_PrimitiveId());
      const vias = [];
      for (const via of (p.vias || [])) {
        const created = await eda.pcb_PrimitiveVia.create(
          String(p.net),
          num(via.x, 'via.x'),
          num(via.y, 'via.y'),
          20,
          40,
          2,
          null,
          null,
          false
        );
        vias.push(String(created.getState_PrimitiveId()));
      }
      const rebuilt = await eda.pcb_PrimitivePour.rebuildCopperRegionsByLayer(num(p.layer, 'layer'));
      results.push({
        op,
        pour: {
          id: pourId,
          net: String(pour.getState_Net()),
          layer: Number(pour.getState_Layer()),
          priority: Number(pour.getState_PourPriority()),
          name: String(pour.getState_PourName())
        },
        vias,
        rebuilt_count: Array.isArray(rebuilt) ? rebuilt.length : null
      });
    } else if (op === 'adjust_port_layout') {
      let target = null;
      // Update connected line endpoints before moving the pad/component.  If
      // the pad is moved first, the editor may split the attached line and the
      // original primitive id can disappear before the endpoint update.
      const lineUpdates = [];
      for (const update of (p.line_updates || [])) {
        const property = {};
        if (update.endpoint === 'start') {
          property.startX = num(update.x, 'line.startX');
          property.startY = num(update.y, 'line.startY');
        } else {
          property.endX = num(update.x, 'line.endX');
          property.endY = num(update.y, 'line.endY');
        }
        // A previous width change may split/renumber the connected track.
        // Resolve the real primitive again by net, layer and the old pad/pin
        // endpoint, then apply the endpoint update.
        const allLines = (await eda.pcb_PrimitiveLine.getAll()) || [];
        let targetLine = allLines.find(
          item => String(item.getState_PrimitiveId()) === String(update.id)
        );
        if (!targetLine) {
          const net = String(update.net || '');
          const layer = Number(update.layer);
          const oldX = Number(update.old_x);
          const oldY = Number(update.old_y);
          if (net && Number.isFinite(layer) && Number.isFinite(oldX) && Number.isFinite(oldY)) {
            targetLine = allLines.find(item => {
              if (String(item.getState_Net()) !== net) return false;
              if (Number(item.getState_Layer()) !== layer) return false;
              const sx = Number(item.getState_StartX());
              const sy = Number(item.getState_StartY());
              const ex = Number(item.getState_EndX());
              const ey = Number(item.getState_EndY());
              return (
                Math.hypot(sx - oldX, sy - oldY) <= 1.0 ||
                Math.hypot(ex - oldX, ey - oldY) <= 1.0
              );
            });
          }
        }
        if (!targetLine) throw new Error('LINE_READBACK_MISSING:' + update.id);
        const modifiedLine = await eda.pcb_PrimitiveLine.modify(
          String(targetLine.getState_PrimitiveId()),
          property
        );
        if (!modifiedLine) throw new Error('LINE_READBACK_MISSING:' + update.id);
        lineUpdates.push({
          id: String(modifiedLine.getState_PrimitiveId()),
          x1: Number(modifiedLine.getState_StartX()),
          y1: Number(modifiedLine.getState_StartY()),
          x2: Number(modifiedLine.getState_EndX()),
          y2: Number(modifiedLine.getState_EndY()),
          width: Number(modifiedLine.getState_LineWidth())
        });
      }
      if (String(p.target_type) === 'COMPONENT') {
        const component = await eda.pcb_PrimitiveComponent.modify(String(p.target_id), {
          x: num(p.x, 'x'),
          y: num(p.y, 'y'),
          rotation: num(p.rotation, 'rotation')
        });
        if (!component) throw new Error('COMPONENT_READBACK_MISSING:' + p.target_id);
        target = {
          type: 'COMPONENT',
          id: String(component.getState_PrimitiveId()),
          x: Number(component.getState_X()),
          y: Number(component.getState_Y()),
          rotation: Number(component.getState_Rotation())
        };
      } else {
        const pad = await eda.pcb_PrimitivePad.modify(String(p.target_id), {
          x: num(p.x, 'x'),
          y: num(p.y, 'y'),
          rotation: num(p.rotation, 'rotation')
        });
        if (!pad) throw new Error('PAD_READBACK_MISSING:' + p.target_id);
        target = {
          type: 'PAD',
          id: String(pad.getState_PrimitiveId()),
          number: String(pad.getState_PadNumber()),
          net: String(pad.getState_Net()),
          x: Number(pad.getState_X()),
          y: Number(pad.getState_Y()),
          rotation: Number(pad.getState_Rotation())
        };
      }
      results.push({ op, target, line_updates: lineUpdates });
    } else {
      throw new Error('UNSUPPORTED_ACTION:' + op);
    }
  }

  // Note: the lceda-pro 4.1.128 beta command-group API accepts line-width
  // modifications but does not persist them on commit+save in every build.
  // The external safety model is therefore "save only after every action
  // succeeded": a failure leaves the on-disk project untouched because
  // pcb_Document.save() has not been called.
  const saved = await eda.pcb_Document.save();
  return { ok: true, saved: !!saved, results };
} catch (error) {
  const message = String(error && error.message || error);
  const stack = error && error.stack ? String(error.stack).split('\n').slice(0, 4).join(' | ') : '';
  throw new Error('ACTION_FAILED:' + message + ';STACK=' + stack + ';NOT_SAVED=true');
}
