"""Conservative admission of verified group decisions for non-destructive trial projects."""
from .take_groups import boundary_safe


def overlap(a,b,margin=.06):
    return a[0]<b[1]+margin and b[0]<a[1]+margin


def trial_plan(cuts,groups,duration):
    # Reserve all retained takes, including candidates from overlapping phrase groups.
    protected=[g["spans"][g["keep_index"]] for g in groups if g.get("sentence_verified")]
    accepted=[]
    for group in sorted(groups,key=lambda g:-g["length"]):
        if not group.get("sentence_verified"):
            continue
        pick=group["keep_index"]
        keep=group["spans"][pick]
        if {b["index"] for b in group["boundaries"]}!=set(range(len(group["spans"])))-{pick}:
            continue
        spans=[]
        for edge in group["boundaries"]:
            join=edge["join"]
            cut=join.get("ctc_seconds")
            if (join.get("ctc_status")!="aligned" or join["status"]!="sentence" or not cut
                or not boundary_safe(group["spans"][edge["index"]],cut,keep,duration)
                or any(overlap(cut,k) for k in protected)):
                break
            if cut not in spans:
                spans.append(cut)
        else:
            if not spans or any(overlap(a,b) for i,a in enumerate(spans) for b in spans[i+1:]):
                continue
            if any(overlap(a,b) for a in spans for b in accepted):
                continue
            # A previously proposed deletion may be absorbed, never extended blindly.
            if any(overlap(a,b) and not (a[0]<=b[0] and b[1]<=a[1]) for a in spans for b in cuts):
                continue
            accepted.extend(spans)
    retained=[c for c in cuts if not any(overlap(c,k) for k in protected+accepted)]
    return sorted([list(c) for c in retained]+accepted),accepted
