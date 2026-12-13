import fs from 'node:fs/promises';import path from 'node:path';import os from 'node:os';import {spawn} from 'node:child_process';import {pathToFileURL} from 'node:url';import {connectCdp} from './cdp-transport.mjs';
const [html,out,chrome]=process.argv.slice(2),profile=await fs.mkdtemp(path.join(os.tmpdir(),'score-review-'));let client;
const child=spawn(chrome,['--headless','--remote-debugging-address=127.0.0.1','--remote-debugging-port=0',`--user-data-dir=${profile}`,'--no-first-run','--disable-background-networking','about:blank'],{stdio:'ignore'});
try{let endpoint;for(let i=0;i<200;i++){try{const[p,u]=(await fs.readFile(path.join(profile,'DevToolsActivePort'),'utf8')).trim().split('\n');endpoint=`ws://127.0.0.1:${p}${u}`;break;}catch{await new Promise(r=>setTimeout(r,50));}}
client=await connectCdp({url:endpoint,timeoutMs:60000});const{targetId}=await client.send('Target.createTarget',{url:'about:blank'});const{sessionId}=await client.send('Target.attachToTarget',{targetId,flatten:true});const send=(m,p={})=>client.send(m,p,{sessionId});await send('Page.navigate',{url:pathToFileURL(path.resolve(html)).href});
const href=pathToFileURL(path.resolve(html)).href;
for(let i=0;;i++){
 const r=await send('Runtime.evaluate',{expression:'location.href==='+JSON.stringify(href)+' && document.readyState==="complete"',returnByValue:true});
 if(r.result.value)break;
 if(i>=299)throw Error('Review page did not load');
 await new Promise(r=>setTimeout(r,100));
}
const ready=await send('Runtime.evaluate',{expression:'document.fonts.ready.then(()=>Promise.all(Array.from(document.images).map(i=>i.decode())))',awaitPromise:true});
if(ready.exceptionDetails)throw Error('Review illustrations did not decode');
// Stream the PDF. A single multi-megabyte WebSocket message can exceed
// the decompression limit on a remote headless browser.
const {stream}=await send('Page.printToPDF',{printBackground:true,preferCSSPageSize:true,transferMode:'ReturnAsStream'});
const chunks=[];
try{
 for(;;){
  const {data,base64Encoded,eof}=await send('IO.read',{handle:stream,size:65536});
  chunks.push(Buffer.from(data,base64Encoded?'base64':'utf8'));
  if(eof)break;
 }
}finally{await send('IO.close',{handle:stream});}
const pdf=Buffer.concat(chunks);
if(pdf.subarray(0,5).toString()!=='%PDF-'||!pdf.subarray(-32).includes('%%EOF'))throw Error('Incomplete review PDF');
await fs.writeFile(out,pdf);
}finally{try{await client?.send('Browser.close')}catch{}client?.close();child.kill();await new Promise(r=>setTimeout(r,300));await fs.rm(profile,{recursive:true,force:true});}
