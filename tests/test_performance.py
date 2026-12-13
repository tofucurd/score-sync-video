import numpy as np
from score_sync.performance import phrase_clock,audit_scales,multiscale,_prior
from score_sync.attacca import chapter_manifest,current,split
from score_sync.navigation import build_navigation

def test_phrase_clock_irregular_tuplet_and_pins():
    q=np.array([0.,.25,.5,2/3,1.,2.,3.,4.,5.])
    t=q/2+.132;t[2]+=.042;t[6:]+=1.8
    locked=np.array([True,False,False,False,True,True,True,False,True])
    v=phrase_clock(q,t,np.ones(len(t)),locked,{2.})
    assert np.all(np.diff(v)>0) and np.all(v[locked]==t[locked])
    assert abs(v[2]-.382)<.042
    assert {r['direction'] for r in audit_scales(q,v,t)}=={'slow_fast','fast_slow'}

def test_real_tempo_axis_and_bounded_dtw():
    q,t=_prior({'total_q':[12,1],'tempo_prior':{'quarter_bpm':[[0,60],[4,120]]}},8,.02,{})
    assert np.isclose(q[200],4)
    x=np.random.default_rng(8).uniform(size=(401,8)).astype('float32')
    assert np.array_equal(multiscale([x],[x],[1],.02),np.arange(len(x)))

def test_continuous_chapters_change_only_text_and_nav():
    m={'chapters':[dict(id='a',label='one',start_q=0),dict(id='b',label='two',start_q=4)]}
    a={'points':[[0,0],[5000,4],[9800,8],[10000,8]],'sample_rate':1000,'samples':10000}
    n=build_navigation([dict(start_q=i,end_q=i+4,label=str(i)) for i in (0,4)],lambda q:q*1.25,10000,1000)
    assert chapter_manifest(m,a,200,20200,2000)[1]['start_sample']==10200
    b={'continuous_chapters':split(m,a,n),'alignment':a}
    for k in (4900,5000,5100):
        s,rows=current(b,k,True)
        assert rows[0]['transition']=='movement' and 0<=s['movement_alpha']<.15
        assert rows[0]['ticks'][0]['source_sample']==min(5000,k)
        assert rows[0]['ticks'][1]['progress']==max(0,(k-5000)/5000)
    assert current(b,6000,False)[0]['movement_label']=='two'

def test_native_smufl_text_recognition():
    from score_sync.score import engraving_musicxml,ET
    r=ET.fromstring(engraving_musicxml('<score-partwise><direction-type><words>\ue522\ue522</words><words>dolce</words></direction-type></score-partwise>'))
    assert r.find('.//dynamics/ff') is not None and r.findtext('.//words')=='dolce'

def test_ordered_decoder_handles_unequal_intervals_and_rest():
    from score_sync.performance import _ordered
    from collections import Counter
    q=np.array([0.,.5,1.,2.,4.])
    ts=np.arange(0,3,.01);v=np.zeros((len(ts),12))
    groups={a:Counter([60]) for a in q}
    f=dict(rise=v,change=v,cqt=v,ct=ts)
    y,_=_ordered(q,groups,q/2,q/2,ts,f,60,{},set())
    assert np.allclose(y,q/2)

def test_keep_word_when_its_extender_ends_before_start():
    from score_sync.dashes import projected_extenders
    from xml.etree.ElementTree import fromstring
    raw='<score-partwise><part><measure number="1"><direction><direction-type><dashes type="stop"/></direction-type></direction><direction><direction-type><words>cresc.</words><dashes type="start"/></direction-type></direction></measure></part></score-partwise>'
    s,report=projected_extenders(raw)
    assert len(report)==2 and fromstring(s).findtext('.//words')=='cresc.' and 'dashes' not in s


def test_solo_to_tutti_stays_readable_at_attack():
    from score_sync.staff_motion import prepare,project
    ids=[str(i) for i in range(21)]
    g={'staves':[{'id':s,'y':i*4000,'height':720} for i,s in enumerate(ids)],'notes':[]}
    c=[{'staves':['0'],'start':0,'end':11},{'staves':ids,'start':11,'end':18},
       {'staves':['3'],'start':18,'end':23},{'staves':ids,'start':23,'end':28}]
    p=prepare(g,c)
    assert project(p,7)[0]['1']==0
    assert project(p,7)[1]==.22
    for t in [11.,17.,20.,25.]:
        w,z=project(p,t)
        assert all(abs(w[i]-1)<1e-8 for i in ids)
    for i in range(420,660):
        w,z=project(p,i/60)
        v,y=project(p,(i+1)/60)
        assert abs(w['0']-1)<1e-8
        assert abs(y/z-1)<.023
        assert v['1']>=w['1']-1e-9


def test_display_release_never_moves_later_attacks():
    from score_sync.visual import apply_releases
    notes=[{'id':'held','staff':'x','start':1.,'end':7.},{'id':'next','staff':'x','start':7.,'end':9.}]
    apply_releases(notes,{'held':{'q':2},'next':{'q':3}},[[2,4.]])
    assert notes[0]['end']==4. and notes[1]['start']==7.


def test_graces_in_unison_ignore_previous_loud_note():
    from score_sync.ornament_clock import resolve
    import numpy as np
    g=[];r=[]
    ts=np.arange(0.,1.2,.01);rise=np.zeros((len(ts),90))
    rise[64,:]=1000;rise[92,55]=3;rise[96,58]=4
    for i in (0,12):
        g.append(dict(ownership='before_following',q=3.,members=[dict(id=n,written_type='32nd') for n in ['a','b']]))
        r.append(dict(boundary_seconds=1.,clusters=[dict(ids=[n],pitches=[pitch+i],seconds=.64) for n,pitch in zip('ab',[55,58])]))
    resolve(g,r,ts,rise,0,np.array([2.,3.,4.]),np.array([.68,1.,1.32]))
    for row in r:
        assert np.allclose([c['seconds'] for c in row['clusters']],[.92,.96])
        assert row['linked_groups']==2
        assert row['clusters'][-1]['end_seconds']==1.
