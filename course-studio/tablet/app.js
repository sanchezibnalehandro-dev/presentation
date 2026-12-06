"use strict";
const $=id=>document.getElementById(id);
const screen=!!$("screenImage");
let s=null,connected=false,pending=false,stream=null,clockAt=0,lastSeen=0;
let font=24;
try{font=Math.max(16,Math.min(42,Number(localStorage.getItem("tablet-font"))||24));}catch{}
const loopback=location.hostname==="127.0.0.1";
function buttons(){
 if(screen)return;
 const off=!connected||pending||!s;
 $("prev").disabled=off||s.index===0;
 $("next").disabled=off||s.index===s.total-1;
 $("blackout").disabled=off;
 $("start").disabled=off||s.running;
}
function status(ok,msg){connected=ok;if(!screen)$("status").textContent=msg;buttons()}
function render(v){
 const changed=!s||s.index!==v.index;
 s=v;clockAt=performance.now();
 if(screen){const img=$("screenImage");if(changed)img.src=v.image;img.hidden=v.blackout;return;}
 $("count").textContent=(v.index+1)+" / "+v.total;
 $("blackout").textContent=v.blackout?"Вернуть экран":"Чёрный экран";
 if(changed){
  $("image").src=v.image;$("title").textContent=v.title;$("at").textContent=v.at;
  $("notes").replaceChildren(...v.speech.map(t=>{const p=document.createElement("p");p.textContent=t;return p;}));
  $("notes").scrollTop=0;
  $("action").textContent=v.action?"ДЕЙСТВИЕ · НЕ ЧИТАТЬ\n"+v.action:"";
  $("action").hidden=!v.action;
 }
 buttons();
}
function connect(){
 if(stream)stream.close();
 stream=new EventSource(screen?"/api/screen-events":"/api/events");
 stream.onmessage=e=>{try{lastSeen=Date.now();render(JSON.parse(e.data));status(true,"На связи")}catch{status(false,"Ошибка данных")}};
 stream.addEventListener("heartbeat",()=>{lastSeen=Date.now();status(true,"На связи")});
 stream.onerror=()=>status(false,"Нет связи · переподключение");
}
async function post(path,body){
 const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),5000);
 try{return await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body),cache:"no-store",signal:controller.signal});}finally{clearTimeout(timer)}
}
async function command(op,index){
 if(!s||!connected||pending)return;
 pending=true;buttons();
 try{
  const r=await post("/api/command",{op,index,rev:s.rev});
  if(![200,409].includes(r.status))throw Error();
  const v=await r.json();if(!s||v.rev>=s.rev)render(v);
 }catch{status(false,"Команда не подтверждена");connect()}
 finally{pending=false;buttons()}
}
function step(d){if(s&&s.index+d>=0&&s.index+d<s.total)command("jump",s.index+d)}
function setFont(n){font=Math.max(16,Math.min(42,n));$("notes").style.fontSize=font+"px";$("font").textContent=font;try{localStorage.setItem("tablet-font",font)}catch{}}
async function boot(){
 if(screen){connect();return;}
 setFont(font);
 const token=location.hash.slice(1);
 if(token){
  history.replaceState(null,"",location.pathname);
  try{const r=await post("/api/pair",{token});if(!r.ok)throw Error();}
  catch{status(false,"Не удалось подключиться. Откройте новый QR.");return;}
 }
 try{const r=await fetch("/api/state",{cache:"no-store"});if(!r.ok)throw Error();render(await r.json());}
 catch{status(false,"Нужен приватный QR ведущего");return;}
 if(loopback){$("pair").hidden=false;$("screenLink").hidden=false;}
 connect();
}
if(!screen){
 $("prev").onclick=()=>step(-1);$("next").onclick=()=>step(1);
 $("blackout").onclick=()=>command("blackout");$("start").onclick=()=>command("start");
 $("smaller").onclick=()=>setFont(font-2);$("larger").onclick=()=>setFont(font+2);
 $("togglePreview").onclick=()=>{$("preview").hidden=true;$("showPreview").hidden=false;};
 $("showPreview").onclick=()=>{$("preview").hidden=false;$("showPreview").hidden=true;};
 $("pair").onclick=async()=>{try{const r=await fetch("/api/pair-url");if(!r.ok)throw Error();const v=await r.json();$("qr").replaceChildren();new QRCode($("qr"),{text:v.url,width:240,height:240});$("pairUrl").textContent=v.url;$("pairDialog").showModal();}catch{status(false,"QR недоступен")}};
 $("closePair").onclick=()=>$("pairDialog").close();
 document.addEventListener("keydown",e=>{
  if(e.altKey||e.ctrlKey||e.metaKey||$("pairDialog").open||["INPUT","TEXTAREA","SELECT","BUTTON","A"].includes(e.target.tagName))return;
  if(["ArrowRight","PageDown"," "].includes(e.key)){e.preventDefault();step(1)}
  if(["ArrowLeft","PageUp"].includes(e.key)){e.preventDefault();step(-1)}
 });
 setInterval(()=>{if(s){const sec=s.elapsed+(s.running?Math.floor((performance.now()-clockAt)/1000):0);$("timer").textContent=String(Math.floor(sec/60)).padStart(2,"0")+":"+String(sec%60).padStart(2,"0");}},250);
}
setInterval(()=>{if(connected&&Date.now()-lastSeen>16000){status(false,"Нет связи · переподключение");connect()}},3000);
boot();
