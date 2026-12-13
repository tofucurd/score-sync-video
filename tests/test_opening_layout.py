"""The programme entrance and optical size limit must survive any recording lead."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import numpy as np
import pytest

from score_sync import workflow as w
from score_sync.entrance import opening_policy, apply_opening, prefix_bytes
from score_sync.staff_motion import prepare
from score_sync.ink_layout import compile_layout, project, profiles


def project_pair(tmp_path, first):
    path = tmp_path/'concert.json'
    cli = Path(__file__).resolve().parents[1]/'scripts/score_sync.py'
    subprocess.run([sys.executable, str(cli), 'init', '--trust-musicxml', '--project', str(path),
                    '--audio', 'a.flac', '--audio', 'b.flac', '--score', 'a.xml', '--score', 'b.xml'],
                   cwd=tmp_path, check=True)
    cfg = w.load_project(path)
    assert cfg['settings']['ink_aware_layout'] is True
    assert cfg['settings']['max_staff_height_px'] == pytest.approx(119.27272727)
    for m in cfg['movements']:
        d = w.movement_dir(cfg, m)
        w.write(d/'audio.json', dict(samples=192137, sample_rate=48000, channels=2, bits=24))
    d = w.movement_dir(cfg, cfg['movements'][0])
    # The first visible playable note is a pickup, not the first main attack.
    events = [dict(id='r',kind='rest'),dict(id='hidden',kind='note',visible=False),
              dict(id='silent',kind='note',is_player=False),dict(id='g',kind='grace'),dict(id='a',kind='note')]
    w.write(d/'score.json', dict(events=events))
    w.write(d/'alignment.json', dict(sample_rate=48000,notes=[
        dict(id=e['id'], range=[i,i+100]) for e, i in zip(events, (0,10,30,int(round(first*48000)),180000))]))
    return cfg


@pytest.mark.parametrize('first,frames',[(0.09,159),(0.74,120),(2.74,0),(3.3,0)])
def test_same_entrance_once_regardless_of_natural_lead(tmp_path,first,frames):
    cfg=project_pair(tmp_path,first)
    count, timeline=w.build_timeline(cfg)
    policy=timeline[0]['opening']
    assert policy['prefix_frames']==frames and policy['duration_seconds']==2.35
    assert policy['first_attack_seconds']==pytest.approx(max(2.74,first))
    assert 'opening' not in timeline[1]
    assert timeline[1]['start_seconds']==pytest.approx((192137+frames*800)/48000)
    assert count==(192137*2+799)//800+frames
    assert prefix_bytes(None,policy,48000,2,24)==bytes(frames*800*8)
    del cfg['settings']['opening']
    assert opening_policy(cfg) is None


def packed():
    ids=['a','b','c','d']
    geo={'staves':[dict(id=n,y=1000+4000*i,height=720) for i,n in enumerate(ids)],'notes':[]}
    inv={'staves':ids, 'svg_sha256':hashlib.sha256(b'notation').hexdigest(),
         'items':[[0,0,600,300,1830],[1,220,4110,290,5600],[2,0,8400,510,9400],[3,200,12100,700,14200]]}
    cohorts=[dict(staves=['a','b','d'],start=0,end=15),dict(staves=['a','c','d'],start=15,end=30)]
    plan=prepare(geo,cohorts,settle=.9)
    settings=(plan,geo,inv,[ids],lambda t:100+t*10,30,'notation',119.27272727272728)
    return settings,compile_layout(*settings)


def test_absolute_layout_checks_actual_ink_during_every_transition():
    args, layout=packed()
    top,bottom=profiles(args[1],args[2])
    for t in np.arange(1801)/60:
        weights,scale,positions=project(layout,t)
        assert scale*720 <=119.272728
        visible=[k for k,st in enumerate(layout['ids']) if weights[st]>.00001]
        for a,b in zip(visible,visible[1:]):
            assert positions[b]-positions[a] > scale*np.max(bottom[a]-top[b])
        assert weights['a']==weights['d']==1
        assert weights['b' if t<=15 else 'c']==pytest.approx(1.)
    with pytest.raises(ValueError,match='Remeasure'):
        compile_layout(*args[:-2], 'changed', 119.)
    with pytest.raises(ValueError,match='identity'):
        profiles(args[1],dict(args[2],staves=['b','a','c','d']))


def test_opening_moves_staves_before_attack_and_freezes_ui(tmp_path):
    cfg=project_pair(tmp_path,.09)
    policy=opening_policy(cfg)
    args,layout=packed()
    b={'curve':lambda t:888+t,'_ink_layout':layout}
    weights,scale,positions=project(layout,0.)
    def pose(t):
        state=dict(scale_ceiling=scale,staff_y=positions,weights=weights,highlights={'a':1},x=123,navigation='fixed')
        return apply_opening(b,state,t,policy)
    frames=[pose(n/60) for n in range(165)]
    assert frames[0]['opening_alpha']==pytest.approx(.183482925806)
    assert all(f['navigation']=='fixed' and f['highlights']=={} and f['x']==888.09 for f in frames)
    span=[f['staff_y'][-1]-f['staff_y'][0] for f in frames]
    assert span[0]<span[90]<span[141] and np.min(np.diff(span))>=-1e-8
    assert max(f['scale_ceiling']*720 for f in frames)<119.273
    assert all(f['staff_y']==frames[141]['staff_y'] for f in frames[141:])
    assert frames[-1]['staff_y']==pytest.approx(positions)
    assert pose(policy['first_attack_seconds'])['highlights']=={'a':1}


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='requires lossless encoder')
def test_ambient_prefix_only_alac_restores_pcm_and_chapter_samples(tmp_path):
    sf=pytest.importorskip('soundfile')
    cfg=project_pair(tmp_path,.09)
    cfg['settings']['opening']['room_tone_start_seconds']=.5
    rng=np.random.default_rng(45)
    parts=[]
    for m in cfg['movements']:
        a=(rng.integers(-2000,2000,(192137,2),dtype=np.int32)<<8).astype('<i4')
        parts.append(a.tobytes())
        sf.write(w.movement_dir(cfg,m)/'audio.wav',a,48000,subtype='PCM_24')
    audio=w.master_audio(cfg,tmp_path)
    meta=json.loads((tmp_path/'audio-manifest.json').read_text())
    assert [c['start_sample'] for c in meta['chapters']]==[0,192137+127200]
    decoded=subprocess.check_output(['ffmpeg','-v','error','-i',str(audio),'-f','s32le','-'])
    assert decoded[127200*8:]==b''.join(parts)
    assert decoded[4800*8:9600*8]==parts[0][28800*8:33600*8]
    assert hashlib.sha256(decoded).hexdigest()==meta['sha256_pcm_s32']


def test_ordinary_handwritten_project_uses_measured_layout_but_frozen_profile_does_not(tmp_path):
    p=tmp_path/'concert.json'
    data=dict(schema=1,movements=[dict(id='m',score='in.xml',audio='in.flac',score_authority='musicxml')])
    w.write(p,data)
    settings=w.load_project(p)['settings']
    assert settings['ink_aware_layout'] and settings['max_staff_height_px']==pytest.approx(119.27272727)
    w.write(p,dict(data,settings=dict(ink_aware_layout=False)))
    assert not w.load_project(p)['settings']['ink_aware_layout']
    w.write(p,dict(data,reference={'name':'archive'}))
    assert 'ink_aware_layout' not in w.load_project(p)['settings']


def test_automatic_measurements_are_bound_to_exact_engraving(tmp_path,monkeypatch):
    from score_sync import ink_layout
    path=tmp_path/'m1'
    w.write(path/'geometry.json',dict(staves=[dict(id='p')]))
    (path/'score.svg').write_text('<svg/>')
    calls=[]
    def measure(d):
        calls.append(d)
        w.write(d/'staff-ink.json',dict(svg_sha256=w.digest(d/'score.svg'),staves=['p'],items=[[0,1,2,3,4]]))
        return dict(movement=d.name,items=1,staves=1)
    monkeypatch.setattr(ink_layout,'collect',measure)
    assert not ink_layout.ensure_inventory(path)['reused']
    assert ink_layout.ensure_inventory(path)['reused']
    (path/'score.svg').write_text('<svg><path/></svg>')
    assert not ink_layout.ensure_inventory(path)['reused']
    (path/'staff-ink.json').write_text('{"staves":[')
    assert not ink_layout.ensure_inventory(path)['reused']
    assert calls==[path,path,path]


def test_form_navigation_is_independent_of_automatic_staff_groups():
    from score_sync.staff_motion import layout_sections
    sections=[dict(label='A',start_q=0,end_q=64),dict(label='B',start_q=64,end_q=72)]
    measures=[dict(q=[4*i,1]) for i in range(18)]
    splits=layout_sections(sections,measures,lambda t:t/2)
    assert len(sections)==2
    assert [(x['start_q'],x['end_q']) for x in splits]==[(0,16),(16,32),(32,48),(48,64),(64,72)]


def test_instrument_families_use_declared_sounds_and_keep_multistaff_parts():
    from xml.etree import ElementTree as ET
    from score_sync.score import instrument_families
    root=ET.fromstring("""<score-partwise><part-list>
    <score-part id="X"><score-instrument><instrument-sound>wind.flutes.flute</instrument-sound></score-instrument></score-part>
    <score-part id="Y"><score-instrument><instrument-sound>wind.reed.oboe</instrument-sound></score-instrument></score-part>
    <score-part id="Z"><score-instrument><instrument-sound>strings.cello</instrument-sound></score-instrument></score-part>
    <score-part id="Q"><score-instrument><instrument-sound>brass.horn</instrument-sound></score-instrument>
    <score-instrument><instrument-sound>wind.flutes.flute</instrument-sound></score-instrument></score-part>
    </part-list></score-partwise>""")
    rows=[dict(id=x) for x in ('X:1','Y:1','Y:2','Z:1','Q:1','A:1')]
    assert instrument_families(root,rows)==[['X:1','Y:1','Y:2'],['Z:1']]
    assert instrument_families(root,rows[:3])==[]


def test_brief_solo_has_no_zoom_but_long_solo_can_open_up():
    from score_sync.staff_motion import retain_short_solos
    def sequence(duration):
        return [dict(start=0,end=6,staves=['a','b','c']),
                dict(start=6,end=11,staves=['b']),
                dict(start=11,end=6+duration,staves=['b']),
                dict(start=6+duration,end=14+duration,staves=['a','c','d'])]
    short=sequence(11.)
    assert retain_short_solos(short)==[dict(start=0,end=25,staves=['a','b','c','d'])]
    assert len(short)==4 and short[1]['staves']==['b']
    long=sequence(25.)
    assert retain_short_solos(long)==long
    short[-1]['staves']=['f','g']
    assert retain_short_solos(short)==short
    assert retain_short_solos(short[1:])==short[1:]


def test_two_brief_solos_with_a_shared_tutti_merge_once():
    from score_sync.staff_motion import retain_short_solos
    sections=[dict(start=i*8.,end=(i+1)*8.,staves=list(st)) for i,st in enumerate(['abc','a','bc','d','be'])]
    assert retain_short_solos(sections)==[dict(start=0.,end=40.,staves=list('abcde'))]


@pytest.mark.skipif(not shutil.which('node'), reason='requires the browser runtime')
def test_names_follow_staff_size_without_optional_signatures():
    path=(Path(__file__).resolve().parents[1]/'scripts/layers/staff_signatures.mjs').as_uri()
    script="""
    const label=(id,width)=>({attrs:{'data-staff':id,y:200},getComputedTextLength:()=>width,
        getAttribute(k){return this.attrs[k]},setAttribute(k,v){this.attrs[k]=v}});
    const rows=[label('a',84),label('b',336)];
    const a=installStaffSignatures({labels:{querySelectorAll(){return rows}}},{});
    a.draw({});if('font-size' in rows[0].attrs)throw Error('reference size changed');
    a.draw({staff_y:[190,300],scale_ceiling:119.272727/720});
    if(rows[0].attrs['font-size']!==45.5||rows[1].attrs['font-size']*12>331)throw Error('sparse height or margin');
    a.draw({staff_y:[190,300],scale_ceiling:22/720});
    if(rows[0].attrs['font-size']!==27)throw Error('tutti size');
    """
    subprocess.run(['node','--input-type=module','-e',
        'import {installStaffSignatures} from '+json.dumps(path)+';'+script],check=True)
