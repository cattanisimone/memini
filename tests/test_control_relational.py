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
