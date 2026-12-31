'use strict';

/* Independent relational cartography view. Geometry comes from the verified
 * Wiki revision; colour and continuous navigation never change the geometry. */
let relationalCache=null, relationalResize=null, relationalLinks=true;
let relationalIslands='relations';
let relationalFocus=null, relationalHover=null, relationalPendingPage=null;
const relationalCamera={x:500,y:300,zoom:1};
const RELATIONAL_MAX_ZOOM=160;
let rPreviewRevision=null, rPreviews=new Map(), rPreviewInFlight=0;

function rPagePreview(id){
  const revision=graph?.revision;
  if(!revision)return '';
  if(rPreviewRevision!==revision){rPreviewRevision=revision;rPreviews=new Map();rPreviewInFlight=0;}
  if(rPreviews.has(id))return rPreviews.get(id).excerpt||'';
  if(rPreviewInFlight>=2)return '';
  const entry={excerpt:'',pending:true}, cache=rPreviews;
  cache.set(id,entry);rPreviewInFlight++;
  if(cache.size>40){
    const oldest=[...cache].find(([key,value])=>key!==id&&!value.pending);
    if(oldest)cache.delete(oldest[0]);
  }
  const query=new URLSearchParams({revision,id});
  fetch('/api/page-preview?'+query,{cache:'no-store',signal:AbortSignal.timeout(10000)})
    .then(r=>r.ok?r.json():null)
    .then(data=>{
      if(rPreviews===cache&&graph?.revision===revision&&data?.revision===revision&&data?.id===id&&typeof data.excerpt==='string')
        entry.excerpt=data.excerpt.slice(0,720);
    }).catch(()=>{}).finally(()=>{
      entry.pending=false;
      if(rPreviews===cache){
        rPreviewInFlight--;
        if(S.view==='graph'&&S.mode==='atlas'&&S.atlasStyle==='relational')
          document.getElementById('wiki-atlas')?.dispatchEvent(new Event('relational:camera'));
      }
    });
  return '';
}
const rTitle=s=>String(s||'Unclassified').replaceAll('-',' ').replace(/\b\w/g,x=>x.toUpperCase());
const rHash=s=>{let h=2166136261;for(const c of String(s))h=Math.imul(h^c.charCodeAt(0),16777619)>>>0;return h;};
function rColorInfo(n){return knowledgeColorInfo(n);}
function rDominant(ids){
  const counts=new Map();
  for(const id of ids){const n=byId[id];if(!n)continue;const c=rColorInfo(n);
    const old=counts.get(c.key);if(old)old.count++;else counts.set(c.key,{...c,count:1});}
  return [...counts.values()].sort((a,b)=>b.count-a.count||a.key.localeCompare(b.key))[0]||
    {key:'unclassified',label:'Unclassified',color:mineralToken('slate')};
}
function rPath(feature,scale=1,dx=0,dy=0){
  const project=scale===1&&!dx&&!dy ? (x,y)=>x+' '+y :
    (x,y)=>+(x*scale+dx).toFixed(4)+' '+ +(y*scale+dy).toFixed(4);
  return feature.polygons.flatMap(poly=>poly.map(ring=>ring.map(([x,y],i)=>
    (i?'L':'M')+project(x,y)).join(' ')+'Z')).join(' ');
}
function rPlaceIslands(cache){
  const {data,original}=cache,layout=data.islandLayout;
  const related=layout&&relationalIslands==='relations';
  if(related&&!cache.related){
    const {scale,offsets}=layout, shifts=new Map();
    const coasts=data.lands.map(land=>{
      const offset=offsets[land.id];
      for(const cid of land.members)shifts.set(cid,offset);
      return rPath(land,scale,...offset);
    });
    const features=new Map();
    for(const [id,f] of original.features){
      const [dx,dy]=shifts.get(f.kind==='country'?id:f.country);
      const move=(x,i)=>scale*x+(i%2?dy:dx);
      features.set(id,{...f,path:rPath(f,scale,dx,dy),anchor:f.anchor.map(move),
        bounds:f.bounds.map(move),area:f.area*scale*scale,rects:f.rects.map(r=>r.map(x=>x*scale))});
    }
    cache.related={coasts,features};
  }
  // The paths, label clipping, arcs, hit testing, search and minimap all
  // consume the same projection. Keep the original API geometry untouched.
  Object.assign(cache,related?cache.related:original);
}
function rSwitchIslands(mode){
  if(!relationalCache?.data?.islandLayout||mode===relationalIslands)return;
  const {features,coasts}=relationalCache;
  const focus=relationalFocus;
  const overview=relationalCamera.zoom===1&&!S.inspect&&S.detail!=='dense';
  relationalIslands=mode;
  rPlaceIslands(relationalCache);
  rReset();
  if(S.inspect)rFit(focus||S.sel,true);
  render();
  // Both projections have identical vertex order. Animate only the visible
  // overview, without regenerating geometry or animating thousands of pages.
  const svg=document.getElementById('wiki-atlas');
  if(!overview||!svg||coasts.length>200||relationalCache.data.countries.length>400||
     matchMedia('(prefers-reduced-motion: reduce)').matches||!CSS.supports('d','path("M0 0L1 1")'))return;
  const motion={duration:620,easing:'ease-in-out'};
  const move=(el,from)=>el.animate({d:['path("'+from+'")','path("'+el.getAttribute('d')+'")']},motion);
  svg.querySelectorAll('.relational-coast').forEach((el,i)=>move(el,coasts[i]));
  svg.querySelectorAll('.relational-country').forEach(el=>move(el,features.get(el.dataset.rId).path));
  for(const layer of svg.querySelectorAll('#r-arcs,#r-labels'))
    layer.animate([{opacity:0},{opacity:0,offset:.7},{opacity:1}],motion);
}
function rIslandExplanation(id){
  const cache=relationalCache, f=cache?.features?.get(id);
  if(!f||S.atlasStyle!=='relational'||!cache.data?.islandReasons)return '';
  const here=f.kind==='country'?id:f.country;
  const info=cache.data.islandReasons[cache.landOf.get(here)];
  if(!info)return '';
  const unmatched={
    index:'This island contains only index pages. Navigation does not determine proximity.',
    unavailable:'No matching page vectors or shared classification could place this island.',
    weak:'No strong reciprocal match or specific shared classification was found.'
  };
  let content,peersShown=0;
  if(!cache.data.islandLayout||relationalIslands==='size'){
    content=cache.data.islandLayout?'Size packs islands by area. Switch to Relations to see connections.':
      'No cross-island match. The map uses compact placement.';
  }else if(info.unmatched){
    content=esc(unmatched[info.unmatched]||'No reliable match.')+' Position is independent of other topics.';
  }else{
    const peers=[...info.peers].sort((a,b)=>Number(b.from===here)-Number(a.from===here));
    content=peers.map(p=>{
      const source=cache.features.get(p.from),target=cache.features.get(p.to);
      if(!source||!target)return '';
      const reason={
        wiki:p.detail+(p.detail===1?' explicit Wiki connection':' explicit Wiki connections'),
        pages:'Mutual page similarity',content:'Mutual territory similarity',
        domain:'Shared domain',subdomain:'Shared subdomain',project:'Shared project'
      }[p.reason];
      const detail=['project','subdomain','domain'].includes(p.reason)?' · '+rTitle(p.detail):'';
      const visible=target.members.some(pid=>cache.visible.has(pid));
      peersShown++;
      const title=esc(source.label)+' ↔ '+esc(target.label);
      return '<button type="button" class="hov" '+act('relationalPick',target.id)+(visible?'':' disabled')+'>'+
        '<span><b>'+title+'</b><small>'+esc(reason+detail)+(visible?'':' · Filtered')+'</small></span>'+
        inspectorIcon('M9 6l6 6-6 6')+'</button>';
    }).join('');
  }
  const count=peersShown?'<span class="mono">'+peersShown+'</span>':'';
  return '<section class="island-why" aria-label="Island placement">'+
    '<details'+(f.kind==='page'?'':' open')+'><summary>'+
    inspectorIcon('M3 5l6-2 6 2 6-2v16l-6 2-6-2-6 2zM9 3v16m6-14v16')+
    'Island placement'+count+inspectorIcon('M6 9l6 6 6-6')+'</summary>'+
    '<div class="island-reasons">'+content+'</div></details></section>';
}
function rTerritoryInspector(f){
  const members=f.members.filter(id=>relationalCache.visible.has(id));
  return '<div class="inspector-heading"><h2>'+esc(f.label)+'</h2><div class="inspector-meta">'+members.length+
    (members.length===1?' page':' pages')+'</div></div>'+rIslandExplanation(f.id)+
    '<section class="island-why" aria-label="Territory pages"><div class="cap">Pages</div>'+
    members.map(id=>'<button type="button" class="hov" '+act('find',id)+'>'+esc(byId[id].title)+'</button>').join('')+'</section>';
}
function relationalLegend(pages){
  const counts=new Map();
  for(const page of pages){const c=rColorInfo(page),old=counts.get(c.key);if(old)old.count++;else counts.set(c.key,{...c,count:1});}
  const colors=[...counts.values()].sort((a,b)=>b.count-a.count||a.label.localeCompare(b.label));
  return '<div class="relational-legend"><span class="cap">'+esc(DIMS[S.colorBy].label)+'</span>'+
    colors.map(c=>'<span title="'+esc(c.label+' · '+c.count+' pages')+'"><i style="background:'+c.color+'"></i>'+esc(c.label)+'</span>').join('')+
    '</div>';
}
function invalidateRelational(revision){
  if(relationalCache?.revision!==revision){
    relationalCache?.controller?.abort();
    relationalCache=null;relationalHover=null;
    rPreviewRevision=null;rPreviews=new Map();rPreviewInFlight=0;
  }
}
function rRequest(){
  if(!graph?.revision)return null;
  const settings=JSON.stringify([S.groupBy,S.groupBy==='classification'?S.classDims:[],S.classDepth,S.relationalSizeBy]);
  const affinity=graph.affinity??graph.topics;
  const key=JSON.stringify([graph.revision,settings,affinity?.layout_id,affinity?.groups?.map(g=>g.id)]);
  if(relationalCache?.key===key)return relationalCache;
  const old=relationalCache;
  if(old&&old.settings!==settings){Object.assign(relationalCamera,{x:500,y:300,zoom:1});relationalFocus=null;}
  old?.controller?.abort();
  const controller=new AbortController(),cache={key,settings,revision:graph.revision,controller,data:null,error:false};
  relationalCache=cache;
  const query=new URLSearchParams({revision:graph.revision,group:S.groupBy,dims:S.groupBy==='classification'?S.classDims.join(','):'',
    depth:String(S.classDepth),size:S.relationalSizeBy});
  const redraw=()=>{if(relationalCache===cache&&S.view==='graph'&&S.mode==='atlas'&&S.atlasStyle==='relational')render();};
  fetch('/api/relational-map?'+query,{cache:'no-store',signal:controller.signal})
    .then(r=>{if(!r.ok)throw Error('Map unavailable');return r.json();})
    .then(data=>{
      if(relationalCache!==cache)return;
      if(data.engine!=='relational'||data.revision!==graph.revision)throw Error('Stale geometry');
      const ids=new Set(N.filter(isPage).map(n=>n.id));
      const features=new Map(), countryOf=new Map();
      for(const [kind,rows] of [['country',data.countries],['region',data.regions],['page',data.pages]]){
        for(const row of rows){
          if(features.has(row.id)||!row.polygons.length||!row.rects||row.bounds.length!==4)throw Error('Invalid map feature');
          if(kind==='page'&&!ids.has(row.id))throw Error('Unknown page');
          const feature={...row,kind,path:rPath(row)};
          features.set(row.id,feature);
          if(kind==='page')countryOf.set(row.id,row.country);
        }
      }
      if(countryOf.size!==ids.size||data.pages.length!==ids.size)throw Error('Incomplete map');
      for(const p of data.pages)if(!features.has(p.country)||!features.has(p.region))throw Error('Invalid map hierarchy');
      cache.data=data;cache.original={features,coasts:data.lands.map(f=>rPath(f))};cache.countryOf=countryOf;
      cache.landOf=new Map(data.lands.flatMap(land=>land.members.map(cid=>[cid,land.id])));
      rPlaceIslands(cache);
      if(relationalFocus&&!features.has(relationalFocus))relationalFocus=null;
      if(relationalPendingPage){rFit(relationalPendingPage,true);relationalPendingPage=null;}
      redraw();
    }).catch(()=>{if(relationalCache===cache){cache.error=true;redraw();}});
  return cache;
}
function rFit(id,reserveInspector=false){
  const f=relationalCache?.features?.get(id);
  if(!f)return;
  const [x0,y0,x1,y1]=f.bounds;
  const svg=document.getElementById('wiki-atlas'),w=svg?.clientWidth||1000,h=svg?.clientHeight||600;
  const base=Math.min(w/1000,h/600);
  // Match the full-height right sheet's CSS width; the underlying map
  // remains the same size, so center the selected territory in its exposed area.
  const drawerWidth=Math.min(Math.max(420,window.innerWidth*.44),680,window.innerWidth-58);
  const mapRight=svg?.getBoundingClientRect().right||window.innerWidth;
  const overlap=Math.max(0,mapRight-(window.innerWidth-drawerWidth));
  // A phone sheet covers the whole map. Fit the space visible after dismissal.
  const reserve=reserveInspector&&!phoneMedia.matches?Math.min(Math.max(0,w-100),overlap):0;
  const available=Math.max(76,w-reserve-24);
  const page=f.kind==='page';
  const head=page?Math.min(52,h*.12):20, foot=page?Math.min(80,h*.18):20;
  const desired=Math.min(available/Math.max(.001,x1-x0),(h-head-foot)/Math.max(.001,y1-y0))/base;
  // The label anchor can be far from the middle of a narrow or asymmetric cell.
  // Frame its full bounds, keeping a margin of neighboring territory in view.
  const minZoom=page ? .85 : f.kind==='region'?2.8:1.55;
  const zoom=Math.max(minZoom,Math.min(RELATIONAL_MAX_ZOOM,desired*(page ? .70 : .9/1.12)));
  const scale=base*zoom;
  Object.assign(relationalCamera,{x:(x0+x1)/2+reserve/(2*scale),y:(y0+y1)/2+(foot-head)/(2*scale),zoom});
  relationalFocus=id;
}
function relationalFind(id){
  const group=layoutClusters().byPath.get(byId[id].path);
  if(S.cluster&&group?.id!==S.cluster)S.cluster='';
  delete S.hidden[S.colorBy+':'+dimVal(byId[id],S.colorBy)];
  if(relationalCache?.features?.has(id))rFit(id,true);else relationalPendingPage=id;
  ACT.atlasPick(id);
}
function relationalPick(id){
  const f=relationalCache?.features?.get(id);
  if(!f)return;
  rFit(id,f.kind==='page');
  if(f.kind==='page')ACT.atlasPick(id);
  else {S.inspect=false;render();}
}
function rReset(){
  relationalFocus=null;relationalHover=null;
  Object.assign(relationalCamera,{x:500,y:300,zoom:1});
}
function relationalZoom(action){
  const svg=document.getElementById('wiki-atlas');
  if(action==='fit'){
    // A selected cluster is a semantic filter, not a geometry recomputation.
    const group=layoutClusters().groups.find(g=>g.id===S.cluster);
    const country=group&&relationalCache?.data?.countries.find(c=>c.members.some(id=>group.members.includes(byId[id]?.path)));
    if(country)rFit(country.id);else rReset();
  }else relationalCamera.zoom=Math.max(.85,Math.min(RELATIONAL_MAX_ZOOM,relationalCamera.zoom*(action==='in'?1.5:1/1.5)));
  svg?.dispatchEvent(new Event('relational:camera'));
}
function rFeature(f,visible,kind){
  const ids=f.kind==='page'?[f.id]:f.members;
  if(!ids.some(id=>visible.has(id)))return '';
  const c=rDominant(ids.filter(id=>visible.has(id)));
  const label=f.kind==='page'?byId[f.id].title:f.label;
  const selected=f.kind==='page'&&S.sel===f.id;
  const pressed=f.kind==='page'?' aria-pressed="'+selected+'"':'';
  return '<path class="relational-feature relational-'+kind+(selected?' selected':'')+'" data-r-id="'+esc(f.id)+'" data-r-kind="'+kind+
    '" '+act('relationalPick',f.id)+pressed+' role="button" tabindex="-1" aria-label="'+esc(label)+'" d="'+f.path+
    '" fill-rule="evenodd" style="--land-color:'+c.color+';--shade:'+(rHash(f.id)%13)+'"><title>'+esc(label+
    (f.kind==='page'?' · '+degree(f.id)+' links': ' · '+ids.length+' pages'))+'</title></path>';
}
function relationalAtlasView(pages,edges){
  const cache=rRequest();
  if(!cache?.data)return '<div class="atlas-loading" role="status">'+(cache?.error?
    '<div>Relational map unavailable. <button class="btn hov" '+act('relationalRetry')+'>Retry map</button></div>':'Drawing relational geography…')+'</div>';
  if(!pages.length)return '<p role="status">No visible pages.</p>';
  const data=cache.data,features=cache.features,visible=new Set(pages.map(n=>n.id));
  cache.visible=visible;cache.edges=edges;
  const layer=(kind,items)=>items.map(row=>rFeature(features.get(row.id),visible,kind)).join('');
  const mini=data.countries.filter(c=>c.members.some(id=>visible.has(id))).map(c=>
    '<path d="'+features.get(c.id).path+'" fill-rule="evenodd" fill="'+rDominant(c.members).color+'" fill-opacity=".72" stroke="var(--map-coast)" stroke-width="2"/>').join('');
  const land=cache.coasts.map(path=>'<path d="'+path+'" class="relational-coast" fill="none" fill-rule="evenodd"/>').join('');
  return '<div class="atlas-surface relational-surface"><svg id="wiki-atlas" class="atlas-relational" role="group" tabindex="0" aria-label="Wiki page network" data-territory-engine="relational" aria-describedby="atlas-instructions">'+
    '<g id="r-countries">'+layer('country',data.countries)+'</g><g id="r-regions">'+layer('region',data.regions)+'</g>'+
    '<g id="r-pages">'+layer('page',data.pages)+'</g><g pointer-events="none">'+land+'</g><g id="r-arcs" pointer-events="none"></g>'+
    '<g id="r-highlight" pointer-events="none" aria-hidden="true"><path/><path/></g>'+
    '<g id="r-labels" pointer-events="none"></g></svg>'+
    '<div class="relational-map-heading"><span class="cap" id="r-level">WORLD / RELATIONAL</span><span id="r-location">Whole wiki</span></div>'+
    '<div class="relational-minimap" id="r-minimap"><svg viewBox="0 0 1000 600" aria-label="Map overview">'+mini+'<rect id="r-mini-view" fill="none" stroke="var(--map-text)" stroke-width="7"/></svg></div>'+
    '<div id="atlas-instructions" class="sr">Drag or scroll to navigate. Select a country or region to zoom, or a page to inspect it.</div>'+
    '<output class="relational-status" id="atlas-density"></output></div>';
}
function rProjection(svg){
  const w=svg.clientWidth,h=svg.clientHeight,scale=Math.min(w/1000,h/600)*relationalCamera.zoom;
  if(!scale)return null;
  const left=relationalCamera.x-w/(2*scale),top=relationalCamera.y-h/(2*scale);
  return {w,h,scale,left,top,position:f=>({x:(f.anchor[0]-left)*scale,y:(f.anchor[1]-top)*scale})};
}
const rInside=(f,v)=>{const [x0,y0,x1,y1]=f.bounds;return (x1-v.left)*v.scale>=-3&&(y1-v.top)*v.scale>=-3&&(x0-v.left)*v.scale<=v.w+3&&(y0-v.top)*v.scale<=v.h+3;};
function rProjected(f,v){
  return [(f.bounds[2]-f.bounds[0])*v.scale,(f.bounds[3]-f.bounds[1])*v.scale,f.area*v.scale*v.scale];
}
function rDetail(f,v,features){
  if(f.kind==='country'||(f.kind==='page'&&relationalFocus===f.id&&S.sel===f.id))return true;
  const [w,h,a]=rProjected(f,v);
  const country=features.get(f.country),parent=f.kind==='page'?features.get(f.region):country;
  const [, ,parentArea]=rProjected(parent,v);
  const dense=S.detail==='dense',sparse=S.detail==='sparse';
  // Fit is a cartographic world overview, not a mosaic of subregions.
  // Once zoomed, each polygon independently controls its detail threshold.
  if(relationalCamera.zoom<=1.12&&!dense)return false;
  if(f.kind==='region')return w>=25&&h>=20&&parentArea>=(dense?27000:sparse?130000:70000);
  return w>=15&&h>=13&&a>=200&&parentArea>=(dense?10500:sparse?65000:30000);
}
let rMeasure;
// Text wrapping uses complete words. Never turn a title into a few letters.
function rWrap(text,width,size,weight,family,maxLines=2,truncate=false){
  rMeasure.font=weight+' '+size+'px '+family;
  const measure=t=>rMeasure.measureText(t).width;
  const words=String(text||'').trim().split(/\s+/).filter(Boolean);
  if(!words.length||maxLines<1)return [];
  const lines=[];let line='';
  const shortened=()=>{
    if(!truncate)return null;
    const prefix=line.split(/\s+/).filter(Boolean);
    while(prefix.length&&measure(prefix.join(' ')+'…')>width)prefix.pop();
    if(prefix.length)return [...lines,prefix.join(' ')+'…'];
    if(!lines.length)return null;
    const tail=lines.pop().split(/\s+/).filter(Boolean);
    while(tail.length&&measure(tail.join(' ')+'…')>width)tail.pop();
    return tail.length?[...lines,tail.join(' ')+'…']:null;
  };
  for(const word of words){
    const next=line?line+' '+word:word;
    if(measure(next)<=width){line=next;continue;}
    if(lines.length===maxLines-1||!line)return shortened();
    lines.push(line);line='';
    if(measure(word)>width)return shortened();
    line=word;
  }
  if(line)lines.push(line);
  return lines;
}
const rLabelStops=new Set(['a','an','the','of','to','for','and','or','in','on','with','by','from','at','as','is','un','una','il','lo','la','le','gli','i','di','del','della','dei','delle','da','per','con','e','o','su','al','alla','nel','nella']);
function rTitleTokens(text){
  const words=String(text||'').trim().split(/\s+/).filter(Boolean);
  const tokens=[];let join=' ';
  for(const word of words){
    if(['·','•','/','|','—','–','-'].includes(word)&&tokens.length){join=' '+word+' ';continue;}
    tokens.push({word,join:tokens.length?join:''});join=' ';
  }
  return tokens;
}
function rMeaningfulWord(word){
  const letters=word.replace(/[^\p{L}\p{N}]/gu,'');
  if(!/\p{L}/u.test(letters)||rLabelStops.has(letters.toLowerCase()))return false;
  return letters.length>=3||(/^[A-Z]{2}$/.test(letters));
}
// Choose balanced line breaks for the actual available rectangle. Separators
// are retained inside lines but disappear at a line break, as in printed maps.
function rTitleLayout(tokens,width,maxLines,measure,shorten=false){
  if(!tokens.length||maxLines<1||width<=0)return null;
  const n=tokens.length;
  const fitPrefix=(end,ellipsis)=>{
    const memo=new Map();
    function solve(i,remaining){
      if(i===end)return {lines:[],cost:0};
      if(!remaining)return null;
      const key=i+':'+remaining;if(memo.has(key))return memo.get(key);
      let best=null, line='';
      for(let j=i;j<end;j++){
        line+=j===i?tokens[j].word:tokens[j].join+tokens[j].word;
        const text=line+(ellipsis&&j===end-1?'…':'');
        const used=measure(text);
        if(used>width)break;
        const rest=solve(j+1,remaining-1);if(!rest)continue;
        // Prefer fewer lines, then avoid a short orphan line.
        const cost=1.1+Math.pow(1-used/width,2)*.65+rest.cost;
        if(!best||cost<best.cost)best={lines:[text,...rest.lines],cost};
      }
      memo.set(key,best);return best;
    }
    return solve(0,maxLines);
  };
  const full=fitPrefix(n,false);
  if(full)return {lines:full.lines,complete:true,words:n,chars:tokens.map(t=>t.word).join(' ').length};
  if(!shorten)return null;
  // Only abbreviate at complete-word boundaries. A prefix made entirely of
  // articles/prepositions/numbers is not a map label. Hide it instead.
  for(let end=n-1;end>0;end--){
    const prefix=tokens.slice(0,end);
    if(!prefix.some(t=>rMeaningfulWord(t.word)))continue;
    const part=fitPrefix(end,true);
    if(part)return {lines:part.lines,complete:false,words:end,chars:prefix.map(t=>t.word).join(' ').length};
  }
  return null;
}
function rLabel(f,v,occupied){
  const p=v.position(f),{scale,left,top,w,h}=v;
  if(p.x<5||p.x>w-5||p.y<8||p.y>h-15)return null;
  const page=f.kind==='page'?byId[f.id]:null;
  const name=page?page.title:f.label;
  const tokens=rTitleTokens(name);if(!tokens.length)return null;
  const family='Inter, system-ui, sans-serif',weight=f.kind==='country'?'620':'570';
  const big=page&&f.rects.some(([rw,rh])=>rw*scale>=200&&rh*scale>=100);
  const minSize=11,maxSize=f.kind==='country'?22:f.kind==='region'?19:big?22:15;
  const stats=page?degree(f.id)+' links · '+citesOf(f.id).length+' citations':f.members.length+' pages';
  const tags=page?['domain','project'].map(dim=>page.classification?.[dim]?.[0]).filter(Boolean).map(tag=>tag.split('/').map(rTitle).join(' / ')):[];
  const date=page?.when&&page.when!=='Unknown'?page.when.split(' ')[0]:'';
  const overlaps=(a,b)=>a[0]<b[2]&&a[2]>b[0]&&a[1]<b[3]&&a[3]>b[1];
  const options=[];
  for(const [rw0,rh0] of f.rects){
    const rw=Math.min(rw0*scale-10,2*Math.min(p.x-8,w-p.x-8),big?520:300);
    const rh=Math.min(rh0*scale-10,2*Math.min(p.y-9,h-p.y-24));
    if(rw<20||rh<minSize*1.22)continue;
    // The font responds to available screen area; a tall narrow territory
    // can use four lines instead of shrinking everything to one line.
    const preferred=Math.min(maxSize,Math.floor(Math.sqrt(rw*rh)/5.7),
      Math.floor(rh/1.22));
    for(let size=Math.max(minSize,preferred);size>=minSize;size--){
      const maxLines=Math.min(4,Math.floor(rh/(size*1.22)));
      if(maxLines)options.push({rw,rh,size,maxLines});
    }
  }
  options.sort((a,b)=>b.size-a.size||b.rw*b.rh-a.rw*a.rh);
  const metrics=new Map();
  function measure(size,text){
    const key=size+'\0'+text;
    if(!metrics.has(key)){
      rMeasure.font=weight+' '+size+'px '+family;
      metrics.set(key,rMeasure.measureText(text).width);
    }
    return metrics.get(key);
  }
  function titleCandidate(option,shorten){
    const {rw,rh,size,maxLines}=option;
    const layout=rTitleLayout(tokens,rw,maxLines,t=>measure(size,t),shorten);
    if(!layout)return null;
    const titleWidth=Math.max(...layout.lines.map(t=>measure(size,t)));
    const titleHeight=layout.lines.length*size*1.22;
    const box=[p.x-titleWidth/2-3,p.y-titleHeight/2-3,p.x+titleWidth/2+3,p.y+titleHeight/2+3];
    if(titleHeight>rh||box[0]<5||box[1]<7||box[2]>w-5||box[3]>h-20||occupied.some(b=>overlaps(box,b)))return null;
    return {...option,...layout};
  }
  // Exhaust complete titles at all readable sizes/rectangles before even
  // considering an abbreviation. The largest readable full title wins.
  let choice=null;
  for(const option of options){
    choice=titleCandidate(option,false);
    if(choice)break;
  }
  if(!choice){
    // Try the smallest readable layouts first to maximize information; once
    // abbreviated, keep the same words at a larger size if they still fit.
    const fallback=[...options].sort((a,b)=>a.size-b.size||b.rw*b.rh-a.rw*a.rh);
    for(const option of fallback){
      const candidate=titleCandidate(option,true);
      if(!candidate)continue;
      if(!choice||candidate.words>choice.words||(candidate.words===choice.words&&
          (candidate.size>choice.size||(candidate.size===choice.size&&candidate.rw*candidate.rh>choice.rw*choice.rh))))choice=candidate;
      if(choice.complete)break;
    }
  }
  if(!choice)return null;
  const {rw,rh,size,lines}=choice,rows=[];
  const add=(line,fs,fw,cls,extra=0)=>{
    rMeasure.font=fw+' '+fs+'px '+family;
    rows.push({line,fs,cls,width:rMeasure.measureText(line).width,h:fs*1.22+extra});
  };
  for(const line of lines)add(line,size,weight,'relational-label r-label-'+f.kind);
  const titleCount=rows.length;
  const height=()=>rows.reduce((n,r)=>n+r.h,0);
  const addBlock=(text,fs,cls,maxLines=1,truncate=false)=>{
    if(!text)return;
    const wrap=rWrap(text,rw,fs,'400',family,maxLines,truncate);
    if(!wrap?.length||height()+wrap.length*fs*1.22+5>rh)return;
    for(const [i,line] of wrap.entries())add(line,fs,'400',cls,i===0?4:0);
  };
  const metaSize=Math.max(10,Math.min(12,Math.round(size*.66)));
  if(f.kind!=='country'||rw>80)addBlock(stats,metaSize,'relational-sub');
  if(page&&rw>=110&&rh>=55){
    const type=rTitle(page.type);
    addBlock([type,date&&'Updated '+date].filter(Boolean).join(' · '),metaSize,'relational-sub relational-page-meta',2);
  }
  if(page&&rw>=150&&rh>=82){
    for(const tag of tags)addBlock(tag,metaSize,'relational-sub relational-page-meta',2);
  }
  if(page&&rw>=205&&rh>=130&&rh-height()>28){
    const excerpt=rPagePreview(f.id)||page.desc||'';
    const maxLines=Math.max(0,Math.min(12,Math.floor((rh-height()-8)/15)));
    if(maxLines>=2)addBlock(excerpt,12,'relational-excerpt',maxLines,true);
  }
  function bounds(){
    const width=Math.max(...rows.map(r=>r.width)), h=height();
    return [p.x-width/2-3,p.y-h/2-3,p.x+width/2+3,p.y+h/2+3];
  }
  const fits=box=>height()<=rh&&box[0]>=5&&box[1]>=7&&box[2]<=w-5&&box[3]<=h-20&&!occupied.some(b=>overlaps(box,b));
  // Metadata is optional; the readable title has priority.
  while(rows.length>titleCount&&!fits(bounds()))rows.pop();
  const box=bounds();if(!fits(box))return null;
  const x=left+p.x/scale;let y=top+(p.y-height()/2)/scale;
  let html='<g data-r-label-id="'+esc(f.id)+'" data-r-title-complete="'+choice.complete+'" aria-label="'+esc(name)+'" clip-path="url(#r-clip-'+f.id+')"><defs><clipPath id="r-clip-'+f.id+'"><path d="'+f.path+'" clip-rule="evenodd"/></clipPath></defs>';
  for(const row of rows){
    const baseline=y+row.h/2/scale;
    html+='<text x="'+x+'" y="'+baseline+'" class="'+row.cls+'" font-size="'+row.fs/scale+'" stroke-width="'+1.4/scale+'">'+esc(row.line)+'</text>';
    y+=row.h/scale;
  }
  occupied.push(box);return html+'</g>';
}
function rArcs(svg,v,cache){
  const layer=svg.querySelector('#r-arcs');
  if(!relationalLinks||relationalCamera.zoom>=9){layer.innerHTML='';return 0;}
  const focus=cache.features.get(relationalHover||relationalFocus);
  const country=focus&&(focus.kind==='country'?focus.id:focus.country);
  const counts=new Map();
  for(const [a,b,k] of cache.edges||[]){
    if(k==='nav')continue;
    const x=cache.countryOf.get(a),y=cache.countryOf.get(b);
    if(!x||!y||x===y)continue;
    const pair=[x,y].sort(),id=pair.join('|');
    const old=counts.get(id);if(old)old.count++;else counts.set(id,{a:pair[0],b:pair[1],count:1});
  }
  let candidates=[...counts.values()].sort((a,b)=>b.count-a.count||a.a.localeCompare(b.a)||a.b.localeCompare(b.b));
  if(country)candidates=candidates.filter(e=>e.a===country||e.b===country).slice(0,5);
  else if(relationalCamera.zoom<=2)candidates=candidates.slice(0,4);else candidates=[];
  layer.innerHTML=candidates.map(({a,b,count})=>{
    const A=cache.features.get(a).anchor,B=cache.features.get(b).anchor,dx=B[0]-A[0],dy=B[1]-A[1];
    return '<path class="relational-arc'+(country?' focused':'')+'" d="M'+A.join(' ')+' Q'+((A[0]+B[0])/2-dy*.14)+' '+((A[1]+B[1])/2+dx*.14)+' '+B.join(' ')+'" stroke-width="'+Math.min(1.7,.65+Math.log2(count+1)*.18)+'"><title>'+esc(count+' explicit page links')+'</title></path>';
  }).join('');
  return candidates.length;
}
// Native SVG focus outlines follow a scaled rectangle. Paint the actual
// boundary over adjacent cells and coastlines, without intercepting clicks.
function rHighlight(svg){
  const layer=svg.querySelector('#r-highlight');
  const focused=svg.querySelector('.relational-feature:focus-visible');
  const current=relationalFocus&&svg.querySelector('[data-r-id="'+CSS.escape(relationalFocus)+'"]');
  const target=focused||current||svg.querySelector('.relational-page.selected');
  const path=target&&target.style.display!=='none'?target.getAttribute('d'):'';
  if(layer.firstElementChild.getAttribute('d')!==path){
    for(const rim of layer.children)rim.setAttribute('d',path);
  }
  layer.classList.toggle('keyboard',!!focused);
}
function refreshRelational(svg){
  const cache=relationalCache;if(!cache?.data)return;
  const v=rProjection(svg);if(!v)return;
  const {w,h,scale,left,top}=v,features=cache.features;
  svg.setAttribute('viewBox',[left,top,w/scale,h/scale].join(' '));
  svg.dataset.zoom=String(relationalCamera.zoom);
  const candidates=[],visibleRegions=new Set(),visibleCountries=new Set();
  for(const el of svg.querySelectorAll('.relational-feature')){
    const f=features.get(el.dataset.rId),show=rInside(f,v)&&rDetail(f,v,features);
    if(el.style.display!==(show?'':'none'))el.style.display=show?'':'none';
    if(show){candidates.push(f);if(f.kind==='page')visibleRegions.add(f.region);if(f.kind==='region')visibleCountries.add(f.country);}
  }
  rHighlight(svg);
  const occupied=[[0,0,Math.min(w*.45+15,235),58],[w-155,h-44,w,h],[0,h-39,285,h]];
  const drawer=document.querySelector('.atlas-inspector'),map=svg.getBoundingClientRect();
  if(drawer){const b=drawer.getBoundingClientRect();occupied.push([b.left-map.left,b.top-map.top,b.right-map.left,b.bottom-map.top],[0,h-82,285,h]);}
  const mini=document.getElementById('r-minimap'),miniView=document.getElementById('r-mini-view');
  mini?.classList.toggle('visible',relationalCamera.zoom>1.3&&!drawer);
  if(relationalCamera.zoom>1.3&&!drawer)occupied.push([w-142,0,w,101]);
  if(miniView)for(const [key,val] of Object.entries({x:left,y:top,width:w/scale,height:h/scale}))miniView.setAttribute(key,val);
  if(!rMeasure)rMeasure=document.createElement('canvas').getContext('2d');
  // Label the smallest visible meaningful level first; fall back to its parent
  // if no contained child label could be placed. No labels outside polygons.
  const rank={page:0,region:1,country:2},labeled=new Set(),html=[];
  for(const f of candidates.sort((a,b)=>rank[a.kind]-rank[b.kind]||Number(b.id===S.sel)-Number(a.id===S.sel)||b.area-a.area||a.id.localeCompare(b.id))){
    if(labeled.has(f.id))continue;
    const label=rLabel(f,v,occupied);
    if(label){html.push(label);if(f.kind==='page'){labeled.add(f.region);labeled.add(f.country);}else if(f.kind==='region')labeled.add(f.country);}
    if(html.length>=120)break;
  }
  svg.querySelector('#r-labels').innerHTML=html.join('');
  const arcs=rArcs(svg,v,cache),f=features.get(relationalFocus);
  document.getElementById('r-level').textContent=candidates.some(f=>f.kind==='page')?'PAGES / RELATIONAL':candidates.some(f=>f.kind==='region')?'REGIONS / RELATIONAL':'WORLD / RELATIONAL';
  document.getElementById('r-location').textContent=f?(f.kind==='page'?byId[f.id].title:f.label):'Whole wiki';
  document.getElementById('atlas-density').textContent=Math.round(relationalCamera.zoom*100)+'% · '+html.length+' labels · '+arcs+' visible links';
}
function bindRelationalAtlas(){
  relationalResize?.disconnect();
  const svg=document.getElementById('wiki-atlas');if(!svg||!relationalCache?.data)return;
  let frame=0,drag=null,blockClick=false;
  const redraw=()=>{if(!frame)frame=requestAnimationFrame(()=>{frame=0;if(svg.isConnected)refreshRelational(svg);});};
  relationalResize=new ResizeObserver(redraw);relationalResize.observe(svg);
  svg.addEventListener('relational:camera',redraw);
  svg.addEventListener('focusin',()=>rHighlight(svg));
  svg.addEventListener('focusout',()=>rHighlight(svg));
  const zoom=(factor,at)=>{
    const old=relationalCamera.zoom,next=Math.max(.85,Math.min(RELATIONAL_MAX_ZOOM,old*factor));
    if(at){relationalCamera.x=at.x+(relationalCamera.x-at.x)*old/next;relationalCamera.y=at.y+(relationalCamera.y-at.y)*old/next;}
    relationalCamera.zoom=next;redraw();
  };
  svg.addEventListener('wheel',e=>{
    e.preventDefault();const v=rProjection(svg),box=svg.getBoundingClientRect();if(!v)return;
    const d=e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?600:1);
    zoom(Math.exp(-Math.max(-180,Math.min(180,d))*.0028),{x:v.left+(e.clientX-box.left)/v.scale,y:v.top+(e.clientY-box.top)/v.scale});
  },{passive:false});
  const pointers=new Map();
  const gesture=()=>{const [a,b]=pointers.values();return b?{x:(a.x+b.x)/2,y:(a.y+b.y)/2,d:Math.hypot(a.x-b.x,a.y-b.y)}:a?{...a,d:0}:null;};
  svg.addEventListener('pointerdown',e=>{if(e.button!==0)return;if(!pointers.size)blockClick=false;pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});drag=gesture();});
  svg.addEventListener('pointermove',e=>{
    if(!pointers.has(e.pointerId)){
      const id=e.target.closest('[data-r-id]')?.dataset.rId||null;
      if(id!==relationalHover){relationalHover=id;redraw();}return;
    }
    pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});const next=gesture();
    const dx=next.x-drag.x,dy=next.y-drag.y;if(!blockClick&&pointers.size===1&&Math.hypot(dx,dy)<4)return;
    blockClick=true;if(!svg.hasPointerCapture(e.pointerId))svg.setPointerCapture(e.pointerId);svg.classList.add('panning');
    const v=rProjection(svg);relationalCamera.x-=dx/v.scale;relationalCamera.y-=dy/v.scale;
    if(drag.d&&next.d){const box=svg.getBoundingClientRect();zoom(next.d/drag.d,{x:v.left+(next.x-box.left)/v.scale,y:v.top+(next.y-box.top)/v.scale});}
    drag=next;redraw();
  });
  const end=e=>{pointers.delete(e.pointerId);drag=gesture();if(!drag)svg.classList.remove('panning');};
  svg.addEventListener('pointerup',end);svg.addEventListener('pointercancel',end);
  svg.addEventListener('pointerleave',e=>{relationalHover=null;if(!svg.hasPointerCapture(e.pointerId))end(e);redraw();});
  svg.addEventListener('click',e=>{if(blockClick){e.stopPropagation();blockClick=false;}},true);
  svg.addEventListener('keydown',e=>{
    if((e.key==='Enter'||e.key===' ')&&e.target.dataset.rId){e.preventDefault();relationalPick(e.target.dataset.rId);return;}
    const direction={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key];
    if(direction){e.preventDefault();const s=rProjection(svg).scale;relationalCamera.x+=direction[0]*70/s;relationalCamera.y+=direction[1]*70/s;redraw();}
    if(['+','=','-','Home'].includes(e.key)){e.preventDefault();if(e.key==='Home')rReset();else zoom(e.key==='-'?1/1.5:1.5);redraw();}
  });
  const mini=document.querySelector('#r-minimap svg');mini?.addEventListener('click',e=>{
    const box=mini.getBoundingClientRect(),s=Math.min(box.width/1000,box.height/600);
    relationalCamera.x=(e.clientX-box.left-(box.width-1000*s)/2)/s;
    relationalCamera.y=(e.clientY-box.top-(box.height-600*s)/2)/s;redraw();
  });
  refreshRelational(svg);
}
