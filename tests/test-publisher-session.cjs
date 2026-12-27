const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");
class Element {
  constructor(tag){this.tagName=tag;this.children=[];this.dataset={};this.style={};this.events={};this.value="";this.checked=false;this.disabled=false;this.files=[];this.ownText="";}
  append(...nodes){this.children.push(...nodes);}
  replaceChildren(...nodes){this.children=nodes;this.ownText="";}
  set textContent(value){this.ownText=value;this.children=[];}
  get textContent(){return this.ownText+this.children.map(n=>n.textContent).join(" ");}
  setAttribute(){}
  addEventListener(name,fn){this.events[name]=fn;}
  reset(){for(const n of walk(this)){if(["input","textarea","select"].includes(n.tagName)){n.value="";n.checked=false;n.files=[];}}}
}
function* walk(node){yield node;for(const c of node.children)yield* walk(c);}
const get=(root,cb)=>[...walk(root)].find(cb);
const mockFile=raw=>({size:Buffer.byteLength(raw),text:async()=>raw});
const seed="A public library publishes its annual report and proposes additional reading services for the community.";
const other="A city council announced an updated budget for road improvements and public lighting.";
const make=(platform,text,days)=>({platform,text,source_class:"public_institutional_publisher",published_at:new Date(Date.now()-days*86400000).toISOString()});
const batch=records=>JSON.stringify({authorized:true,scope:"public_publisher_original_publications",records});
const mount=new Element("div"),doc={documentElement:{lang:"hu"},createElement:tag=>new Element(tag),getElementById:()=>mount};
let current=batch([make("facebook",seed,2)]);
let handle={getFile:async()=>mockFile(current)};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../publisher-content-compare.js"),"utf8"),{
  document:doc,window:{isSecureContext:true,showOpenFilePicker:async()=>[handle]},TextEncoder,MutationObserver:class{observe(){}}
});
const getButton=hu=>get(mount,n=>n.tagName==="button"&&n.dataset.hu===hu);
const connect=getButton("Helyi fájl összekapcsolása (automatikus újraolvasás)");
const run=getButton("Összehasonlítás"),clear=getButton("Keresés törlése"),detach=getButton("Minta leválasztása");
const file=get(mount,n=>n.type==="file"),auth=get(mount,n=>n.type==="checkbox"),seedInput=get(mount,n=>n.tagName==="textarea"),form=get(mount,n=>n.tagName==="form");
const submit=()=>form.events.submit({preventDefault(){}});
const click=n=>n.events.click();
const tick=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  assert.equal(run.disabled,true);
  file.files=[mockFile(batch([make("facebook",seed,2),make("x",seed,1),make("reddit",other,1)]))];
  file.events.change();await tick();
  assert.equal(run.disabled,false);
  seedInput.value=seed;auth.checked=true;await submit();
  assert.match(mount.textContent,/Vizsgált mintarekordok: 3/);
  assert.match(mount.textContent,/Idővonal/);
  click(clear);assert.equal(run.disabled,false);assert.equal(seedInput.value,"");assert.equal(auth.checked,false);
  seedInput.value=other;auth.checked=true;await submit();
  assert.match(mount.textContent,/Vizsgált mintarekordok: 3/);
  click(detach);assert.equal(run.disabled,true);assert.doesNotMatch(mount.textContent,/Vizsgált mintarekordok: 3/);
  await click(connect);assert.equal(run.disabled,false);
  seedInput.value=seed;auth.checked=true;await submit();
  assert.match(mount.textContent,/Vizsgált mintarekordok: 1/);
  current=batch([make("facebook",seed,2),make("x",seed,1)]);await submit();
  assert.match(mount.textContent,/Vizsgált mintarekordok: 2/);
  current="invalid";await submit();
  assert.match(mount.textContent,/érvénytelen/);assert.doesNotMatch(mount.textContent,/Vizsgált mintarekordok: 2/);
  click(detach);assert.equal(run.disabled,true);
  console.log("Simulated DOM session tests OK");
})().catch(err=>{console.error(err);process.exitCode=1;});
