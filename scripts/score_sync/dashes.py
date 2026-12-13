"""Repair MusicXML dashes import in temporary MEI; source/events stay untouched."""
import xml.etree.ElementTree as E
from fractions import Fraction as F
N='{http://www.music-encoding.org/ns/mei}'
ID='{http://www.w3.org/XML/1998/namespace}id'
def restore_dashes(xml,mei,score):
 xr=E.fromstring(xml);mr=E.fromstring(mei);starts={m['index']:F(*m['q'])for m in score['measures']};controls={};report=[]
 staffmap={s['id']:i+1 for i,s in enumerate(score['staves'])}
 def text(e):return ' '.join(''.join(e.itertext()).split())
 for mi,m in enumerate(mr.iter(N+'measure'),1):
  controls[mi]=[x for x in m if x.tag in (N+'dir',N+'dynam')]
 for p in xr.findall('part'):
  div=F(1);beat=4;stream=[];texts={};meters={}
  for mi,m in enumerate(p.findall('measure'),1):
   cur=F(0)
   for n in m:
    if n.tag=='attributes':
     div=F(n.findtext('divisions',str(div)));beat=int(n.findtext('time/beat-type',str(beat)))
    elif n.tag=='backup':cur-=F(n.findtext('duration'))/div
    elif n.tag=='forward':cur+=F(n.findtext('duration'))/div
    elif n.tag=='note' and n.find('chord')is None and n.find('grace')is None:cur+=F(n.findtext('duration','0'))/div
    elif n.tag=='direction':
     local=cur+F(n.findtext('offset','0'))/div;staff=staffmap[p.get('id')+':'+n.findtext('staff','1')];place=n.get('placement');ws=' '.join([text(w) for w in n.findall('direction-type/words')]+[text(v) if v.tag=='other-dynamics' else v.tag for d in n.findall('direction-type/dynamics') for v in d])
     if ws:texts.setdefault((mi,local,staff,place),[]).append(ws)
     for dash in n.findall('direction-type/dashes'):stream.append(dict(mi=mi,q=starts[mi]+local,local=local,staff=staff,place=place,text=ws,type=dash.get('type'),number=dash.get('number','1'),stamp=1+local*F(beat,4)))
   meters[mi]=beat
  for a in stream:
   ts=texts.get((a['mi'],a['local'],a['staff'],a['place']),[])
   if not a['text'] and len(ts)==1:a['text']=ts[0]
   if not a['text'] and a['type']=='start':
    # A separate extender can start after its text, e.g. 'più p' then dashes.
    # Bind the nearest unambiguous same-measure/same-staff source direction.
    earlier=[(local,items) for (mi,local,staff,place),items in texts.items() if mi==a['mi'] and local<a['local'] and staff==a['staff'] and place==a['place']]
    if earlier:
     local,items=max(earlier,key=lambda row:row[0])
     if len(items)==1:
      a['text']=items[0];a['anchor_stamp']=1+local*F(meters[a['mi']],4)
  stream.sort(key=lambda a:(a['q'],0 if a['type']=='stop'else 1));opened={}
  for b in stream:
   key=(b['staff'],b['number'])
   if b['type']=='start':
    if key in opened:raise ValueError('Overlapping source dashes number')
    opened[key]=b;continue
   if b['type']!='stop':continue
   if key not in opened:raise ValueError('Orphan source dashes stop')
   a=opened.pop(key);matches=[x for x in controls[a['mi']]if x.get('staff')==str(a['staff']) and x.get('tstamp')is not None and abs(float(x.get('tstamp'))-float(a.get('anchor_stamp',a['stamp'])))<1e-3 and text(x)==a['text'] and (not a['place']or x.get('place')==a['place'])]
   if len(matches)!=1:raise ValueError(f'Dashes MEI target not unique: {a}, matches={len(matches)}')
   target=matches[0];endstamp=1+b['local']*F(meters[b['mi']],4);endpoint=f"{b['mi']-a['mi']}m+{float(endstamp):g}"
   target.set('tstamp2',endpoint);target.set('extender','true');target.set('lform','dashed')
   report.append({'id':target.get(ID),'start_measure':a['mi'],'end_measure':b['mi'],'tstamp2':endpoint,'text':a['text'],'source_dash_start':str(a['local']),'text_anchor_stamp':str(a.get('anchor_stamp',a['stamp']))})
  if opened:raise ValueError('Unclosed source dashes')
 E.register_namespace('',N[1:-1])
 return E.tostring(mr,encoding='unicode'),report

def projected_extenders(xml):
 # A few MusicXML exporters place the end of a zero-length extender before
 # its own word. Retain the word, never attach it to a much later gesture.
 tree=E.fromstring(xml);invalid=[];duplicates=[]
 for p in tree.findall('part'):
  opened={};div=F(1);stream=[]
  for m in p.findall('measure'):
   cursor=F(0)
   for n in m:
    if n.tag=='attributes':div=F(n.findtext('divisions',str(div)))
    elif n.tag in ('backup','forward'):cursor+=(1 if n.tag=='forward' else -1)*F(n.findtext('duration'))/div
    elif n.tag=='note' and n.find('chord') is None and n.find('grace') is None:cursor+=F(n.findtext('duration','0'))/div
    elif n.tag=='direction':
     for group in n.findall('direction-type'):
      for dash in group.findall('dashes'):
       stream.append(((int(m.get('number')),cursor+F(n.findtext('offset','0'))/div),dash.get('type')!='stop',(n.findtext('staff','1'),dash.get('number','1')),m,n,group,dash))
  for row in sorted(stream,key=lambda item:item[:2]):
   pos,_,key,m,n,group,dash=row
   if dash.get('type')=='start':
    if key in opened:invalid.append(opened[key])
    opened[key]=row
   elif dash.get('type')=='stop':
    if key not in opened:invalid.append(row)
    else:opened.pop(key)
  invalid.extend(opened.values())
 report=duplicates
 for (mi,local),_,key,m,n,g,d in invalid:
  report.append(dict(part=next(x.get('id') for x in tree.findall('part') if m in x),measure=mi,offset=str(local),staff=key[0],kind=d.get('type'),reason='no positive-length pair'))
  g.remove(d)
  if not len(g):n.remove(g)
  if not n.findall('direction-type') and n.find('sound') is None:m.remove(n)
 # Exact duplicate words in different source layers collide on import.
 for p in tree.findall('part'):
  div=F(1)
  for m in p.findall('measure'):
   seen={};cursor=F(0)
   for n in list(m):
    if n.tag=='attributes':div=F(n.findtext('divisions',str(div)))
    elif n.tag in ('backup','forward'):cursor+=(1 if n.tag=='forward' else -1)*F(n.findtext('duration'))/div
    elif n.tag=='note' and n.find('chord') is None and n.find('grace') is None:cursor+=F(n.findtext('duration','0'))/div
    elif n.tag=='direction' and n.find('direction-type/words') is not None:
     word=n.find('direction-type/words')
     key=(cursor+F(n.findtext('offset','0'))/div,n.findtext('staff','1'),n.get('placement'),word.text,tuple(sorted(word.attrib.items())))
     if key in seen:
      previous=seen[key]
      empty=lambda d:len(d.findall('direction-type'))==1 and len(d.find('direction-type'))==1 and d.find('sound') is None
      if empty(previous) or empty(n):
       victim=previous if empty(previous) else n
       m.remove(victim)
       duplicates.append(dict(part=p.get('id'),measure=m.get('number'),word=word.text,reason='same printed direction, staff, position and style'))
       if victim is n:continue
     seen[key]=n
 return E.tostring(tree,encoding='unicode'),report
