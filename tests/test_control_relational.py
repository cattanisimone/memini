"""Relational cartography tests: actual GEOS, not a pre-drawn geometry fixture."""
import math
from urllib.parse import urlencode

import pytest

pytest.importorskip("shapely", minversion="2.1.2")
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

from secondbrain.control_relational import build_map, MapCache, options, cells, page_weights


def graph(count=979):
    groups=["data-engineering","second-brain","ai-agents","infrastructure","software-delivery",
            "design","release-notes","marketing","sport-wellbeing","home-design","journal","investing"]
    domains=["technology"]*5+["product"]*3+["personal"]*2+["finance"]*2
    nodes=[]; edges=[]; members=[[] for _ in groups]
    for i in range(count):
        j=i%len(groups); pid=f"p{i:04}"; members[j].append(pid)
        nodes.append({"id":pid,"path":f"wiki/{pid}.md","kind":"page","title":f"Page {i}",
                      "ctx":"work" if j<8 else "personal","type":"concept",
                      "classification":{"project":[groups[j]],
                                        "domain":[domains[j]+"/"+["architecture","operations","implementation"][(i//12)%3]]}})
    for ids in members:
        edges.extend([a,b,"links"] for a,b in zip(ids,ids[1:]))
    for a,b in [(0,1),(1,2),(0,3),(2,4),(3,4),(4,5),(5,6),(6,7),(8,9),(10,11)]:
        edges.extend([p,q,"links"] for p,q in zip(members[a][:12],members[b][:12]))
    return {"revision":"a"*40,"nodes":nodes,"edges":edges,"communities":{"groups":[]},"topics":{"groups":[]}}


def shape(f):
    return unary_union([Polygon(r[0],r[1:]) for r in f["polygons"]])


def test_relational_options():
    q=urlencode({"revision":"a"*40,"group":"classification","dims":"project,domain","depth":"2","size":"uniform"})
    assert options(q)==("a"*40,"classification",("domain","project"),2,"uniform")
    for bad in (q+"&size=cites",q.replace("group=classification","group=invalid"),q.replace("depth=2","depth=7")):
        with pytest.raises(ValueError):options(bad)


@pytest.mark.parametrize("count",[1,30,979])
def test_geometry_and_labels(count):
    g=graph(count); data=build_map(g,"none",(),1,"uniform")
    assert data["engine"]=="relational" and data["revision"]==g["revision"]
    assert {p["id"] for p in data["pages"]}=={n["id"] for n in g["nodes"]}
    assert sum(len(c["members"]) for c in data["countries"])==count
    if count==979:
        assert len(data["countries"])==12
        assert len(data["lands"])==3
        assert len(data["regions"])==36
    shapes={f["id"]:shape(f) for kind in ("lands","countries","regions","pages") for f in data[kind]}
    for kind in ("lands","countries","regions","pages"):
        for f in data[kind]:
            geom=shapes[f["id"]]
            assert geom.is_valid and geom.area>0 and all(math.isfinite(x) for x in f["bounds"])
            x,y=f["anchor"]
            for w,h in f["rects"]:
                assert geom.buffer(.003).covers(box(x-w/2,y-h/2,x+w/2,y+h/2))
            if kind in {"regions","pages"}:
                parent=shapes[f["country"] if kind=="regions" else f["region"]]
                # World deformation uses shared fixed-grid cuts; allow subpixel
                # differences where a child inserts an extra vertex into a coast.
                assert geom.difference(parent).area < max(.6,geom.area*.004)
    total=sum(shapes[f["id"]].area for f in data["lands"])
    for kind in ("countries","regions","pages"):
        combined=unary_union([shapes[f["id"]] for f in data[kind]])
        assert abs(combined.area-total)/total < .002


def test_cross_domain_relations_and_cache():
    g=graph(96); cache=MapCache()
    a=cache.get(g,"none",(),1,"uniform")
    assert cache.get(g,"none",(),1,"uniform") is a
    domain={n["id"]:n["classification"]["domain"][0].split("/")[0] for n in g["nodes"]}
    countries={c["id"]:c for c in a["countries"]}
    assert any(len({domain[p] for cid in land["members"] for p in countries[cid]["members"]})>1 for land in a["lands"])
    b=cache.get(g,"classification",("domain","project"),2,"uniform")
    assert len(b["pages"])==96 and len(b["countries"])>len(a["countries"])
    assert cache.get({**g,"revision":"b"*40},"none",(),1,"uniform")["revision"]=="b"*40


def untagged(count):
    g = graph(count)
    for node in g["nodes"]:
        node.update(ctx="personal", classification={})
    g["edges"] = []
    return g


@pytest.mark.parametrize("mode", ["none", "topic", "community"])
def test_one_dependency_does_not_drag_other_unclassified_pages_onto_an_island(mode):
    g = untagged(13)
    for n in g["nodes"][10:]:
        n["classification"] = {"project": ["garden"]}
    g["edges"] = [["p0009", "p0010", "depends_on"], ["p0009", "p0010", "cites"],
                  ["p0000", "p0009", "nav"], ["p0000", "external", "cites"]]
    data = build_map(g, mode, (), 1, "uniform")
    countries = {c["id"]: set(c["members"]) for c in data["countries"]}
    lands = [set.union(*(countries[c] for c in land["members"])) for land in data["lands"]]
    assert all({f"p{i:04}"} in lands for i in range(9))
    assert any({"p0009", "p0010"} <= land for land in lands)
    assert len(data["arcs"]) == 1
    assert all(c["label"] != "Unclassified · Personal" for c in data["countries"])


def test_semantic_pair_changes_placement_without_creating_a_wiki_edge():
    g = untagged(4)
    cache = MapCache()
    before = cache.get(g, "none", (), 1, "uniform")
    assert len(before["lands"]) == 4
    g["topics"]["neighbors"] = [["wiki/p0000.md", "wiki/p0001.md", .96]]
    after = cache.get(g, "none", (), 1, "uniform")
    assert len(after["lands"]) == 3 and not after["arcs"]
    assert len(after["countries"]) == 4 and not g["edges"]
    # Conflicting targets cannot turn one unclassified page into a bridge.
    g["topics"]["neighbors"].append(["wiki/p0000.md", "wiki/p0002.md", .95])
    assert len(cache.get(g, "none", (), 1, "uniform")["lands"]) == 4
    g["topics"]["neighbors"].pop()
    g["edges"] = [["p0001", "p0002", "links"]]
    assert len(build_map(g, "none", (), 1, "uniform")["lands"]) == 3


def test_nearest_pages_are_placed_together_inside_a_domain():
    g = untagged(12)
    for n in g["nodes"]:
        n["classification"] = {"domain": ["travel"]}
    g["topics"]["neighbors"] = [[g["nodes"][i]["path"], g["nodes"][i+6]["path"], .97]
                                for i in range(6)]
    data = build_map(g, "none", (), 1, "uniform")
    assert len(data["countries"]) == len(data["regions"]) == 1
    assert not data["arcs"] and not g["edges"]
    points = [p["anchor"] for p in sorted(data["pages"], key=lambda p:p["id"])]
    paired = [math.dist(points[i], points[i+6]) for i in range(6)]
    others = [math.dist(points[i], points[j]) for i in range(6) for j in range(6,12) if j-i != 6]
    assert sum(paired) / len(paired) < sum(others) / len(others)


def test_large_layout_respects_the_current_island():
    import networkx as nx
    from secondbrain.control_relational import sites

    nodes = [{"id": str(i)} for i in range(500)]
    network = nx.path_graph([n["id"] for n in nodes])
    area = box(0, 0, 500, 500)
    points = sites(nodes, area, network)
    assert len(set(points)) == len(nodes)
    network.add_edge("499", "outside", weight=2)
    assert sites(nodes, area, network) == points


@pytest.mark.parametrize("count", [2,30,55,240])
def test_weighted_cells_do_not_become_uniform_for_large_groups(count):
    items=[{"id":str(i),"weight":1+math.sqrt(i%13)} for i in range(count)]
    parent=box(0,0,500,300)
    result=cells(items,parent)
    target=[parent.area*i["weight"]/sum(t["weight"] for t in items) for i in items]
    assert len(result)==count and all(p.is_valid and p.area>0 for p in result)
    assert sum(abs(p.area-t) for p,t in zip(result,target))/parent.area<.15
    assert all(.69<=p.area/t<=1.31 for p,t in zip(result,target))
    assert abs(unary_union(result).area-parent.area)<.001


def test_relevance_and_citations_are_distinct_metrics():
    g=graph(96)
    a,b,c=[n["id"] for n in g["nodes"][:3]]
    g["edges"] += [[a,"e"+str(i),"cites"] for i in range(25)]
    g["edges"] += [[n["id"],b,"links"] for n in g["nodes"][3:20]]
    pages={n["id"]:n for n in g["nodes"]}
    assert page_weights(g,pages,"uniform")[a]==1
    assert page_weights(g,pages,"cites")[a]==6
    assert page_weights(g,pages,"cites")[b]==1
    assert page_weights(g,pages,"relevance")[a]>page_weights(g,pages,"relevance")[c]
    assert page_weights(g,pages,"relevance")[b]>page_weights(g,pages,"relevance")[c]
    q=urlencode({"revision":"a"*40,"group":"none","dims":"","depth":"1","size":"relevance"})
    assert options(q)[-1]=="relevance"
    m=build_map(g,"none",(),1,"relevance")
    weights={p["id"]:p["weight"] for p in m["pages"]}
    assert weights==page_weights(g,pages,"relevance")
    assert sum(c["weight"] for c in m["countries"])==pytest.approx(sum(weights.values()))
    assert sum(r["weight"] for r in m["regions"])==pytest.approx(sum(weights.values()))


def test_island_layout_follows_changing_neighbors_without_changing_geometry():
    from shapely.affinity import affine_transform

    g = untagged(9)
    for i, page in enumerate(g["nodes"]):
        page["classification"] = {"project": [f"project-{i}"]}
    cache = MapCache()
    before = cache.get(g, "none", (), 1, "uniform")
    assert "islandLayout" not in before
    for index in (0, 1):
        g["topics"]["neighbors"] = [[g["nodes"][index]["path"], g["nodes"][8]["path"], .94]]
        result = cache.get(g, "none", (), 1, "uniform")
        for key in ("lands", "countries", "regions", "pages", "arcs"):
            assert result[key] == before[key]
        layout = result["islandLayout"]
        assert set(layout) == {"scale", "offsets"} and not result["arcs"]
        scale = layout["scale"]
        members = {c["id"]: c["members"][0] for c in result["countries"]}
        placed = {}
        for land in result["lands"]:
            transform = [scale, 0, 0, scale, *layout["offsets"][land["id"]]]
            geom = affine_transform(shape(land), transform)
            assert box(0, 0, 1000, 600).covers(geom)
            assert all(geom.disjoint(other) for other in placed.values())
            assert geom.area == pytest.approx(shape(land).area * scale**2)
            placed[members[land["members"][0]]] = geom
        satellite = placed.pop("p0008")
        assert min(placed, key=lambda pid: placed[pid].distance(satellite)) == f"p{index:04}"
        reordered = {**g, "nodes": list(reversed(g["nodes"]))}
        assert build_map(reordered, "none", (), 1, "uniform")["islandLayout"] == layout


def test_island_signals_exclude_navigation_and_generic_or_cross_context_matches():
    g = untagged(3)
    g["edges"] = [["p0000", "p0001", "nav"], ["p0000", "external", "cites"]]
    for n in g["nodes"]:
        n["classification"] = {"domain": ["research"]}

    def atlas():
        return build_map(g, "topic", (), 1, "uniform")

    assert "islandLayout" not in atlas()
    a, b, hub = g["nodes"]
    hub["kind"] = "hub"
    for n in (a, b, hub):
        n["classification"]["domain"].append("research/ocean")
    b["ctx"] = "work"
    g["topics"]["neighbors"] = [[a["path"], b["path"], .99]]
    assert "islandLayout" not in atlas()
    g["topics"]["neighbors"] = []
    b["ctx"] = a["ctx"]
    result = atlas()
    assert len(result["lands"]) == 3 and not result["arcs"]
    assert len(result["islandLayout"]["offsets"]) == 3


def test_island_ties_keep_explicit_links_across_a_community_split():
    from secondbrain.control_relational import island_ties

    g = untagged(18)
    keys = [n["id"] for n in g["nodes"]]
    g["edges"] = [[a, b, "links"] for a, b in zip(keys, keys[1:])]
    result = build_map(g, "topic", (), 1, "uniform")
    assert len(result["lands"]) > 1 and len(result["arcs"]) == 17
    ties = island_ties(result, {}, {}, [])
    assert set(ties) == set(result["islandLayout"]["offsets"])
    assert all(src != dest for src, edges in ties.items() for dest, *_ in edges)


def test_assigned_islands_move_closer_without_fabricated_edges():
    from secondbrain.control_relational import nearby_lands
    lands = [{"id":x, "ids":[x]} for x in "ABC"]
    pages = {x:{"ctx":"personal","classification":{"domain":["research", "research/aurora"]}} for x in "ABC"}
    locate = {x:x for x in pages}
    pair = [("A","C",.95)]
    assert nearby_lands(lands, locate, pages, pair) == [lands[0],lands[2],lands[1]]
    assert nearby_lands(lands, locate, pages, pair+[("A","B",.94)]) == lands
    pages["C"]["ctx"] = "work"
    assert nearby_lands(lands, locate, pages, pair) == lands
    pages["C"] = {"ctx":"personal","classification":{"domain":["research"]}}
    assert nearby_lands(lands, locate, pages, pair) == lands


def test_station_map_keeps_inventory_separate_and_links_field_observations():
    from secondbrain.control_graph import build_graph
    from secondbrain.dreamer_policy import render
    groups = ["inventory"]*4 + ["research/ocean"]*4 + ["research/aurora"]*3
    documents = {}
    for i,domain in enumerate(groups):
        tags = {"domain":[domain]}
        if i >= 8:
            tags["project"] = ["aurora-tides"]
        documents[f"wiki/p{i}.md"] = render(dict(id=f"p{i}",title=f"Note {i}",context="personal",
                                                   classification=tags), f"# Note {i}")
    def atlas():
        graph = build_graph("fixture/wiki", "fixture/raw", "a"*40, documents, documents.__getitem__)
        return graph, build_map(graph,"none",(),1,"uniform")
    graph0, before = atlas()
    assert len(before["lands"]) == 3 and not graph0["edges"]
    documents["wiki/p8.md"] = render(dict(id="p8",title="Survey", context="personal",
        classification={"project":["aurora-tides"],"domain":["research/aurora"]},
        semantic_links={"p4":"instance_of", "p8":"part_of","absent":"related_to"}), "# Survey")
    graph1, after = atlas()
    assert len(after["lands"]) == 2 and len(after["countries"]) == 3
    assert len(graph1["edges"]) == 1
    source, target, relation = graph1["edges"][0]
    assert relation == "links"
    assert next(n for n in graph1["nodes"] if n["id"]==source)["relations"] == {target:"instance_of"}


def test_one_family_closes_the_gap_without_reshaping_or_joining_its_islands():
    from shapely.affinity import affine_transform

    g = untagged(16)
    for i, node in enumerate(g["nodes"]):
        node["classification"] = {"domain": [("ocean", "ocean/tides", "radio", "radio/relay")[i//4]]}
    result = build_map(g, "none", (), 1, "uniform")
    assert len(result["lands"]) == 4 and not result["arcs"]
    layout = result["islandLayout"]
    grouped = {c["id"]: c["label"].split(" / ")[0] for c in result["countries"]}
    placed = {}
    for land in result["lands"]:
        reason, = result["islandReasons"][land["id"]]["peers"]
        assert reason["reason"] == "domain"
        assert grouped[reason["from"]] == grouped[reason["to"]]
        transform = [layout["scale"], 0, 0, layout["scale"], *layout["offsets"][land["id"]]]
        placed[reason["from"]] = affine_transform(shape(land), transform)
    for cid, geo in placed.items():
        closest = min(set(placed) - {cid}, key=lambda k: geo.distance(placed[k]))
        assert grouped[cid] == grouped[closest]
        assert all(geo.disjoint(other) for other in placed.values() if other is not geo)
    for node in g["nodes"][4:8]:
        node["ctx"] = "elsewhere"
    separated = build_map(g, "none", (), 1, "uniform")
    assert sum("unmatched" in info for info in separated["islandReasons"].values()) == 2


def test_reciprocal_territories_override_weak_classification_but_never_add_page_links():
    import json
    import numpy as np

    g = untagged(12)
    # Distinct project areas, no qualifying page pairs. Within each project
    # only the mean points along a shared axis.
    for i, page in enumerate(g["nodes"]):
        page["classification"] = {"project": ["zone-"+str(i//3)]}
    cache = MapCache()
    assert "islandLayout" not in cache.get(g, "none", (), 1, "uniform")
    vectors = {}
    for i, page in enumerate(g["nodes"]):
        v = np.zeros(7)
        v[(i//3) // 2] = 1.
        v[2+i//3] = [-1., 0., 1.][i%3]
        vectors[page["path"]] = v/np.linalg.norm(v)
    g["topics"]["layout_id"] = "fresh"
    g["_load_vectors"] = lambda: vectors
    data = cache.get(g, "none", (), 1, "uniform")
    assert not data["arcs"] and len(data["lands"]) == 4
    labels = {c["id"]:c["label"] for c in data["countries"]}
    assert "vectors" not in json.dumps(data)
    for info in data["islandReasons"].values():
        reason, = info["peers"]
        assert reason["reason"] == "content"
        assert {labels[reason["from"]],labels[reason["to"]]} in ({"Zone 0","Zone 1"},{"Zone 2","Zone 3"})
    g["_load_vectors"] = lambda: pytest.fail("unexpected cache read")
    assert cache.get(g, "none", (), 1, "uniform") is data
    g["_load_vectors"] = lambda: {path: np.ones(3) for path in vectors}
    g["topics"]["layout_id"] = "ambiguous"
    assert "islandLayout" not in cache.get(g, "none", (), 1, "uniform")
    g["_load_vectors"] = lambda: vectors
    for node in g["nodes"][3:6]:
        node["ctx"] = "other"
    for node in g["nodes"][9:]:
        node["kind"] = "hub"
    isolated = build_map(g, "none", (), 1, "uniform")
    assert "islandLayout" not in isolated
    assert {r["unmatched"] for r in isolated["islandReasons"].values()} == {"weak", "index"}


def test_presentation_does_not_promote_a_generic_domain_or_navigation():
    g = untagged(9)
    for i, page in enumerate(g["nodes"]):
        page["classification"] = {"domain": ["research/area-"+str(i)]}
    g["edges"] = [["p0001","p0002","nav"]]
    result = build_map(g, "none", (), 1, "uniform")
    assert "islandLayout" not in result and not result["arcs"]
    assert all(r == {"unmatched":"unavailable"} for r in result["islandReasons"].values())
