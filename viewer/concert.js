import {renderer,member} from "./stage.js";

const $=id=>document.getElementById(id),canvas=$("view"),msg=$("message");
const shots=[...document.querySelectorAll("nav button")],select=$("member");
const clamp=(v,a,b)=>Math.min(b,Math.max(a,v));
const now=()=>performance.now()/1000;
async function get(path){
 const response=await fetch(path);
 if(!response.ok)throw Error("공연에 연결할 수 없습니다.");
 return response;
}

async function main(){
 const stage=await (await get("stage.json")).json();
 if(stage.demo)$("screen").classList.add("demo");
 const display=renderer(canvas,stage.demo);
 $("title").textContent=stage.title;
 document.title=stage.title+" · Orbit Concert";
 $("room").textContent="●  관람방 연결됨";
 const live=stage.live;
 $("mode").textContent=live?(stage.source==="zed"?"● LIVE · ZED":"● 리허설") :stage.demo?"가상 무대 데모":"3D 리플레이";
 $("help").textContent=(stage.surround?"360° 자유 회전":"정면 기준 좌우 25° · 후면 스캔 부족")+(live?"  /  실시간 3D":"  /  반복 재생");
 const names=stage.demo?["Luna","Nova","Iris"]:Object.keys(stage.tracks);
 names.forEach((name,i)=>select.add(new Option(stage.demo?name:"멤버 "+name,String(i))));
 if(!names.length){
  select.add(new Option("추적 정보 없음")); select.disabled=shots[3].disabled=true;
 }else select.selectedIndex=stage.demo?1:0;
 let offset=0,closed=false,failed=0;
 async function sync(){
  const before=now(),response=await get("clock"),clock=await response.json();
  offset=clock.elapsed-(before+now())/2;
 }
 await sync();
 const sound=$("sound");
 let audio,buffer,playing,anchor=0,mix;
 function route(source){
  source.connect(audio.destination);
  if(audio.createMediaStreamDestination){
   mix??=audio.createMediaStreamDestination();
   source.connect(mix);
  }
 }
 const record=$("record"),duration=$("duration"),save=$("save");
 let recorder,recordTimer,downloadURL;
 function finish(){
  if(recorder?.state==="recording"){
   record.disabled=true;
   recorder.stop();
  }
 }
 if(!canvas.captureStream||!window.MediaRecorder){
  record.disabled=true;duration.textContent="이 브라우저는 녹화를 지원하지 않습니다.";
 }
 record.onclick=()=>{
  if(recorder){finish();return}
  let stream;
  try{
   if(sound.disabled&&!sound.hidden)throw Error("audio loading");
   stream=canvas.captureStream(30);
   const hasSound=Boolean(mix&&(playing||listener));
   if(hasSound)stream.addTrack(mix.stream.getAudioTracks()[0].clone());
   const types=hasSound?["video/webm;codecs=vp8,opus","video/webm","video/mp4"]:["video/webm;codecs=vp8","video/webm","video/mp4"];
   const mimeType=types.find(t=>MediaRecorder.isTypeSupported(t));
   if(!mimeType)throw Error("codec");
   recorder=new MediaRecorder(stream,{mimeType,videoBitsPerSecond:6000000});
   const chunks=[],start=now();
   let failed=false;
   recorder.ondataavailable=e=>{if(e.data.size)chunks.push(e.data)};
   recorder.onerror=()=>{failed=true};
   recorder.onstop=()=>{
    clearInterval(recordTimer);
    stream.getTracks().forEach(t=>t.stop());
    record.disabled=closed;sound.disabled=closed;recorder=null;
    record.setAttribute("aria-pressed","false");
    record.textContent="● 내 시점 녹화";
    if(failed||!chunks.length){duration.textContent="녹화 실패 · 저장 공간을 확인하세요";return}
    if(downloadURL)URL.revokeObjectURL(downloadURL);
    downloadURL=URL.createObjectURL(new Blob(chunks,{type:mimeType}));
    save.href=downloadURL;
    save.download="Orbit-"+new Date().toISOString().replace(/[:.]/g,"-")+(mimeType.includes("mp4")?".mp4":".webm");
    save.hidden=false;save.click();
    duration.textContent="녹화 완료 · "+(hasSound?"음향 포함":"영상만");
   };
   recorder.start(1000);
   sound.disabled=true;
   record.setAttribute("aria-pressed","true");
   record.textContent="■ 녹화 종료";
   function elapsed(){
    const t=Math.floor(now()-start);
    duration.textContent=Math.floor(t/60)+":"+String(t%60).padStart(2,"0")+(hasSound?" · 음향 포함":" · 영상만");
    if(t>=120)finish();
   }
   elapsed();recordTimer=setInterval(elapsed,250);
  }catch{
   stream?.getTracks().forEach(t=>t.stop());recorder=null;
   duration.textContent="녹화를 시작할 수 없습니다.";
  }
 };
 window.addEventListener("pagehide",finish);
 const latency=.42,scheduled=new Set(),frames=[];
 let listener=null;
 sound.hidden=!stage.audio&&!stage.pcmRate;
 async function listen(signal){
  let seq=0,end=0,misses=0;
  try{
   while(!signal.aborted){
    const response=await fetch("sound/"+seq,{signal});
    if(!response.ok)throw Error("audio unavailable");
    const bytes=await response.arrayBuffer();
    if(signal.aborted)return;
    if(!bytes.byteLength){
     if(++misses>=5)throw Error("audio input stopped");
     continue;
    }
    misses=0;
    const header=new DataView(bytes);
    seq=header.getUint32(0,true);
    const stamp=header.getFloat64(4,true);
    const pcm=new Int16Array(bytes,12);
    const clip=audio.createBuffer(1,pcm.length,stage.pcmRate);
    const channel=clip.getChannelData(0);
    for(let i=0;i<pcm.length;i++)channel[i]=pcm[i]/32768;
    const current=audio.currentTime;
    const target=current+stamp+latency-(now()+offset)-(audio.outputLatency||0);
    // Keep consecutive PCM blocks sample-contiguous despite request jitter.
    if(end&&target<end-.095){
     for(const node of scheduled)node.stop();
     end=0;
    }
    const start=end&&Math.abs(target-end)<.095?end:target;
    const skip=Math.max(0,current+.005-start);
    if(skip>=clip.duration||start-current>1)continue;
    const source=audio.createBufferSource();
    source.buffer=clip;route(source);
    scheduled.add(source);
    source.onended=()=>{scheduled.delete(source);source.disconnect()};
    source.start(start+skip,skip);
    end=start+clip.duration;
    sound.dataset.seq=String(seq);
    sound.dataset.lead=String(start-current);
    sound.textContent="Ⅱ 소리 끄기";
   }
  }catch{
   if(!signal.aborted){silence();sound.textContent="음향 재연결"}
  }
 }
 function silence(){
  listener?.abort();listener=null;
  for(const source of scheduled){source.stop();source.disconnect()}
  scheduled.clear();frames.length=0;
  delete sound.dataset.seq;
  if(playing){playing.stop();playing.disconnect();playing=null}
  sound.textContent="♫ 소리 켜기";
  sound.setAttribute("aria-pressed","false");
 }
 function align(){
  if(!audio||!buffer||closed)return;
  silence();
  const start=audio.currentTime+.045;
  const elapsed=now()+offset+.045+(audio.outputLatency||0);
  anchor=elapsed-start;
  playing=audio.createBufferSource();
  playing.buffer=buffer; playing.loop=true;
  route(playing);
  playing.start(start,elapsed%stage.duration);
  sound.textContent="Ⅱ 소리 끄기";
  sound.setAttribute("aria-pressed","true");
 }
 sound.onclick=async()=>{
  if(playing||listener){silence();return}
  sound.disabled=true;
  sound.textContent="음원 준비 중";
  try{
   audio??=new AudioContext();
   await audio.resume();
   if(stage.pcmRate){
    // Some drivers resolve resume() before their audio clock starts ticking.
    const initial=audio.currentTime,deadline=now()+5;
    const warmup=audio.createBufferSource();
    warmup.buffer=audio.createBuffer(1,128,audio.sampleRate);
    warmup.connect(audio.destination);warmup.start();
    while(audio.currentTime===initial&&!closed){
     if(now()>deadline)throw Error("audio clock stopped");
     await new Promise(resolve=>setTimeout(resolve,25));
    }
    warmup.disconnect();
    await sync();
    if(closed)return;
    listener=new AbortController();
    sound.setAttribute("aria-pressed","true");
    listen(listener.signal);
    return;
   }
   if(!buffer)buffer=await audio.decodeAudioData(await (await get("music.wav")).arrayBuffer());
   await sync();
   align();
  }catch{sound.textContent="음원 재시도"}
  finally{sound.disabled=closed}
 };
 window.addEventListener("pagehide",silence);
 const timer=setInterval(async()=>{
  try{
   await sync();failed=0;
   if(playing&&audio.state==="running"){
    const drift=(audio.currentTime+anchor)-(now()+offset+(audio.outputLatency||0));
    if(Math.abs(drift)>.065)align();
   }
  }
  catch{
   if(++failed>=2){
    closed=true;finish();record.disabled=true;silence();sound.disabled=true;clearInterval(timer);$("room").textContent="연결 종료";
    msg.textContent="관람방이 종료되었거나 연결이 끊겼습니다.";
    canvas.width=1;
   }
  }
 },2000);
 let index=1,az=0,el=0,radius=1,manual=false,focus=null;
 const base=stage.radius, demo=stage.demo;
 const yaw=v=>stage.surround?v:clamp(v,-25,25);
 const elevation=v=>clamp(v,stage.surround?-15:stage.el-12,stage.surround?78:stage.el+14);
 const presets=[[0,stage.surround?17:12,demo?2.1:1.3],[0,0,demo?.94:1],
                [stage.surround?32:19,stage.surround?56:14,1.18],[0,3,demo?.62:.7]];
 function set(i){
  if(shots[i].disabled)return;
  index=i;manual=false;
  [az,el,radius]=presets[i];el=elevation(el+stage.el);
  shots.forEach((b,j)=>b.classList.toggle("active",i===j));
 }
 set(1);
 shots.forEach((b,i)=>b.onclick=()=>set(i));
 select.onchange=()=>{focus=null;set(3)};
 const zoom=k=>{radius=clamp(radius*k,.34,3);manual=true};
 $("plus").onclick=()=>zoom(.84);
 $("minus").onclick=()=>zoom(1.19);
 $("reset").onclick=()=>set(index);
 canvas.onwheel=e=>{e.preventDefault();zoom(Math.exp(clamp(e.deltaY,-200,200)*.0015))};
 const pointers=new Map();
 const distance=()=>{const [a,b]=pointers.values();return Math.hypot(a.x-b.x,a.y-b.y)};
 canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);pointers.set(e.pointerId,e)};
 canvas.onpointerup=canvas.onpointercancel=canvas.onlostpointercapture=e=>pointers.delete(e.pointerId);
 canvas.onpointermove=e=>{
  const prev=pointers.get(e.pointerId); if(!prev)return;
  const d=pointers.size===2?distance():0;
  pointers.set(e.pointerId,e);
  if(d)zoom(d/Math.max(1,distance()));
  else{az=yaw(az-(e.x-prev.x)*.35);el=elevation(el+(e.y-prev.y)*.2)}
  manual=true;
 };
 window.onkeydown=e=>{
  if(e.target===select)return;
  if("1234".includes(e.key)&&e.key.length===1)set(+e.key-1);
  if(e.key==="ArrowLeft"||e.key==="ArrowRight"){
   az=yaw(az+(e.key==="ArrowLeft"?-5:5));manual=true;
  }
 };
 const radar=$("radar").getContext("2d");
 function map(){
  radar.clearRect(0,0,300,186);
  radar.strokeStyle="#a998c7";radar.lineWidth=2;radar.setLineDash([5,6]);
  radar.beginPath();radar.ellipse(150,93,118,65,0,0,Math.PI*2);radar.stroke();
  radar.setLineDash([]);radar.fillStyle="#504763";radar.fillRect(99,77,102,32);
  const dots=Math.min(names.length,6);
  for(let i=0;i<dots;i++){
   radar.fillStyle=index===3&&select.selectedIndex===i?"#ff6399":"#fff";
   radar.beginPath();radar.arc(150+(i-(dots-1)/2)*Math.min(30,88/dots),93,5,0,7);radar.fill();
  }
  const a=az*Math.PI/180,x=150+118*Math.sin(a),y=93+65*Math.cos(a);
  radar.strokeStyle=radar.fillStyle="#ff6399";radar.beginPath();radar.moveTo(150,93);
  radar.lineTo(x,y);radar.stroke();radar.beginPath();radar.arc(x,y,10,0,7);radar.fill();
 }
 let incoming=null,received=now(),activeTracks={},heights={},lastSeq=0;
 async function receive(){
  while(!closed){
   try{
    const raw=await (await get("live/"+lastSeq)).arrayBuffer();
    if(!raw.byteLength)continue;
    const n=new DataView(raw).getUint32(0);
    if(n>32768||(raw.byteLength-4-n)%10)throw Error("Invalid data");
    const meta=JSON.parse(new TextDecoder().decode(new Uint8Array(raw,4,n)));
    lastSeq=meta.seq;
    const data={meta,points:new Uint8Array(raw,4+n)};
    if(listener){
     frames.push(data);
     if(frames.length>16)frames.shift();
    }else incoming=data;
    received=now();
   }catch{
    if(!closed)msg.textContent="송출 연결 확인 중…";
    await new Promise(resolve=>setTimeout(resolve,450));
   }
  }
 }
 function updateMembers(tracks){
  const keys=Object.keys(tracks);
  if(names.join(",")===keys.join(","))return;
  const previous=names[select.selectedIndex];
  names.splice(0,names.length,...keys);
  select.replaceChildren();
  names.forEach((name,i)=>select.add(new Option("멤버 "+name,String(i))));
  select.disabled=shots[3].disabled=!names.length;
  if(!names.length)select.add(new Option("추적 대기"));
  if(names.includes(previous))select.selectedIndex=names.indexOf(previous);
  else {
   focus=null;
   if(index===3)set(1);
  }
 }
 if(live){
  $("bar").hidden=true;
  receive();
 }
 const cache=new Map(),pending=new Set();
 let shown=-1,thumbs=false;
 if(!demo){
  $("venue").hidden=false;
  const quality=$("quality");
  quality.onchange=()=>{
   display.smooth(quality.value==="smooth");
   thumbs=false;
  };
  canvas.addEventListener("splatfallback",()=>{
   quality.value="points";
   quality.disabled=true;
   $("help").textContent="이 기기에서는 원본 점으로 표시합니다.";
  });
  const compose=$("compose"),range=$("range"),slider=$("radius");
  function venue(){
   display.venue(range.hidden?0:+slider.value);
   $("meters").textContent=Number(slider.value).toFixed(1)+" m";
   thumbs=false;
  }
  compose.onclick=()=>{
   range.hidden=!range.hidden;
   compose.setAttribute("aria-pressed",String(!range.hidden));
   compose.textContent=range.hidden?"가상 무대 합성":"원본 보기";
   $("screen").classList.toggle("demo",!range.hidden);
   venue();
  };
  slider.oninput=venue;
 }
 function request(i){
  if(cache.has(i)||pending.has(i)||pending.size>=5)return;
  pending.add(i);
  get(i+".bin").then(r=>r.arrayBuffer()).then(data=>{
   if(data.byteLength%10)throw Error("scan");
   cache.set(i,data);
   while(cache.size>40)cache.delete(cache.keys().next().value);
  }).catch(()=>{msg.textContent="스캔 데이터를 받지 못했습니다."}).finally(()=>pending.delete(i));
 }
 function loop(){
  if(closed)return;
  const t=(now()+offset)%stage.duration;
  let frame=demo?Math.floor(t*24):Math.min(stage.count-1,Math.floor(t*stage.fps));
  if(live){
   if(listener){
    const due=now()+offset-latency;
    while(frames.length&&frames[0].meta.t<=due)incoming=frames.shift();
   }
   if(incoming){
    const {meta,points}=incoming;
    incoming=null;
    activeTracks=meta.tracks;heights=meta.heights||{};
    updateMembers(activeTracks);
    display.update(points);
    shown=frame=meta.seq;
    canvas.dataset.sequence=String(shown);
    canvas.dataset.age=String(now()+offset-meta.t);
    msg.textContent=points.length?"":stage.people?"인물 추적 대기 중":"깊이 신호 대기 중";
    $("room").textContent=meta.points.toLocaleString()+" points · "+Math.round(meta.ms)+" ms 변환";
   }
   if(now()-received>1.2){
    if(shown>=0){display.update(new Uint8Array());display.draw({target:[0,0,0],r:base,a:stage.az,e:stage.el},canvas.width,canvas.height);shown=-1}
    msg.textContent="3D 신호 대기 중…";
    $("room").textContent="수신 대기";
   }
  }else if(!demo){
   for(let j=0;j<5;j++)request((frame+j)%stage.count);
   if(!cache.has(frame)&&cache.size){
    const available=[...cache.keys()].sort((a,b)=>((frame-a+stage.count)%stage.count)-((frame-b+stage.count)%stage.count));
    if((frame-available[0]+stage.count)%stage.count<stage.fps*.5)frame=available[0];
    else msg.textContent="다음 프레임을 기다리는 중…";
   }
  }
  if(!live&&frame!==shown&&(demo||cache.has(frame))){
   display.update(demo?t:cache.get(frame));shown=frame;
   msg.textContent=!demo&&!cache.get(frame).byteLength?"이 시점에는 깊이가 없습니다.":"";
  }
  if(shown<0){requestAnimationFrame(loop);return}
  const ratio=Math.min(devicePixelRatio,1.6);
  const w=Math.round(canvas.clientWidth*ratio),h=Math.round(canvas.clientHeight*ratio);
  if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h}
  const id=select.selectedIndex;
  const point=demo?member(t,id):live?activeTracks[names[id]]:stage.tracks[names[id]]?.[shown];
  if(point)focus=focus?focus.map((x,i)=>x+(point[i]-x)*.52):point;
  if(live&&index===3&&!manual&&heights[names[id]]){
   const desired=Math.max(.7,heights[names[id]]*1.82/base);
   radius=Math.max(radius*.95,desired);
  }
  const at=focus||[0,0,0];
  function draw(a,e,r,i){
   display.draw({target:i===3?at:[0,0,0],r:base*r,a:stage.az+a,e},w,h);
  }
  if(!thumbs&&w&&h){
   shots.forEach((button,i)=>{
    if(button.disabled)return;
    const thumb=button.firstElementChild;thumb.width=360;thumb.height=180;
    const [a,e,r]=presets[i];draw(a,elevation(e+stage.el),r,i);
    thumb.getContext("2d").drawImage(canvas,0,0,360,180);
   });
   thumbs=true;
  }
  draw(az,el,radius,index);
  const title=index===3?(!point?"추적 대기":select.selectedOptions[0].text+" 팔로우"):shots[index].textContent;
  $("angle").textContent=title+(manual?"  ·  "+Math.round(((az%360)+540)%360-180)+"°":"");
  $("bar").style.transform="scaleX("+t/stage.duration+")";
  map();requestAnimationFrame(loop);
 }
 loop();
}
main().catch(e=>{msg.textContent=e.message;$("room").textContent="연결 확인 필요"});
