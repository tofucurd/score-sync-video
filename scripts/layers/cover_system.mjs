// Serialized into the isolated cover page. Keep both functions self-contained.
export function coverRules(strokes, layout, words) {
  // A native gap is meaningful. Only join touching runs within one column
  // and weight. Repeat bars can have several different strokes.
  const runs = [];
  for (const p of [...strokes].sort((u,v) => u.t - v.t)) {
    const prev = runs.at(-1);
    if (prev && p.t <= prev.b + 1) prev.b = Math.max(prev.b,p.b);
    else runs.push({...p});
  }
  const rules = [];
  for (const {x,w,t,b} of runs) {
    let group = [];
    function flush() {
      if (!group.length) return;
      let y = group[0].top;
      const end = group.at(-1).bottom;
      for (const box of words.filter(v => x >= v.l && x <= v.r).sort((u,v) => u.t-v.t)) {
        // An expression in the gap can interrupt a bridge, never a staff.
        if (box.b <= y || box.t >= end ||
            group.some(r => box.t < r.bottom && box.b > r.top)) continue;
        if (box.t > y) rules.push({x, w, top:y, bottom:box.t});
        y = box.b;
      }
      if (y < end) rules.push({x, w, top:y, bottom:end});
      group = [];
    }
    // A caller may choose a different staff order for the excerpt.
    for (const row of layout) {
      if (row.st.y >= t && row.st.y <= b) group.push(row);
      else flush();
    }
    flush();
  }
  return rules;
}

export function placeCoverSystem({root, native, defs, el, ink, rows, rowGroups,
                                 staffs, phrase, nodes, nativeId, controls}, projectRules) {
  // Keep the native system attached until all geometry has been measured.
  const system = native.querySelector('g.system');
  if (!system || !rows.length) { defs.append(native); return; }
  const matrix = e => e?.transform.baseVal.consolidate()?.matrix ?? new DOMMatrix();
  const offset = matrix(system.closest('g.page-margin'));
  const layout = rows.map(({st}, i) => {
    const m = matrix(rowGroups[i].querySelector('use'));
    return {st, m, top: m.f + m.d * (st.y - st.height / 2),
                   bottom: m.f + m.d * (st.y + st.height / 2)};
  });
  const a = layout[0], z = layout.at(-1);
  const scale = a.m.a;
  const X = x => a.m.e + scale * (offset.e + x);
  const left = phrase[0].x - 900, right = phrase.at(-1).x + phrase.at(-1).width;
  const layer = el('g', {class:'cover-system', color:ink, fill:ink}, root);
  rowGroups[0].before(layer);
  const rule = (x, top, bottom, width, kind) =>
    el('path', {class:kind, d:'M'+x+' '+top+'V'+bottom,
        stroke:ink, 'stroke-width':width*scale, 'stroke-linecap':'butt'}, layer);

  // The system start may be absent or outside a mid-score excerpt.
  for (const side of system.querySelectorAll(':scope > path')) {
    const b = side.getBBox(), w = +side.getAttribute('stroke-width');
    if (b.width || !b.height || !w) continue;
    if (layout.length > 1 && offset.e + b.x >= left && offset.e + b.x <= right)
      rule(X(b.x), a.top, z.bottom, w, 'system-start');
    side.remove();
  }
  for (const group of system.querySelectorAll(':scope > g.grpSym')) {
    const stem = group.querySelector('rect');
    const hooks = [...group.querySelectorAll('use')];
    const box = (stem || group).getBBox();
    const members = staffs.filter(s => s.y >= offset.f + box.y && s.y <= offset.f + box.y + box.height);
    const visible = layout.filter(r => members.includes(r.st));
    group.remove();
    if (visible.length < 2 || offset.e + box.x < left || offset.e + box.x > right ||
        layout.indexOf(visible.at(-1)) - layout.indexOf(visible[0]) + 1 !== visible.length) continue;
    const start = members[0].y - members[0].height/2 - offset.f;
    const end = members.at(-1).y + members.at(-1).height/2 - offset.f;
    const top = visible[0].top, bottom = visible.at(-1).bottom;
    if (end <= start) continue;
    let sy = scale;
    if (stem && hooks.length === 2) {
      // Preserve both terminal glyphs exactly and resize only the stem.
      const extra = (bottom-top)/scale - (end-start);
      const lower = hooks.sort((l,r) => matrix(l).f - matrix(r).f)[1];
      lower.setAttribute('transform', 'translate(0 '+extra+') '+(lower.getAttribute('transform') || ''));
      stem.setAttribute('height', box.height+extra);
    } else {
      // A brace engraved as a single outline has no separate hooks.
      sy = (bottom-top)/(end-start);
    }
    group.setAttribute('transform', 'translate('+X(0)+' '+(top-start*sy)+') scale('+scale+' '+sy+')');
    layer.append(group);
  }

  const words = [];
  const measures = new Set(phrase.map(m => nativeId(m.svg_id)));
  for (const c of controls) {
    const e = nodes.get(nativeId(c.svg_id));
    const row = layout.find(r => c.staves.includes(r.st.id));
    if (!row || !e || !measures.has(e.closest('g.measure')?.id) || !e.querySelector('text')) continue;
    const b = e.getBBox();
    const t = row.m.f + scale*(offset.f+b.y);
    words.push({l:X(b.x)-3,r:X(b.x+b.width)+3,t:t-4,b:t+b.height*scale+4});
  }
  const columns = new Map();
  for (const id of measures) {
    for (const p of nodes.get(id)?.querySelectorAll('g.barLine > path') ?? []) {
      const b = p.getBBox(), w = +p.getAttribute('stroke-width');
      if (b.width || !b.height || !w || p.closest('g.staff') || p.hasAttribute('stroke-dasharray')) continue;
      const key = b.x+'-'+w;
      if (!columns.has(key)) columns.set(key, []);
      columns.get(key).push({x:X(b.x), w, t:b.y+offset.f, b:b.y+b.height+offset.f});
      p.remove();
    }
  }
  for (const strokes of columns.values()) {
    for (const {x,top,bottom,w} of projectRules(strokes,layout,words))
      rule(x,top,bottom,w,'measure-rule');
  }
  defs.append(native);
}
