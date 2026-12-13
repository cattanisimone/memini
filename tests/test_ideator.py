from secondbrain.ideator import generate, GATES


def test_grounding_history_and_independent_review():
    pair = ["wiki/a.md","wiki/b.md"]
    pages = {p:({},p) for p in pair}
    proposal = dict(title="Bridge", proposal="A and B", first_step="try", value="time",
                    category="synergy", sources=pair)
    calls = []
    def model(payload):
        calls.append(payload["stage"])
        if payload["stage"]=="generation":
            return {"actions":[proposal,dict(proposal,title="Existing"),
                               dict(proposal,title="Incorrect",sources=["wiki/missing.md",pair[1]])]}
        assert len(payload["candidates"])==1
        return {"actions":[{"index":0,"checks":{k:{"pass":True,"reason":"ok"} for k in GATES}}]}
    ideas=list(generate([tuple(pair)],pages,[{"title":"Existing"}],model))
    assert len(ideas)==1 and ideas[0]["title"]=="Bridge"
    assert calls==["generation","review"]


def test_no_forced_ideas():
    assert not list(generate([],{},[]))
