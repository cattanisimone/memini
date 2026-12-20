"""Relational Atlas: graph-derived continents and exact nested clipped polygons.

Classification sets countries; link and embedding co-membership set geography.
Colour is intentionally absent from geometry. No network or native gvmap subprocess.
"""
from __future__ import annotations

from collections import Counter, defaultdict, OrderedDict
from hashlib import sha256
from heapq import heappop, heappush
from math import ceil, cos, sin, sqrt, pi
import json
from typing import NamedTuple
from urllib.parse import parse_qs
import re

MAX_PAGES = 5000
DIM = re.compile(r'(?:@context|@type|[a-z0-9][a-z0-9-]{0,47})\Z')
MODES = {'none', 'community', 'topic', 'classification'}


def options(query):
    if len(query) > 1600:
        raise ValueError('Invalid map options')
    p = parse_qs(query, keep_blank_values=True, max_num_fields=5, strict_parsing=True)
    if set(p) != {'revision', 'group', 'dims', 'depth', 'size'} or any(len(v) != 1 for v in p.values()):
        raise ValueError('Invalid map options')
    rev, mode, dims, depth, metric = (p[k][0] for k in ('revision','group','dims','depth','size'))
    dims = tuple(sorted(set(filter(None,dims.split(',')))))
    if (not re.fullmatch(r'[a-f0-9]{40}', rev) or mode not in MODES or depth not in '123456' or len(depth) != 1
            or metric not in {'uniform','links','cites','relevance'} or len(dims)>12 or not all(DIM.fullmatch(d) for d in dims)
            or (mode=='classification' and not dims)):
        raise ValueError('Invalid map options')
    return rev, mode, dims, int(depth), metric


def stable(*parts):
    return sha256(json.dumps(parts, sort_keys=True, ensure_ascii=True).encode()).hexdigest()[:20]


def title(tag):
    return ' / '.join(s.replace('-', ' ').title() for s in tag.split('/')) if tag else 'Unclassified'


def tag(n, dim, depth=6):
    if dim == '@context': return n.get('ctx') or ''
    if dim == '@type': return n.get('type') or ''
    values = (n.get('classification') or {}).get(dim) or []
    return '/'.join(values[0].split('/')[:depth]) if values else ''


def page_weights(graph, pages, metric):
    """Damped importance proxy, keeping even isolated pages visible."""
    links, cites, incoming = Counter(), Counter(), Counter()
    for a,b,k in graph['edges']:
        if k in {'links','depends_on'} and a in pages and b in pages:
            links.update([a,b]); incoming[b]+=1
        elif k=='cites':
            cites[a]+=1
            if b in pages: incoming[b]+=1
    if metric=='uniform': return {p:1.0 for p in pages}
    if metric=='links': return {p:1+sqrt(links[p]) for p in pages}
    if metric=='cites': return {p:1+sqrt(cites[p]) for p in pages}
    # Explicit graph signal, not an LLM judgment of the page's importance.
    return {p:1+sqrt(cites[p])+.75*sqrt(incoming[p])+.35*sqrt(links[p]) for p in pages}


def prepare(graph, mode, dims, depth, metric):
    pages = {n['id']:n for n in graph['nodes'] if n['kind'] in {'page','hub'}}
    if not pages or len(pages)>MAX_PAGES: raise ValueError('Unsupported page count')
    paths = {n['path']:n['id'] for n in pages.values()}
    affinity = (graph.get('affinity') or graph.get('topics') or {}).get('groups',[])
    communities = (graph.get('communities') or {}).get('groups',[])
    def lookup(groups):
        return {paths[p]:g for g in groups for p in g['members'] if p in paths}
    by_aff, by_com = lookup(affinity), lookup(communities)
    weight = page_weights(graph, pages, metric)
    project_count=Counter(tag(n,'project') for n in pages.values())
    domain_count=Counter(tag(n,'domain',2) for n in pages.values())
    countries={}; country_of={}
    for pid,n in sorted(pages.items()):
        def from_group(g, kind):
            if g: return (kind,g['id']),g['label']
            # Context describes ownership. It is not evidence that pages belong together.
            return ('unassigned',pid), n.get('title') or 'Unclassified'
        if mode=='classification':
            values=tuple(tag(n,d,depth) for d in dims)
            key=('classification',dims,values); label=' · '.join(map(title,values))
        elif mode=='topic': key,label=from_group(by_aff.get(pid),'affinity')
        elif mode=='community': key,label=from_group(by_com.get(pid),'community')
        else:
            p,d=tag(n,'project'),tag(n,'domain',2)
            if p and project_count[p]>=3: key,label=('project',p),title(p)
            elif d and domain_count[d]>=3: key,label=('domain',d),title(d)
            elif pid in by_aff: key,label=from_group(by_aff[pid],'affinity')
            elif pid in by_com: key,label=from_group(by_com[pid],'community')
            elif d: key,label=('domain',d),title(d)
            elif p: key,label=('project',p),title(p)
            else: key,label=from_group(None,'unassigned')
        cid='country-'+stable(key)
        c=countries.setdefault(cid,{'id':cid,'label':label,'key':key,'members':[],'weight':0.0})
        c['members'].append(pid);c['weight']+=weight[pid];country_of[pid]=cid
    # Subgroups derive from the next classification level, independent labels or actual graph communities.
    regions={}; region_of={}
    for cid,c in sorted(countries.items()):
        for pid in c['members']:
            n=pages[pid]; next_tags=[]
            if mode=='classification':
                for d in dims:
                    current,full=tag(n,d,depth),tag(n,d,depth+1)
                    if full and full!=current: next_tags.append(full)
            if next_tags: key,label=('subtag',tuple(next_tags)),' · '.join(title(t.split('/')[-1]) for t in next_tags)
            elif c['key'][0]=='project' and tag(n,'domain',2): key,label=('domain',tag(n,'domain',2)),title(tag(n,'domain',2))
            elif pid in by_com and c['key'][0]!='community': key,label=('community',by_com[pid]['id']),by_com[pid]['label']
            elif pid in by_aff and c['key'][0]!='affinity': key,label=('affinity',by_aff[pid]['id']),by_aff[pid]['label']
            else: key,label=('type',n.get('type','other')),title(n.get('type','other'))
            rid='region-'+stable(cid,key)
            r=regions.setdefault(rid,{'id':rid,'country':cid,'label':label,'members':[],'weight':0.0})
            r['members'].append(pid);r['weight']+=weight[pid];region_of[pid]=rid
    return pages, countries, regions, country_of, region_of, weight, affinity


def neighbor_pairs(graph, pages):
    paths = {n['path']: pid for pid, n in pages.items() if n['kind'] == 'page'}
    snapshot = graph.get('affinity') or graph.get('topics') or {}
    return [(paths[a], paths[b], weight) for a, b, weight in snapshot.get('neighbors', [])
            if a in paths and b in paths and a != b]


def relations(graph, countries, country_of, affinity, pairs=()):
    import networkx as nx
    g=nx.Graph();g.add_nodes_from(sorted(countries))
    scores=Counter(); explicit=Counter()
    for a,b,k in graph['edges']:
        x,y=country_of.get(a),country_of.get(b)
        if k!='nav' and x and y and x!=y:
            pair=tuple(sorted((x,y))); scores[pair]+=1;explicit[pair]+=1
    # A standalone page may join one unambiguous semantic neighborhood.
    # Do not let a weak bridge join unrelated continents or turn into an arc.
    linked = {cid for edge in explicit for cid in edge}
    standalone = {cid for cid, c in countries.items() if c['key'][0] == 'unassigned'}
    targets = defaultdict(set)
    for a, b, _ in pairs:
        x, y = country_of[a], country_of[b]
        if x in standalone:
            targets[x].add(y)
        if y in standalone:
            targets[y].add(x)
    for x, options in targets.items():
        if x in linked or len(options) != 1:
            continue
        y = next(iter(options))
        if y not in standalone or (x < y and y not in linked and targets[y] == {x}):
            scores[tuple(sorted((x, y)))] += 1
    by_path={n['path']:n['id'] for n in graph['nodes'] if n['id'] in country_of}
    for cluster in affinity:
        cnt=Counter(country_of[by_path[p]] for p in cluster['members'] if p in by_path)
        items=sorted(cnt.items())
        for i,(a,n) in enumerate(items):
            for b,m in items[i+1:]: scores[a,b]+=2*min(n,m)/sqrt(max(1,sum(cnt.values())))
    for (a,b),v in sorted(scores.items()):
        g.add_edge(a,b,weight=v/sqrt(len(countries[a]['members'])*len(countries[b]['members'])))
    return g,explicit


def continents(g,countries):
    import networkx as nx
    groups=[]
    for component in nx.connected_components(g):
        sub=g.subgraph(component)
        if len(sub)>12 and sub.number_of_edges():
            groups.extend(nx.community.greedy_modularity_communities(sub,weight='weight',resolution=.8))
        else: groups.append(component)
    result=[]
    for ids in groups:
        ids=sorted(ids); result.append({'id':'land-'+stable(ids),'ids':ids,'weight':sum(countries[i]['weight'] for i in ids)})
    return sorted(result,key=lambda c:(-c['weight'],c['id']))


def nearby_lands(lands, country_of, pages, pairs):
    """Pack mutual favorites together while leaving their coastlines separate."""
    land_of = {cid: land["id"] for land in lands for cid in land["ids"]}
    votes = defaultdict(Counter)
    for a, b, weight in pairs:
        x, y = land_of[country_of[a]], land_of[country_of[b]]
        if x == y or not pages[a].get("ctx") or pages[a]["ctx"] != pages[b].get("ctx"):
            continue
        left, right = (n.get("classification", {}) for n in (pages[a], pages[b]))
        common = set(left.get("domain", ())) & set(right.get("domain", ()))
        if not (any("/" in t for t in common)
                or set(left.get("project", ())) & set(right.get("project", ()))):
            continue
        votes[x][y] += weight
        votes[y][x] += weight
    preferred = {}
    for x, neighbors in votes.items():
        best = neighbors.most_common(2)
        if len(best) == 1 or best[0][1] > best[1][1] * 1.1:
            preferred[x] = best[0][0]
    remaining = {land["id"]:land for land in lands}
    ordered = []
    for land in lands:
        x = land["id"]
        if x not in remaining:
            continue
        ordered.append(remaining.pop(x))
        y = preferred.get(x)
        if y in remaining and preferred.get(y) == x:
            ordered.append(remaining.pop(y))
    return ordered


def territory_matches(pages, country_of, land, vectors):
    """Reciprocal, distinctive matches between whole territories in one context."""
    import numpy as np

    buckets = defaultdict(lambda: defaultdict(list))
    for pid, page in sorted(pages.items()):
        if page["kind"] != "page" or not page.get("ctx"):
            continue
        vector = vectors.get(page["path"])
        if vector is not None:
            buckets[page["ctx"]][country_of[pid]].append(vector)
    for groups in buckets.values():
        ids, means = [], []
        for cid, values in sorted(groups.items()):
            mean = np.mean(values, axis=0)
            norm = np.linalg.norm(mean)
            if np.isfinite(norm) and norm > 0:
                ids.append(cid)
                means.append(mean / norm)
        if len(ids) < 2:
            continue
        matrix = np.asarray(means)
        owners = np.asarray([land[c] for c in ids])
        # Two bounded passes avoid a quadratic allocation at the page limit.
        # Subtract both local baselines so a generic territory cannot win merely
        # by being similar to everything else.
        def blocks():
            for pos in range(0, len(ids), 128):
                block = matrix[pos:pos+128]
                scores = (block @ matrix.T).round(6)
                scores[owners[pos:pos+128, None] == owners[None, :]] = -np.inf
                yield pos, scores

        baseline = np.zeros(len(ids))
        for pos, scores in blocks():
            k = min(5, len(ids))
            top = np.partition(scores, -k, axis=1)[:, -k:]
            finite = np.isfinite(top)
            baseline[pos:pos+len(scores)] = np.where(finite, top, 0).sum(axis=1) / finite.sum(axis=1).clip(1)
        best = {}
        for pos, scores in blocks():
            adjusted = 2*scores - baseline[pos:pos+len(scores), None] - baseline
            for i, row in enumerate(adjusted):
                j = int(row.argmax())
                if (scores[i, j] >= .85 and row[j] > .015 and
                        np.count_nonzero(row >= row[j] - 1e-6) == 1):
                    best[pos+i] = j
        for i, j in best.items():
            if i < j and best.get(j) == i:
                yield ids[i], ids[j]


def island_ties(data, pages, country_of, pairs, domains=None, vectors=None):
    """Keep provenance at territory level. No inferred relation becomes a Wiki arc."""
    land = {cid: row["id"] for row in data["lands"] for cid in row["members"]}
    countries = {c["id"]: c for c in data["countries"]}
    weights = Counter()
    def add(a, b, weight, reason, detail=""):
        if land[a] != land[b]:
            x, y = sorted((a, b))
            weights[x, y, reason, detail] += weight

    for a, b, count in data["arcs"]:
        add(a, b, 4 * sqrt(count), "wiki", count)
    for a, b, similarity in sorted(pairs):
        if pages[a].get("ctx") and pages[a]["ctx"] == pages[b].get("ctx"):
            add(country_of[a], country_of[b], similarity, "pages")

    if vectors:
        for a, b in set(territory_matches(pages, country_of, land, vectors)):
            add(a, b, 1.5, "content")

    tags = defaultdict(Counter)
    roots = defaultdict(Counter)
    families = defaultdict(set)
    for pid, page in sorted(pages.items()):
        if page["kind"] != "page" or not page.get("ctx"):
            continue
        cid, ctx = country_of[pid], page["ctx"]
        classification = page.get("classification") or {}
        for dim in ("project", "domain"):
            for value in sorted(set(classification.get(dim) or ())):
                if dim == "project" or "/" in value:
                    tags[ctx, dim, value][cid] += 1
        # Use the actual grouping key. A project with hundreds of secondary
        # tags should not pull every island towards itself.
        root = (domains or {}).get(cid)
        if root:
            roots[ctx, root][cid] += 1
            families[ctx, land[cid]].add(root)
    for (_, dim, value), counts in tags.items():
        if not 2 <= len(counts) <= 12:
            continue
        ids = sorted(counts)
        for i, a in enumerate(ids):
            for b in ids[i+1:]:
                support = counts[a] * counts[b]
                population = len(countries[a]["members"]) * len(countries[b]["members"])
                add(a, b, .5 * sqrt(support / population) / (len(ids)-1),
                    "project" if dim == "project" else "subdomain", value)
    for (ctx, root), counts in roots.items():
        # One representative per island. Ignore ubiquitous domains and
        # incidental one-page tags inside a mixed island with alternatives.
        representatives = {}
        for cid in sorted(counts, key=lambda x: (-counts[x], x)):
            representatives.setdefault(land[cid], cid)
        n = len(representatives)
        if not 2 <= n <= 8:
            continue
        ids = [cid for key, cid in sorted(representatives.items())
               if n == 2 or counts[cid] >= 2 or len(families[ctx, key]) == 1]
        for i, a in enumerate(ids):
            for b in ids[i+1:]:
                add(a, b, .65/(n-1), "domain", root)

    # Resolve each island's strongest available evidence first. A weak
    # satellite can still attach to a well connected mainland.
    priorities = {"wiki": 4, "pages": 3, "content": 2, "project": 2, "subdomain": 1, "domain": 1}
    strongest = Counter()
    for a, b, reason, _ in weights:
        for cid in (a, b):
            strongest[land[cid]] = max(strongest[land[cid]], priorities[reason])
    ties = defaultdict(list)
    for (a, b, reason, detail), weight in sorted(weights.items()):
        rank = priorities[reason]
        if rank < min(strongest[land[a]], strongest[land[b]]):
            continue
        for x, y in ((a, b), (b, a)):
            ties[land[x]].append(IslandTie(land[y], weight, countries[x]["anchor"],
                                          countries[y]["anchor"], rank, x, y, reason, detail))
    return ties


class IslandTie(NamedTuple):
    peer: str
    weight: float
    source: list
    destination: list
    rank: int
    here: str
    there: str
    reason: str
    detail: str | int


def island_reasons(lands, ties, pages, country_of, vectors):
    """Send only public territory IDs and a short explanation for each peer."""
    of = {c: row["id"] for row in lands for c in row["members"]}
    available, regular = set(), set()
    for pid, page in pages.items():
        if page["kind"] == "page":
            key = of[country_of[pid]]
            regular.add(key)
            if page["path"] in vectors:
                available.add(key)
    result = {}
    for row in lands:
        key = row["id"]
        nearby = {}
        for tie in sorted(ties.get(key, ()), key=lambda t: (-t.rank, -t.weight, t.here, t.there)):
            nearby.setdefault(tie.peer, {"from": tie.here, "to": tie.there,
                                        "reason": tie.reason, "detail": tie.detail})
            if len(nearby) == 6:
                break
        if nearby:
            result[key] = {"peers": list(nearby.values())}
        else:
            result[key] = {"unmatched": "index" if key not in regular else
                           "weak" if key in available else "unavailable"}
    return result


def island_layout(lands, ties, used=None):
    """Place rigid islands on a collision grid. Return only fit and translations."""
    import numpy as np
    from shapely import contains_xy
    from shapely.geometry import Polygon

    if not ties:
        return None
    # Outward rounding gives a conservative envelope, including warped coasts.
    # The occupancy grid is independent of page coordinates and display zoom.
    coastlines = {row["id"]: row for row in lands}
    bounds = {k: row["bounds"] for k, row in coastlines.items()}
    sizes = {k: (x1-x0, y1-y0) for k, (x0, y0, x1, y1) in bounds.items()}
    step = max(4., sqrt(sum(w*h for w, h in sizes.values()) / 32000))
    cells = {k: (ceil(w/step)+2, ceil(h/step)+2) for k, (w, h) in sizes.items()}
    area = sum(w*h for w, h in cells.values())
    height = max(ceil(sqrt(area * 1.95 * .6)), max(h for w, h in cells.values()) + 6)
    width = max(ceil(height / .6), max(w for w, h in cells.values()) + 6)
    occupied = np.zeros((height, width), dtype=bool)
    placed = {}
    anchors = {k for k, (w,h) in cells.items() if k in ties and w*h > area*.08}
    # Leave a channel for smaller islands with ties to multiple large ones.
    # Keep the original reading direction for independent large anchors.
    if anchors:
        ax = (min(bounds[k][0] for k in anchors) + max(bounds[k][2] for k in anchors))/2
        ay = (min(bounds[k][1] for k in anchors) + max(bounds[k][3] for k in anchors))/2
    # Reserve room for large anchors, then follow the strongest aggregate
    # connection to the placed set. Ties use stable identities, not input order.
    queue, support, priority = [], Counter(), Counter()
    def enqueue(k):
        w, h = cells[k]
        heappush(queue, (k not in anchors, -priority[k], -support[k], k not in ties, -w*h, k))

    for key in cells:
        enqueue(key)
    while queue:
        key = heappop(queue)[-1]
        if key in placed:
            continue
        w, h = cells[key]
        while True:
            # A summed-area table tests every possible top-left corner at once.
            sums = np.pad(occupied, ((1, 0), (1, 0))).cumsum(0, dtype=np.int32).cumsum(1, dtype=np.int32)
            free = (sums[h:, w:] - sums[h:, :-w] == sums[:-h, w:] - sums[:-h, :-w])
            if free.any():
                break
            # Fragmentation or a very long coastline may need a wider ocean.
            dy, dx = max(1, height//8), max(1, width//8)
            occupied = np.pad(occupied, ((dy, dy), (dx, dx)))
            height, width = occupied.shape

        # World coordinates are relative to the center so growing the grid
        # leaves all existing placements unchanged. The score is separable.
        xs = (np.arange(width-w+1) + (w-width)/2) * step
        ys = (np.arange(height-h+1) + (h-height)/2) * step
        def clearance(margin):
            padded = np.pad(sums, margin, mode="edge")
            a, b = h+2*margin, w+2*margin
            return padded[a:, b:] - padded[a:, :-b] == padded[:-a, b:] - padded[:-a, :-b]

        sx, sy = (.6*xs)**2, ys**2
        left, top, right, bottom = bounds[key]
        cx, cy = (left+right)/2, (top+bottom)/2
        total = support[key]
        if total:
            # Weighted least squares places bridges between their neighbors.
            # Multiple countries on a single island can vote for different coasts.
            tx = ty = 0.
            for tie in ties[key]:
                peer, weight, (x, y), (px, py) = tie[:4]
                if peer in placed and tie.rank == priority[key]:
                    if used is not None:
                        used[key].append(tie)
                        used[peer].append(tie._replace(peer=key, here=tie.there, there=tie.here,
                                                      source=tie.destination, destination=tie.source))
                    ox, oy = placed[peer]
                    tx += weight * (px+ox-x+cx)
                    ty += weight * (py+oy-y+cy)
            sx = .01*sx + (xs-tx/total)**2
            sy = .01*sy + (ys-ty/total)**2
        elif key in anchors:
            sx, sy = (xs-1.5*(cx-ax))**2, (ys-1.5*(cy-ay))**2
        elif key in ties:
            # Start disconnected families in open water. Reserve a channel
            # before filling the closest slots with their related islands.
            for margin in (15, 9, 4):
                open_sea = clearance(margin)
                if open_sea.any():
                    free = open_sea
                    break
        elif placed:
            # Keep unrelated groups across a wider channel where possible.
            open_sea = clearance(9)
            if open_sea.any():
                free = open_sea
            # Bias disconnected groups toward different parts of the rim
            # instead of implying a bridge through the middle of the map.
            angle = int(stable(key, "ocean")[:8], 16) / 2**32 * 2*pi
            sx = (xs - .38*width*step*cos(angle))**2
            sy = (ys - .38*height*step*sin(angle))**2
        score = sy[:, None] + sx
        score[~free] = np.inf
        row, col = np.unravel_index(score.argmin(), score.shape)
        placed[key] = (float(xs[col]-cx), float(ys[row]-cy))
        target = occupied[row:row+h, col:col+w]
        if min(w,h) < 10:
            target[:] = True
        else:
            # Release empty corners around larger islands. Buffer by more
            # than a cell diagonal so the conservative collision test holds.
            gx = cx + (np.arange(w) - (w-1)/2)*step
            gy = cy + (np.arange(h) - (h-1)/2)*step
            for rings in coastlines[key]["polygons"]:
                polygon = Polygon(rings[0], rings[1:]).buffer(2*step)
                target |= contains_xy(polygon, gx, gy[:, None])
        for tie in ties.get(key, ()):
            other = tie.peer
            if other not in placed and tie.rank >= priority[other]:
                if tie.rank > priority[other]:
                    priority[other], support[other] = tie.rank, 0.
                support[other] += tie.weight
                enqueue(other)

    # One common scale keeps the relative areas and every internal border.
    x0 = min(bounds[k][0]+x for k, (x, y) in placed.items())
    y0 = min(bounds[k][1]+y for k, (x, y) in placed.items())
    x1 = max(bounds[k][2]+x for k, (x, y) in placed.items())
    y1 = max(bounds[k][3]+y for k, (x, y) in placed.items())
    scale = min(956/(x1-x0), 560/(y1-y0))
    return {"scale": scale, "offsets": {
        k: [500 + (x-(x0+x1)/2)*scale, 300 + (y-(y0+y1)/2)*scale]
        for k, (x, y) in placed.items()}}


def boxes(items, rect, first=True):
    if len(items)==1: return [(items[0],rect)]
    x,y,w,h=rect; total=sum(t['weight'] for t in items); left=0; cut=0
    while cut<len(items)-1 and (cut==0 or abs(left+items[cut]['weight']-total/2)<abs(left-total/2)):
        left+=items[cut]['weight'];cut+=1
    f=max(.035,min(.965,left/total))
    vertical = (first and len(items)>2 and items[0]['weight']/total>.44) or h>w
    if first and vertical and len(items)>2: f=min(f,.73)
    if vertical: a,b=(x,y,w,h*f),(x,y+h*f,w,h*(1-f))
    else: a,b=(x,y,w*f,h),(x+w*f,y,w*(1-f),h)
    return boxes(items[:cut],a,False)+boxes(items[cut:],b,False)


def coast(rect,key):
    from shapely.geometry import Polygon
    x,y,w,h=rect; pad=min(18,w*.08,h*.08); rx=max(.001,(w-2*pad)/2);ry=max(.001,(h-2*pad)/2)
    seed=int(stable(key)[:8],16)/2**32*2*pi
    pts=[]
    for i in range(128):
        t=2*pi*i/128
        r=.91+.065*sin(3*t+seed)+.045*cos(5*t-seed)+.018*sin(13*t+seed)+.008*cos(31*t-seed)
        pts.append((x+w/2+rx*r*cos(t),y+h/2+ry*r*sin(t)))
    return Polygon(pts)


def sites(items, shape, graph=None, previous=None):
    """Stable seeds from IDs, then bounded attraction by actual relations."""
    import networkx as nx
    from shapely.geometry import Point
    ids=[i['id'] for i in items]; x0,y0,x1,y1=shape.bounds; center=shape.representative_point()
    if len(ids)==1: return [(center.x,center.y)]
    if graph is None or not graph.number_of_edges():
        import numpy as np
        from shapely import contains_xy
        rng=np.random.default_rng(int(stable(ids[0], 'sites')[:16],16))
        pool=[]; needed=max(256,len(ids)*10)
        for _ in range(12):
            candidates=rng.uniform([x0,y0],[x1,y1],size=(needed*2,2))
            pool.extend(candidates[contains_xy(shape,candidates[:,0],candidates[:,1])].tolist())
            if len(pool)>=needed:break
        if len(pool)>=len(ids):
            samples=np.array(pool[:needed]); best=np.full(len(samples),np.inf)
            chosen=[]; p=np.array([center.x,center.y])
            for i in range(len(ids)):
                chosen.append(tuple(map(float,p)))
                best=np.minimum(best,((samples-p)**2).sum(axis=1))
                p=samples[int(best.argmax())]
            return chosen
    positions={}
    for i in ids:
        angle=int(stable(i)[:10],16)/16**10*2*pi
        radius=.25+.65*int(stable('r',i)[:8],16)/2**32
        positions[i]=(radius*cos(angle),radius*sin(angle))
    if graph is not None and graph.number_of_edges():
        if len(ids)<500:
            positions=nx.spring_layout(graph.subgraph(ids),pos=positions,seed=42,iterations=65,weight='weight',scale=1)
        else:
            # Bounded sparse smoothing avoids a quadratic force simulation.
            local = graph.subgraph(ids)
            for _ in range(3):
                updated = positions.copy()
                for i in ids:
                    neighbors = local[i]
                    if neighbors:
                        total = sum(e.get('weight', 1) for e in neighbors.values())
                        updated[i] = tuple(.6 * positions[i][axis] + .4 * sum(
                            positions[j][axis] * e.get('weight', 1) for j, e in neighbors.items()) / total
                            for axis in (0, 1))
                positions = updated
    result=[]
    for i in ids:
        p=positions[i]; target=Point(center.x+float(p[0])*(x1-x0)*.44,center.y+float(p[1])*(y1-y0)*.44)
        if previous and i in previous:
            old=Point(*previous[i]); target=Point(.7*old.x+.3*target.x,.7*old.y+.3*target.y) if shape.contains(old) else target
        for _ in range(20):
            if shape.contains(target) and all(target.distance(Point(*q))>1e-8 for q in result): break
            target=Point((target.x+center.x)/2+1e-8*(len(result)+1),(target.y+center.y)/2)
        result.append((target.x,target.y))
    return result


def halfplane(poly,ax,ay,c):
    out=[]
    for a,b in zip(poly,poly[1:]+poly[:1]):
        fa=ax*a[0]+ay*a[1]-c;fb=ax*b[0]+ay*b[1]-c
        if fa<=0: out.append(a)
        if (fa<0<fb) or (fb<0<fa):
            t=fa/(fa-fb);out.append((a[0]+t*(b[0]-a[0]),a[1]+t*(b[1]-a[1])))
    return out


def balanced_cells(items, shape, points):
    """Area-proportional spatial cuts for large or ill-conditioned diagrams.

    Shared cuts are determined by the spatial ordering of the original sites.
    No unweighted fallback; even small pages retain their target share.
    """
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    out = [None] * len(items)

    def recurse(indices, parent):
        if len(indices)==1:
            out[indices[0]]=parent; return
        x0,y0,x1,y1=parent.bounds
        # Split along the longer axis, with a small deterministic diagonal tilt.
        tilt=.18 if len(indices)%2 else -.18
        ax,ay=(1,tilt) if x1-x0>=y1-y0 else (tilt,1)
        ordered=sorted(indices,key=lambda i:(ax*points[i][0]+ay*points[i][1],items[i]['id']))
        total=sum(items[i]['weight'] for i in ordered)
        left=0.; cut=1
        for i in range(1,len(ordered)):
            left+=items[ordered[i-1]]['weight']; cut=i
            if i==len(ordered)-1 or abs(left-total/2)<=abs(left+items[ordered[i]]['weight']-total/2):break
        fraction=left/total
        corners=[(x0,y0),(x1,y0),(x1,y1),(x0,y1)]
        projections=[ax*x+ay*y for x,y in corners]
        lo,hi=min(projections),max(projections)
        target=parent.area*fraction
        for _ in range(32):
            mid=(lo+hi)/2
            clipped=halfplane(corners,ax,ay,mid)
            if len(clipped)<3: lo=mid; continue
            area=parent.intersection(Polygon(clipped)).area
            if area<target:lo=mid
            else:hi=mid
        # Derive the complementary side from the same boundary.
        clipped=halfplane(corners,ax,ay,(lo+hi)/2)
        a=unary_union(polys(parent.intersection(Polygon(clipped))))
        b=unary_union(polys(parent.difference(a)))
        if a.is_empty or b.is_empty or min(a.area,b.area)<=1e-9:
            raise ValueError('Degenerate weighted cut')
        recurse(ordered[:cut],a);recurse(ordered[cut:],b)
    recurse(list(range(len(items))),shape)
    return out


def cells(items, shape, graph=None, previous=None):
    """Weighted power cells, with an area-preserving spatial fallback."""
    from shapely.geometry import Polygon
    if len(items)==1: return [shape]
    points=sites(items,shape,graph,previous); x0,y0,x1,y1=shape.bounds
    target=[shape.area*i['weight']/sum(t['weight'] for t in items) for i in items]
    if len(items)>48:
        return balanced_cells(items,shape,points)
    power=[0.0]*len(items); span=max(x1-x0,y1-y0,1); best=None; best_error=float('inf')
    for iteration in range(32):
        result=[]
        for i,(x,y) in enumerate(points):
            poly=[(x0,y0),(x1,y0),(x1,y1),(x0,y1)]
            for j,(u,v) in enumerate(points):
                if i==j: continue
                poly=halfplane(poly,2*(u-x),2*(v-y),u*u+v*v-x*x-y*y+power[i]-power[j])
                if len(poly)<3: break
            result.append(Polygon(poly).intersection(shape) if len(poly)>=3 else Polygon())
        error=sum(abs(p.area-t) for p,t in zip(result,target))/shape.area
        good=all(p.area>1e-9 and .70<=p.area/t<=1.30 for p,t in zip(result,target))
        if good and error<best_error: best,best_error=result,error
        if error<.055 and good:return result
        step=.12*span*span/shape.area/(1+iteration*.07)
        for i,p in enumerate(result): power[i]+=step*(target[i]-p.area)
    if best is not None:return best
    return balanced_cells(items,shape,points)


def polys(shape):
    if shape.geom_type=='Polygon': return [shape] if shape.area>1e-9 else []
    if hasattr(shape,'geoms'): return [p for child in shape.geoms for p in polys(child)]
    return []


def organic_ring(ring):
    """Warp the same world coordinates everywhere, with shared-edge grid cuts."""
    from math import floor
    coords=list(ring.coords);out=[]
    def warped(x,y):
        return (x+3.8*sin(y/31)+1.25*sin((x+y)/14),y+3.4*sin(x/34)+1.1*sin((x-y)/17))
    for (x,y),(u,v) in zip(coords,coords[1:]):
        cuts={0.0}
        for a,b in ((x,u),(y,v)):
            if abs(a-b)>1e-8:
                for z in range(floor(min(a,b)/7)*7+7,int(max(a,b))+1,7):
                    t=(z-a)/(b-a)
                    if 1e-8<t<1-1e-8:cuts.add(round(t,12))
        for t in sorted(cuts):out.append(warped(x+(u-x)*t,y+(v-y)*t))
    return out+[out[0]]


def feature(item,shape):
    from shapely import maximum_inscribed_circle, make_valid, set_precision
    from shapely.geometry import box, Polygon
    from shapely.ops import unary_union
    shape=unary_union([make_valid(Polygon(organic_ring(p.exterior),[organic_ring(r) for r in p.interiors])) for p in polys(shape)])
    # Snap before serialization so rounded vertices cannot cross a narrow boundary.
    shape=set_precision(shape, 0.0001)
    polygons=polys(shape)
    if not polygons: raise ValueError('Empty map feature')
    largest=max(polygons,key=lambda p:p.area)
    line=maximum_inscribed_circle(largest,tolerance=max(.00001,min(.025,sqrt(largest.area)/100)))
    x,y=line.coords[0]; radius=line.length
    rects=[]
    for ratio in (1,1.8,2.7,4):
        lo,hi=0.0,max(radius*2,sqrt(largest.area))
        for _ in range(12):
            mid=(lo+hi)/2; w=mid*ratio;h=mid
            if largest.covers(box(x-w/2,y-h/2,x+w/2,y+h/2)):lo=mid
            else:hi=mid
        if lo>0:rects.append([round(lo*ratio,4),round(lo,4)])
    def ring(r):return [[round(x,4),round(y,4)] for x,y in r.coords]
    return {**item,'polygons':[[ring(p.exterior),*(ring(r) for r in p.interiors)] for p in polygons],
            'anchor':[round(x,4),round(y,4)],'rects':rects,'bounds':list(shape.bounds),'area':shape.area}


def build_map(graph,mode,dims,depth,metric,previous=None):
    import networkx as nx
    pages,countries,regions,country_of,region_of,weights,aff=prepare(graph,mode,dims,depth,metric)
    pairs = neighbor_pairs(graph, pages)
    network,explicit=relations(graph,countries,country_of,aff,pairs if mode=='none' else ())
    lands=continents(network,countries)
    if mode == 'none' and pairs:
        lands = nearby_lands(lands, country_of, pages, pairs)
    land_floor=sum(l['weight'] for l in lands)*.0015
    for l in lands:l['weight']=max(l['weight'],land_floor)
    result={'engine':'relational','revision':graph['revision'],'countries':[],'regions':[],'pages':[],'lands':[],
            'arcs':[[a,b,count] for (a,b),count in sorted(explicit.items(),key=lambda i:(-i[1],i[0]))]}
    local_graphs=defaultdict(nx.Graph)
    page_graphs=defaultdict(nx.Graph)
    subgroups=defaultdict(list)
    for r in regions.values():
        subgroups[r['country']].append(r)
        local_graphs[r['country']].add_node(r['id'])
        page_graphs[r['id']].add_nodes_from(r['members'])

    def attract(a, b, weight):
        x,y=region_of.get(a),region_of.get(b)
        cid=country_of.get(a)
        if not x or not y or cid != country_of.get(b) or a == b:
            return
        if x == y:
            network = page_graphs[x]
            x, y = a, b
        else:
            network = local_graphs[cid]
        network.add_edge(x, y, weight=network.get_edge_data(x, y, {}).get('weight', 0) + weight)

    for a,b,k in graph['edges']:
        if k != 'nav':
            attract(a, b, 1.0)
    for a,b,similarity in pairs:
        attract(a, b, similarity)
    for land,rect in boxes(lands,(22,20,956,560)):
        shape=coast(rect,land['id']);result['lands'].append(feature({'id':land['id'],'members':land['ids']},shape))
        items=[countries[c] for c in land['ids']]
        for country,cshape in zip(items,cells(items,shape,network,previous)):
            cid=country['id'];result['countries'].append(feature({k:v for k,v in country.items() if k!='key'},cshape))
            sub=sorted(subgroups[cid],key=lambda r:r['id'])
            for region,rshape in zip(sub,cells(sub,cshape,local_graphs[cid])):
                result['regions'].append(feature(region,rshape))
                ps=[{'id':p,'weight':weights[p]} for p in region['members']]
                for page,pshape in zip(ps,cells(ps,rshape,page_graphs[region['id']])):
                    result['pages'].append(feature({'id':page['id'],'country':cid,'region':region['id'],'weight':page['weight']},pshape))
    if len(result['pages'])!=len(pages):raise ValueError('Incomplete map')
    if len(lands) > 1:
        domains = {cid: c["key"][1].split("/")[0] for cid, c in countries.items()
                   if c["key"][0] == "domain"}
        vectors = graph["_load_vectors"]() if "_load_vectors" in graph else {}
        ties = island_ties(result, pages, country_of, pairs, domains, vectors)
        used = defaultdict(list)
        if ties:
            result['islandLayout'] = island_layout(result['lands'], ties, used)
        result["islandReasons"] = island_reasons(result["lands"], used, pages, country_of, vectors)
    return result


class MapCache:
    def __init__(self):self.items=OrderedDict()
    def get(self,graph,mode,dims,depth,metric):
        affinity = graph.get('affinity') or graph.get('topics') or {}
        fingerprint=stable([(g['id'],g['members']) for g in affinity.get('groups',[])],
                           affinity.get('neighbors', []), affinity.get('layout_id'))
        key=(graph['revision'],mode,dims,depth,metric,fingerprint)
        if key not in self.items:
            previous=None
            for k,old in reversed(self.items.items()):
                if k[1:5]==key[1:5]:previous={r['id']:r['anchor'] for r in old['countries']};break
            self.items[key]=build_map(graph,mode,dims,depth,metric,previous)
        self.items.move_to_end(key)
        while len(self.items)>4:self.items.popitem(last=False)
        return self.items[key]
