from audiobook_editor.hybrid_plan import trial_plan


def candidate():
    return dict(sentence_verified=True,spans=[[2,3],[6,7]],length=4,keep_index=1,
                boundaries=[dict(index=0,join=dict(status="sentence",ctc_status="aligned",ctc_seconds=[1,5]))])


def test_merge_only_contained_and_preserve_take():
    g=candidate()
    assert trial_plan([[2,3],[6.1,6.5],[9,10]],[g],11)==([[1,5],[9,10]],[[1,5]])
    assert trial_plan([[.5,2]],[g],11)==([[.5,2]],[])


def test_missing_or_unconfirmed_never_applied():
    g=candidate()
    g["boundaries"][0]["join"]["ctc_status"]="weak_alignment"
    assert trial_plan([], [g], 10)==([],[])
    g["boundaries"]=[]
    assert trial_plan([], [g], 10)==([],[])
    g=candidate()
    g["boundaries"][0]["join"]["ctc_seconds"]=[1,6.2]
    assert trial_plan([], [g], 10)==([],[])
