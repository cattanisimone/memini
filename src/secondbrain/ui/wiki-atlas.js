'use strict';

/* Deterministic layout of the page-to-page projection. Coordinates are local to the browser. */
const WikiAtlas = (() => {
  const width = 1000, height = 600;
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));

  function layout(ids, edges) {
    const order = [...ids].sort();
    const neighbors = new Map(order.map(id => [id, new Set()]));
    for (const [a, b, relation] of edges) {
      if (relation === 'nav' || a === b || !neighbors.has(a) || !neighbors.has(b)) continue;
      neighbors.get(a).add(b);
      neighbors.get(b).add(a);
    }
    const seen = new Set(), groups = [], isolates = [];
    for (const id of order) {
      if (seen.has(id)) continue;
      if (!neighbors.get(id).size) { isolates.push(id); continue; }
      const members = [id];
      seen.add(id);
      for (let i = 0; i < members.length; i++) {
        for (const peer of [...neighbors.get(members[i])].sort()) {
          if (!seen.has(peer)) { seen.add(peer); members.push(peer); }
        }
      }
      groups.push(members);
    }
    groups.sort((a, b) => b.length - a.length || a[0].localeCompare(b[0]));
    const points = new Map();
    // Keep disconnected components apart without inventing structural edges.
    function pack(items, x, y, w, h) {
      if (!items.length) return;
      if (items.length === 1) {
        const members = items[0], xy = relax(members, neighbors);
        const xs = xy.map(p => p.x), ys = xy.map(p => p.y);
        let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
        for (let i = 0; i < members.length; i++) {
          x0 = Math.min(x0, xs[i]); x1 = Math.max(x1, xs[i]);
          y0 = Math.min(y0, ys[i]); y1 = Math.max(y1, ys[i]);
        }
        const pad = Math.min(20, w * .12, h * .12);
        const k = Math.min((w - 2*pad) / Math.max(1, x1-x0), (h - 2*pad) / Math.max(1, y1-y0));
        members.forEach((id, i) => points.set(id, {
          x: x+w/2 + (xs[i]-(x0+x1)/2)*k, y: y+h/2 + (ys[i]-(y0+y1)/2)*k,
        }));
        return;
      }
      const total = items.reduce((sum, group) => sum + group.length, 0);
      let cut = 1, left = items[0].length;
      while (cut < items.length-1 && Math.abs(left+items[cut].length-total/2) < Math.abs(left-total/2)) {
        left += items[cut++].length;
      }
      const f = left/total;
      if (w >= h) {
        pack(items.slice(0,cut), x,y,w*f,h); pack(items.slice(cut), x+w*f,y,w*(1-f),h);
      } else {
        pack(items.slice(0,cut), x,y,w,h*f); pack(items.slice(cut), x,y+h*f,w,h*(1-f));
      }
    }
    const strip = isolates.length && groups.length
      ? Math.min(180, Math.max(68, height * isolates.length / order.length)) : 0;
    pack(groups, 15, 15, width-30, height-strip-30);
    if (isolates.length) {
      const area = groups.length ? strip : height;
      const cols = Math.max(1, Math.ceil(Math.sqrt(isolates.length * (width-40) / Math.max(25, area-32))));
      const rows = Math.ceil(isolates.length / cols);
      isolates.forEach((id,i) => points.set(id, {
        x: 20 + (i%cols+.5)*(width-40)/cols,
        y: height-area+24 + (Math.floor(i/cols)+.5)*(area-32)/rows,
      }));
    }
    return {points, isolated: new Set(isolates), strip};
  }

  function relax(members, neighbors) {
    const index = new Map(members.map((id,i) => [id,i]));
    const points = members.map((_,i) => {
      const angle = i*goldenAngle, r = 11*Math.sqrt(i+.5);
      return {x:r*Math.cos(angle), y:r*Math.sin(angle), dx:0, dy:0};
    });
    const pairs = [];
    members.forEach((id,i) => {
      for (const other of neighbors.get(id)) if (index.get(other)>i) pairs.push([i,index.get(other)]);
    });
    for (let step=0; step<80; step++) {
      const cooling = 1-step/100;
      for (const p of points) {
        p.dx = -.012*p.x; p.dy = -.012*p.y;
      }
      repel(points,36,125);
      for (const [i,j] of pairs) {
        const a=points[i], b=points[j], dx=b.x-a.x, dy=b.y-a.y;
        const distance=Math.hypot(dx,dy) || 1;
        const force=.11*(distance-19)/distance;
        a.dx+=dx*force; a.dy+=dy*force; b.dx-=dx*force; b.dy-=dy*force;
      }
      for (const p of points) {
        const factor=Math.min(.65, 8/(Math.hypot(p.dx,p.dy)||1))*cooling;
        p.x+=p.dx*factor; p.y+=p.dy*factor;
      }
    }
    return points;
  }

  function repel(points, radius, strength) {
    const grid = new Map(), limit = radius*radius;
    for (const p of points) {
      p.bx=Math.floor(p.x/radius); p.by=Math.floor(p.y/radius);
      const key=p.bx+','+p.by;
      if (!grid.has(key)) grid.set(key,[]);
      grid.get(key).push(p);
    }
    for (const p of points) {
      for (let x=p.bx-1; x<=p.bx+1; x++) for (let y=p.by-1; y<=p.by+1; y++) {
        for (const q of grid.get(x+','+y) || []) {
          const dx=p.x-q.x, dy=p.y-q.y, d2=dx*dx+dy*dy;
          if (d2 < .0001 || d2 > limit) continue;
          const force=strength/(d2+4);
          p.dx+=dx*force; p.dy+=dy*force;
        }
      }
    }
  }

  function refine(base, edges, membership, strength) {
    const points = new Map();
    for (const [id, point] of base.points) {
      points.set(id, { ...point, anchor:point, group:membership.get(id) });
    }
    const movable = [...points].filter(([id,p])=>p.group || !base.isolated.has(id)).map(([,p])=>p);
    const pairs = [], seen = new Set();
    for (const [a,b,kind] of edges) {
      if (a===b || kind==='nav') continue;
      const key = JSON.stringify(a < b ? [a,b] : [b,a]);
      if (seen.has(key)) continue;
      seen.add(key);
      const p=points.get(a), q=points.get(b);
      const within=p.group && p.group===q.group;
      const across=p.group && q.group && p.group!==q.group;
      const rest=Math.max(9,Math.hypot(q.x-p.x,q.y-p.y))*(within ? 1-.36*strength : 1);
      const stiffness=.07*(within ? 1+.8*strength : across ? 1-.72*strength : 1);
      pairs.push({p,q,rest,stiffness});
    }
    const groups = new Map();
    for (const p of movable) if (p.group) {
      if (!groups.has(p.group)) groups.set(p.group,[]);
      groups.get(p.group).push(p);
    }
    for (let step=0; step<72; step++) {
      for (const p of movable) {
        p.dx=.026*(p.anchor.x-p.x);
        p.dy=.026*(p.anchor.y-p.y);
      }
      for (const members of groups.values()) {
        const x=members.reduce((sum,p)=>sum+p.x,0)/members.length;
        const y=members.reduce((sum,p)=>sum+p.y,0)/members.length;
        for (const p of members) {
          p.dx+=(x-p.x)*.072*strength;
          p.dy+=(y-p.y)*.072*strength;
        }
      }
      repel(movable,18,24*strength);
      for (const {p,q,rest,stiffness} of pairs) {
        const dx=q.x-p.x, dy=q.y-p.y, d=Math.hypot(dx,dy)||1;
        const pull=stiffness*(d-rest)/d;
        p.dx+=dx*pull; p.dy+=dy*pull; q.dx-=dx*pull; q.dy-=dy*pull;
      }
      const cooling=1-step/88;
      for (const p of movable) {
        const factor=Math.min(.62,12/(Math.hypot(p.dx,p.dy)||1))*cooling;
        p.x=Math.max(9,Math.min(width-9,p.x+p.dx*factor));
        p.y=Math.max(9,Math.min(height-9,p.y+p.dy*factor));
      }
    }
    const isolated = new Set([...base.isolated].filter(id=>!membership.has(id)));
    return {points, isolated, strip:base.strip, grouped:true};
  }

  return {layout, refine, width, height};
})();

let atlasRevision = null, atlasLayout = null, atlasWorker = null, atlasPages = [], atlasEdges = [];
const atlasCamera = { x: 500, y: 300, zoom: 1 };
let groupedAtlas = null;
const groupingStrength = { light:.25, medium:.55, strong:.9 };

function atlasScene() {
  const { groups, byPath } = layoutClusters();
  if (!groups.length || !atlasLayout) return atlasLayout;
  const key = atlasRevision + '/' + S.groupBy + '/' + S.groupStrength + '/' + groups.map(group => group.id).join(',');
  if (groupedAtlas?.key !== key) {
    const membership = new Map();
    for (const node of atlasPages) {
      const group = byPath.get(node.path);
      if (group) membership.set(node.id,group.id);
    }
    groupedAtlas = { key, layout: WikiAtlas.refine(atlasLayout,atlasEdges,membership,groupingStrength[S.groupStrength]) };
  }
  return groupedAtlas.layout;
}

function prepareAtlas() {
  const revision = graph?.revision || null;
  if (revision === atlasRevision) return;
  if (atlasWorker) { atlasWorker.terminate(); atlasWorker = null; }
  invalidateRelational(revision);
  atlasRevision = revision;
  atlasLayout = null;
  atlasPages = N.filter(isPage);
  const ids = new Set(atlasPages.map(n => n.id));
  atlasEdges = E.filter(([a,b]) => ids.has(a) && ids.has(b));
  Object.assign(atlasCamera, { x: 500, y: 300, zoom: 1 });
  if (!revision) return;
  if (ids.size > 100 && typeof Worker !== 'undefined') {
    try {
      const worker = new Worker('/assets/wiki-atlas.js');
      atlasWorker = worker;
      const complete = layout => {
        worker.terminate();
        if (worker !== atlasWorker) return;
        atlasWorker = null;
        atlasLayout = layout;
        if (S.view === 'graph' && S.mode === 'atlas') render();
      };
      worker.onmessage = event => complete(event.data);
      worker.onerror = () => {
        if (worker === atlasWorker) complete(WikiAtlas.layout(ids, atlasEdges));
      };
      worker.postMessage({ids, edges: atlasEdges});
      return;
    } catch { if (atlasWorker) atlasWorker.terminate(); atlasWorker = null; }
  }
  atlasLayout = WikiAtlas.layout(ids, atlasEdges);
}

let atlasResize, atlasLabelMeasure;
const edgePriority = { depends_on: 0, links: 1, cites: 2, nav: 3 };

function atlasWorldHeight() {
  const {strip, grouped} = atlasScene();
  return WikiAtlas.height - (S.unlinked || grouped ? 0 : strip);
}

function atlasOutlineClusters() {
  const links = clusterView('community');
  if (isClusterMode(S.groupBy)) return layoutClusters();
  return links.groups.length ? links : clusterView('topic');
}

function atlasClusterHull(points) {
  // Hull of padded node footprints. This also encloses single or collinear members.
  const pad = 15;
  const corners = points.flatMap(({x, y}) =>
    [[x-pad,y-pad], [x-pad,y+pad], [x+pad,y-pad], [x+pad,y+pad]]
  ).sort(([ax,ay], [bx,by]) => ax-bx || ay-by);
  const half = ordered => {
    const hull = [];
    for (const point of ordered) {
      while (hull.length >= 2) {
        const [ax,ay] = hull[hull.length-2], [bx,by] = hull[hull.length-1];
        if ((bx-ax)*(point[1]-ay) - (by-ay)*(point[0]-ax) > 0) break;
        hull.pop();
      }
      hull.push(point);
    }
    return hull.slice(0,-1);
  };
  return half(corners).concat(half(corners.reverse()));
}

function atlasClusterOutlines(pages, points, byPath) {
  const members = new Map();
  for (const node of pages) {
    const group = byPath.get(node.path);
    if (!group) continue;
    if (!members.has(group)) members.set(group, []);
    members.get(group).push(points.get(node.id));
  }
  return [...members].sort(([a,p], [b,q]) => q.length-p.length || a.id.localeCompare(b.id)).map(([group, positions]) => {
    const hull = atlasClusterHull(positions);
    const x = positions.reduce((sum,p) => sum+p.x, 0) / positions.length;
    const y = positions.reduce((sum,p) => sum+p.y, 0) / positions.length;
    const top = Math.min(...hull.map(p => p[1]));
    return '<polygon class="atlas-cluster-outline" points="'+hull.map(p => p.join(',')).join(' ')+'" '+
      'data-name="'+esc(group.label)+'" data-x="'+x+'" data-y="'+y+'" data-top="'+top+'" '+
      'style="--cluster-color:'+clusterColor(group)+'"/>';
  }).join('');
}

function atlasSvg(pages, edges) {
  const {points, isolated, strip} = atlasScene();
  const {byPath} = layoutClusters();
  const grouping = S.clusterOutlines ? atlasOutlineClusters() : null;
  const clusterOnly = Boolean(grouping?.groups.length);
  const outlines = clusterOnly ? atlasClusterOutlines(pages,points,grouping.byPath) : '';
  const near = new Set([S.sel]);
  const laneCounts = new Map(), nextLane = new Map();
  const pairKey = (a,b) => JSON.stringify(a < b ? [a,b] : [b,a]);
  for (const [a,b] of edges) {
    if (a === S.sel) near.add(b);
    if (b === S.sel) near.add(a);
    const key = pairKey(a,b);
    laneCounts.set(key,(laneCounts.get(key)||0)+1);
  }
  const lines = [...edges].sort((a,b) => edgePriority[a[2]] - edgePriority[b[2]]).map(([a,b,k]) => {
    const p = points.get(a), q = points.get(b);
    const on = a === S.sel || b === S.sel;
    const key = pairKey(a,b), lane = nextLane.get(key)||0;
    nextLane.set(key,lane+1);
    const shift = (lane-(laneCounts.get(key)-1)/2)*8*(a<b ? 1 : -1);
    const dx = q.x-p.x, dy = q.y-p.y, d = Math.hypot(dx,dy)||1;
    const path = 'M'+p.x.toFixed(2)+' '+p.y.toFixed(2)+' Q'+((p.x+q.x)/2-shift*dy/d).toFixed(2)+' '+((p.y+q.y)/2+shift*dx/d).toFixed(2)+' '+q.x.toFixed(2)+' '+q.y.toFixed(2);
    const groupA = byPath.get(byId[a].path), groupB = byPath.get(byId[b].path);
    const crosses = groupA && groupB && groupA.id !== groupB.id;
    return '<path class="atlas-edge '+(on?'active ':'')+(crosses?'cross-cluster':'')+'" data-a="'+esc(a)+'" data-b="'+esc(b)+'" data-pair="'+esc(key)+'" data-relation="'+esc(k)+'" d="'+path+'" stroke-dasharray="'+DASH[k]+'"><title>'+esc(byId[a].title+' '+REL[k][0]+' '+byId[b].title)+'</title></path>';
  }).join('');
  const dots = pages.map(n => {
    const p = points.get(n.id), on = n.id===S.sel, hot = near.has(n.id);
    const score = S.sizeBy==='uniform' ? 0 : S.sizeBy==='links' ? degree(n.id) : citesOf(n.id).length;
    const size = 2.4+Math.min(3.2,Math.sqrt(score)*.54);
    const shape = n.kind==='hub' ? '<path d="M0 -'+size+' L'+size+' 0 0 '+size+' -'+size+' 0Z"/>' : '<circle r="'+size+'"/>';
    return '<g class="atlas-page'+(on?' selected':hot?' neighbor':'')+'" role="button" tabindex="'+(on?'0':'-1')+'" aria-pressed="'+on+'" aria-label="'+esc(n.title)+'" '+act('atlasPick',n.id)+' transform="translate('+p.x.toFixed(2)+' '+p.y.toFixed(2)+')" style="--node-color:'+colorOf(n)+'"><title>'+esc(n.title)+'</title><g class="atlas-glyph" data-radius="'+size+'"><circle class="hit" r="'+(size+4)+'"/>'+(on?'<circle class="halo" r="'+(size+3)+'"/>':'')+shape+'</g></g>';
  }).join('');
  const unlinked = pages.filter(n=>isolated.has(n.id)).length;
  const note = strip && unlinked && S.unlinked ? '<path class="atlas-divider" d="M18 '+(600-strip)+'h964"/>' : '';
  return '<div class="atlas-surface"><svg id="wiki-atlas" role="group" tabindex="0" aria-label="Wiki page network" aria-describedby="atlas-instructions" data-cluster-outlines="'+clusterOnly+'">'+
    '<g aria-hidden="true" pointer-events="none">'+outlines+'</g><g fill="none">'+lines+'</g>'+
    note+dots+'<g id="atlas-labels" aria-hidden="true" pointer-events="none"></g></svg>'+
    '<div id="atlas-instructions" class="sr">Drag or use arrow keys to pan. Scroll, pinch or use plus and minus to zoom. Select a page to inspect it.</div>'+
    '<output class="atlas-hint" id="atlas-density" aria-live="off"></output></div>';
}

function atlasProjection(svg) {
  const w = svg.clientWidth, h = svg.clientHeight;
  const scale = Math.min(w/WikiAtlas.width,h/atlasWorldHeight())*atlasCamera.zoom;
  if (!scale) return null;
  const left = atlasCamera.x-w/(2*scale), top = atlasCamera.y-h/(2*scale);
  const position = p => ({ x: (p.x-left)*scale, y: (p.y-top)*scale });
  return { w, h, scale, left, top, position };
}

function atlasInside(p, w, h, pad=0) {
  return p && p.x >= -pad && p.y >= -pad && p.x <= w+pad && p.y <= h+pad;
}

function visibleAtlasNodes(svg, projection) {
  const { w,h,scale,position } = projection;
  const points = new Map(), visible = [];
  const glyphScale = Math.min(1.28,1+Math.max(0,Math.log2(atlasCamera.zoom))*.08)/scale;
  const resizeGlyph = svg.dataset.glyphScale !== String(glyphScale);
  const layout = atlasScene();
  for (const dot of svg.querySelectorAll('.atlas-page')) {
    const id = dot.dataset.arg, p = position(layout.points.get(id));
    points.set(id,p);
    const inside = atlasInside(p,w,h,14);
    dot.classList.toggle('atlas-culled',!inside);
    if (!inside) continue;
    const glyph = dot.querySelector('.atlas-glyph');
    if (resizeGlyph || glyph.getAttribute('transform') !== 'scale('+glyphScale+')') {
      glyph.setAttribute('transform','scale('+glyphScale+')');
    }
    const node = byId[id];
    visible.push({ node, p, radius: Number(glyph.dataset.radius)*glyphScale*scale, key: id });
  }
  svg.dataset.glyphScale = String(glyphScale);
  return { points, visible };
}

function styleAtlasEdges(svg, projection, points, focus) {
  const {w,h} = projection;
  const counts = new Map(), pairs = new Set(), neighbors = new Set();
  const zoom = atlasCamera.zoom;
  const limits = S.detail === 'sparse' ? [2,4,4] : [3,6,Infinity];
  const tier = zoom < 1.65 ? 0 : zoom < 3.2 ? 1 : 2;
  const budget = S.detail === 'dense' ? Infinity : limits[tier];
  let shown = 0;
  for (const edge of svg.querySelectorAll('.atlas-edge')) {
    const {a,b,pair} = edge.dataset;
    const on = a === focus || b === focus || a === S.sel || b === S.sel;
    if (on) { neighbors.add(a); neighbors.add(b); }
    const p = points.get(a), q = points.get(b);
    const inView = on ? atlasInside(p,w,h,10) || atlasInside(q,w,h,10)
      : atlasInside(p,w,h,28) && atlasInside(q,w,h,28);
    const countA = counts.get(a) || 0, countB = counts.get(b) || 0;
    const allowed = on || (countA < budget && countB < budget && (!pairs.has(pair) || budget === Infinity));
    const show = inView && allowed;
    edge.classList.toggle('atlas-culled',!show);
    edge.classList.toggle('focused',on);
    if (!show) continue;
    shown++;
    if (on) continue;
    counts.set(a,countA+1); counts.set(b,countB+1); pairs.add(pair);
  }
  return { shown, neighbors };
}

function fitAtlasLabel(title, maxWidth) {
  if (atlasLabelMeasure.measureText(title).width <= maxWidth) return title;
  let lo = 1, hi = title.length;
  while (lo < hi) {
    const mid = Math.ceil((lo+hi)/2);
    if (atlasLabelMeasure.measureText(title.slice(0,mid)+'…').width <= maxWidth) lo=mid;
    else hi=mid-1;
  }
  return title.slice(0,lo)+'…';
}

function drawAtlasClusterLabels(svg, projection, drawer) {
  const {w,h,scale,left,top,position} = projection;
  if (!atlasLabelMeasure) atlasLabelMeasure = document.createElement('canvas').getContext('2d');
  atlasLabelMeasure.font = '680 13px '+getComputedStyle(svg).fontFamily;
  const occupied = drawer ? [drawer] : [];
  const html = [];
  for (const polygon of svg.querySelectorAll('.atlas-cluster-outline')) {
    const {name,x,y,top:upper} = polygon.dataset;
    const center = position({x:Number(x),y:Number(y)});
    const upperEdge = position({x:Number(x),y:Number(upper)});
    const text = fitAtlasLabel(name,Math.min(w*.45,235));
    const width = atlasLabelMeasure.measureText(text).width;
    if (center.x < 0 || center.x > w) continue;
    const start = Math.max(8,Math.min(w-width-8,center.x-width/2));
    const baseline = [upperEdge.y-7,upperEdge.y+16,center.y+4].find(y =>
      y >= 16 && y <= h-30 &&
      !occupied.some(b => start-5<b[2] && start+width+5>b[0] && y-13<b[3] && y+5>b[1])
    );
    if (baseline === undefined) continue;
    occupied.push([start-5,baseline-13,start+width+5,baseline+5]);
    html.push('<text class="atlas-label atlas-cluster-label" x="'+(left+start/scale)+'" y="'+
      (top+baseline/scale)+'" font-size="'+(13/scale)+'" stroke-width="'+(4.4/scale)+'">'+esc(text)+'</text>');
  }
  svg.querySelector('#atlas-labels').innerHTML=html.join('');
  return html.length;
}

function drawAtlasLabels(svg, projection, visible, neighbors, focus, drawer) {
  const {w,h,scale,left,top} = projection;
  const zoom = atlasCamera.zoom;
  const layout = atlasScene();
  const {byPath} = layoutClusters();
  const labelGroup = item => {
    const group = byPath.get(item.node.path);
    return group && group.representatives[0] === item.node.path && zoom <= 1.65 ? group : null;
  };
  const ranked = visible.sort((a,b)=>Number(b.key===focus)-Number(a.key===focus) ||
    Number(b.key===S.sel)-Number(a.key===S.sel) ||
    Number(Boolean(labelGroup(b)))-Number(Boolean(labelGroup(a))) ||
    Number(neighbors.has(b.key))-Number(neighbors.has(a.key)) ||
    degree(b.key)-degree(a.key) || a.node.title.localeCompare(b.node.title));
  if (!atlasLabelMeasure) atlasLabelMeasure = document.createElement('canvas').getContext('2d');
  atlasLabelMeasure.font = '600 13px '+getComputedStyle(svg).fontFamily;
  const density = S.detail === 'dense' ? 1.5 : S.detail === 'sparse' ? .6 : 1;
  const limit = Math.max(4,Math.min(95,Math.round(w*h/37000*(1+Math.min(3,zoom-.65))*density)));
  const gap = S.detail === 'dense' ? 3 : 6;
  const maxWidth = Math.min(w*.38,zoom > 2.5 ? 255 : 164);
  const occupied = drawer ? [drawer] : [];
  const html = [];
  for (const item of ranked) {
    const {p,key,radius,node} = item;
    if (!atlasInside(p,w,h-36,0) || p.y < 12 || p.x < 5) continue;
    if (layout.isolated.has(key) && zoom < 1.6 && !neighbors.has(key) && key !== S.sel) continue;
    const title = fitAtlasLabel(labelGroup(item)?.label || node.title,maxWidth);
    const width = atlasLabelMeasure.measureText(title).width;
    const anchor = [p.x+radius+7,p.x-radius-7-width].find(x => x-gap >= 0 && x+width+gap <= w &&
      !occupied.some(b => x-gap<b[2] && x+width+gap>b[0] && p.y-10<b[3] && p.y+10>b[1]));
    if (anchor === undefined) continue;
    occupied.push([anchor-gap,p.y-10,anchor+width+gap,p.y+10]);
    html.push('<text class="atlas-label'+(key===S.sel||key===focus?' selected':'')+'" x="'+(left+anchor/scale)+'" y="'+(top+(p.y+4)/scale)+'" font-size="'+(13/scale)+'" stroke-width="'+(3.6/scale)+'">'+esc(title)+'</text>');
    if (html.length>=limit) break;
  }
  svg.querySelector('#atlas-labels').innerHTML=html.join('');
  return html.length;
}

function updateAtlasCamera(svg, focus) {
  const projection = atlasProjection(svg);
  if (!projection) return;
  const {w,h,scale,left,top} = projection;
  svg.setAttribute('viewBox',[left,top,w/scale,h/scale].join(' '));
  svg.dataset.zoom = String(atlasCamera.zoom);
  const {points, visible} = visibleAtlasNodes(svg, projection);
  const {shown, neighbors} = styleAtlasEdges(svg,projection,points,focus);
  const inspector = document.querySelector('.atlas-inspector');
  const box = inspector?.getBoundingClientRect(), map = svg.getBoundingClientRect();
  const drawer = box ? [box.left-map.left,box.top-map.top,box.right-map.left,box.bottom-map.top] : null;
  const clusterOnly = svg.dataset.clusterOutlines === 'true';
  const labels = clusterOnly ? drawAtlasClusterLabels(svg,projection,drawer)
    : drawAtlasLabels(svg,projection,visible,neighbors,focus,drawer);
  document.getElementById('atlas-density').textContent = shown+' links · '+labels+
    (clusterOnly ? ' cluster labels · ' : ' labels · ')+Math.round(atlasCamera.zoom*100)+'%';
}

function zoomAtlasBy(svg, factor, anchor) {
  const before = atlasCamera.zoom;
  const after = Math.max(.65,Math.min(12,before*factor));
  if (anchor) {
    atlasCamera.x=anchor.x+(atlasCamera.x-anchor.x)*before/after;
    atlasCamera.y=anchor.y+(atlasCamera.y-anchor.y)*before/after;
  }
  atlasCamera.zoom=after;
  svg.dispatchEvent(new Event('atlas:camera'));
}

function fitAtlasGroup(svg, group) {
  const ids = new Set(atlasPages.filter(node => group.members.includes(node.path)).map(node => node.id));
  const layout = atlasScene();
  const points = [...ids].map(id => layout.points.get(id)).filter(Boolean);
  if (!points.length) return;
  const xs = points.map(p => p.x), ys = points.map(p => p.y);
  const x = Math.min(...xs), y = Math.min(...ys), w = Math.max(...xs) - x, h = Math.max(...ys) - y;
  const base = Math.min(svg.clientWidth/WikiAtlas.width, svg.clientHeight/atlasWorldHeight());
  if (!base) return;
  Object.assign(atlasCamera, { x: x+w/2, y: y+h/2,
    zoom: Math.max(.65, Math.min(7, Math.min(svg.clientWidth/(w+55),svg.clientHeight/(h+55))/base)) });
  svg.dispatchEvent(new Event('atlas:camera'));
}

function atlasZoom(action) {
  if(S.atlasStyle==='relational'){relationalZoom(action);return;}
  const svg=document.getElementById('wiki-atlas');
  if (!svg) return;
  if (action==='fit') {
    const group = layoutClusters().groups.find(group => group.id === S.cluster);
    if (group) { fitAtlasGroup(svg, group); return; }
    Object.assign(atlasCamera,{x:WikiAtlas.width/2,y:atlasWorldHeight()/2,zoom:1});
    svg.dispatchEvent(new Event('atlas:camera'));
  } else zoomAtlasBy(svg,action==='in'?1.5:1/1.5);
}

function bindAtlas() {
  atlasResize?.disconnect();
  relationalResize?.disconnect();
  if(S.view==='graph'&&S.mode==='atlas'&&S.atlasStyle==='relational'){bindRelationalAtlas();return;}
  const svg=document.getElementById('wiki-atlas');
  if (!svg) return;
  if (atlasCamera.zoom===1 && atlasCamera.x===500 && atlasCamera.y===300 && !S.unlinked) atlasCamera.y=atlasWorldHeight()/2;
  let gesture=null, blockClick=false, frame=0, focus=null;
  const pointers = new Map();
  const redraw=()=>{ if (!frame) frame=requestAnimationFrame(()=>{frame=0; if (svg.isConnected) updateAtlasCamera(svg,focus);}); };
  const rectPoint = e => ({ x:e.clientX, y:e.clientY });
  const world = p => {
    const rect=svg.getBoundingClientRect(), view=atlasProjection(svg);
    return {x:view.left+(p.x-rect.left)/view.scale,y:view.top+(p.y-rect.top)/view.scale};
  };
  const gestureAt = () => {
    const [a,b] = pointers.values();
    return b ? { x:(a.x+b.x)/2, y:(a.y+b.y)/2, distance:Math.hypot(a.x-b.x,a.y-b.y) }
      : a ? { ...a, distance:0 } : null;
  };
  atlasResize = new ResizeObserver(redraw);
  atlasResize.observe(svg);
  svg.addEventListener('atlas:camera',redraw);
  svg.addEventListener('wheel', e=>{
    e.preventDefault();
    const delta = e.deltaY * (e.deltaMode===1 ? 16 : e.deltaMode===2 ? svg.clientHeight : 1);
    zoomAtlasBy(svg,Math.exp(-Math.max(-180,Math.min(180,delta))*.0028),world(rectPoint(e)));
  },{passive:false});
  svg.addEventListener('pointerdown', e=>{
    if (e.button!==0) return;
    if (!pointers.size) blockClick=false;
    pointers.set(e.pointerId,rectPoint(e));
    gesture = gestureAt();
  });
  svg.addEventListener('pointermove', e=>{
    if (!pointers.has(e.pointerId)) {
      const target = e.target.closest('.atlas-page');
      const next = target?.dataset.arg ?? null;
      if (next!==focus) {focus=next;redraw();}
      return;
    }
    pointers.set(e.pointerId,rectPoint(e));
    const next = gestureAt(), dx=next.x-gesture.x, dy=next.y-gesture.y;
    if (!blockClick && pointers.size===1 && Math.hypot(dx,dy)<4) return;
    if (!svg.hasPointerCapture(e.pointerId)) svg.setPointerCapture(e.pointerId);
    blockClick=true; svg.classList.add('panning');
    const scale=atlasProjection(svg).scale;
    atlasCamera.x-=dx/scale; atlasCamera.y-=dy/scale;
    if (next.distance && gesture.distance) zoomAtlasBy(svg,next.distance/gesture.distance,world(next));
    gesture=next;
    redraw();
  });
  const end = e=>{pointers.delete(e.pointerId);gesture=gestureAt();if (!gesture) svg.classList.remove('panning');};
  svg.addEventListener('pointerup',end);
  svg.addEventListener('pointercancel',end);
  svg.addEventListener('pointerleave',e=>{focus=null; if (!svg.hasPointerCapture(e.pointerId)) end(e);redraw();});
  svg.addEventListener('click', e=>{if (blockClick) {e.stopPropagation();blockClick=false;}},true);
  svg.addEventListener('keydown', e=>{
    if ((e.key==='Enter'||e.key===' ') && e.target.dataset.arg) {
      e.preventDefault(); ACT.atlasPick(e.target.dataset.arg); return;
    }
    const pan={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key];
    if (pan) {e.preventDefault();const scale=atlasProjection(svg).scale;atlasCamera.x+=pan[0]*80/scale;atlasCamera.y+=pan[1]*80/scale;redraw();}
    if (['+','=','-','Home'].includes(e.key)) {e.preventDefault();atlasZoom(e.key==='Home'?'fit':e.key==='-'?'out':'in');}
  });
  updateAtlasCamera(svg,focus);
}

if (typeof WorkerGlobalScope !== 'undefined' && self instanceof WorkerGlobalScope) {
  self.onmessage = event => self.postMessage(WikiAtlas.layout(event.data.ids, event.data.edges));
}
