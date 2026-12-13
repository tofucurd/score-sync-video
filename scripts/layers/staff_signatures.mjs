// The same optical proportions apply to a text-only margin and to the
// instrument labels which share their space with keys and clefs.
export function installStaffSignatures(actor, scene) {
 const data=scene.staff_signatures;
 const height=new Map((scene.geometry?.staves||[]).map(st=>[st.id,st.height]));
 const ratio=(F,id)=>Math.max(0,Math.min(1,((height.get(id)||720)*F.scale_ceiling-23)/96));
 if(!data){
  let plain=null;
  return {draw(F){
   if(!F.staff_y||!(F.scale_ceiling>0))return;
   if(!plain)plain=Array.from(actor.labels.querySelectorAll('text[data-staff]'),label=>({
    id:label.getAttribute('data-staff'),label,em:Math.max(.1,label.getComputedTextLength()/28)
   }));
   for(const {id,label,em} of plain){
    const center=Number(label.getAttribute('y'))-10;
    const size=Math.min(27+18.5*ratio(F,id),331/em);
    label.setAttribute('font-size',size);
    label.setAttribute('y',center+size*.365);
   }
  },audit(){return {enabled:false}}};
 }
 const NS='http://www.w3.org/2000/svg',options={clef:true,key:true,transposition:true,...data.options};
 const el=(tag,attrs,parent)=>{const n=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs))n.setAttribute(k,v);parent.append(n);return n;};
 const labels=new Map([...actor.labels.querySelectorAll('text')].map(n=>[n.getAttribute('data-staff'),n]));
 const rows=Object.entries(data.staves).map(([id,st])=>{
  const label=labels.get(id);if(!label)throw Error('Signature staff has no native label: '+id);
  label.setAttribute('x',245);label.setAttribute('font-size',25);
  return {id,label,name:label.textContent,events:st.events,index:-2,node:el('g',{'data-signature-staff':id},actor.labels)};
 });
 const glyph=(parent,code,x,y,size)=>{
  if(!data.glyphs[code]?.length)throw Error('Missing native signature glyph: '+code);
  const g=el('g',{transform:`translate(${x} ${y}) scale(${size})`},parent);
  for(const attrs of data.glyphs[code])el('path',{...attrs,fill:'#59645F',stroke:'none'},g);
 };
 let last=[];
 function draw(F){
  last=[];
  for(const row of rows){
   const es=row.events;let lo=0,hi=es.length;
   while(lo<hi){const m=(lo+hi)>>1;if(es[m].q<=F.q+1e-8)lo=m+1;else hi=m;}
   const idx=lo-1,s=es[idx],node=row.node;
   const center=Number(row.label.getAttribute('y'))-10;
   node.setAttribute('transform',`translate(0 ${center})`);
   const change=F.signature_change_q;
   if(change!=null){
    const j=es.findIndex(e=>Math.abs(e.q-change)<1e-7);
    if(j>0){
     const a=es[j-1],b=es[j],fade=F.signature_alpha??1;
     if(a.pitch_label!==b.pitch_label)row.label.style.opacity=Number(row.label.style.opacity)*fade;
     node.style.opacity=Number(F.weights[row.id]||0)*(['sign','line','octave','fifths'].some(k=>a[k]!==b[k])?fade:1);
    }else node.style.opacity=row.label.style.opacity;
   }else node.style.opacity=row.label.style.opacity;
   if(idx!==row.index){
    row.index=idx;node.replaceChildren();
    row.label.textContent=row.name+(s&&options.transposition&&s.pitch_label?`（${s.pitch_label}）`:'');
    row.label.setAttribute('font-size',25);const width=row.label.getComputedTextLength();row.em=Math.max(.1,width/25);if(width>205)row.label.setAttribute('font-size',25*205/width);
    if(s){
     const pitched=['G','F','C'].includes(s.sign),code={G:'E050',F:'E062',C:'E05C',percussion:'E069'}[s.sign];
     if(options.clef){
      if(pitched)for(let k=-2;k<=2;k++)el('line',{x1:260,x2:312,y1:k*5,y2:k*5,stroke:'#A6AAA2','stroke-width':.8},node);
      if(code)glyph(node,code,266,pitched?10-(s.line-1)*5:0,.020);
      if(s.octave)el('text',{x:273,y:s.octave<0?27:-20,'font-size':11,'text-anchor':'middle'},node).textContent=Math.abs(s.octave)===1?'8':'15';
     }
     if(options.key&&pitched&&s.fifths){el('text',{x:326,y:7,'font-size':19},node).textContent=Math.abs(s.fifths);glyph(node,s.fifths>0?'E262':'E260',343,4,.025);}
    }
   }
   if(F.staff_y&&F.scale_ceiling>0){
    // Base all dimensions on the same continuous scale. A long instrument
    // name shrinks locally, never shifting the clef column or adjacent rows.
    const r=ratio(F,row.id);
    const scale=1.04+.46*r,x=358-94*scale-15;
    const size=Math.min(27+18.5*r,(x-19)/row.em);
    row.label.setAttribute('font-size',size);
    row.label.setAttribute('x',x);
    row.label.setAttribute('y',center+size*.365);
    node.setAttribute('transform',`translate(358 ${center}) scale(${scale}) translate(-354 0)`);
   }
   last.push({staff:row.id,q:F.q,state:s||null,label:row.label.textContent});
  }
 }
 return {draw,audit:()=>({enabled:true,layout_mutations:false,staves:last})};
}
