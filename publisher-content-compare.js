/* Local-only comparison of authorized public editorial/institutional publications.
   Does not access accounts, post URLs, external APIs, or personal identifiers. */
(() => {
  "use strict";
  const platforms=["facebook","x","reddit","mastodon","telegram"];
  const display={facebook:"Facebook",x:"X",reddit:"Reddit",mastodon:"Mastodon",telegram:"Telegram"};
  const kinds=["public_editorial_publisher","public_institutional_publisher"];
  const MAX_BYTES=48000, MAX_RECORDS=100, MAX_CHARS=2500, WINDOW=30;
  const keys=(o,expected)=>o && typeof o==="object"&&!Array.isArray(o)&&Object.keys(o).sort().join("|")===expected.slice().sort().join("|");
  const normalize=s=>s.normalize("NFKC").toLowerCase().replace(/\s+/gu," ").trim();
  const tokens=s=>new Set((normalize(s).replace(/https?:\/\/[^\s]+/gu," ").match(/[\p{L}\p{N}\p{M}]+/gu)||[]).filter(t=>t.length>=2));
  function overlap(a,b) {
    if(a.size<8||b.size<8)return 0;
    let common=0;
    for(const t of a)if(b.has(t))common++;
    return common/(a.size+b.size-common);
  }
  function parseBatch(raw,now=Date.now()){
    if(typeof raw!=="string"||new TextEncoder().encode(raw).length>MAX_BYTES)throw Error("SIZE");
    let obj;try{obj=JSON.parse(raw)}catch{throw Error("JSON")}
    if(!keys(obj,["authorized","scope","records"])||obj.authorized!==true||obj.scope!=="public_publisher_original_publications"||!Array.isArray(obj.records)||obj.records.length<1||obj.records.length>MAX_RECORDS)throw Error("SCOPE");
    if(!Number.isFinite(now))throw Error("DATE");
    const start=new Date(now);start.setUTCHours(0,0,0,0);start.setUTCDate(start.getUTCDate()-WINDOW+1);
    const out=[],seen=new Set();
    for(const r of obj.records){
      if(!keys(r,["platform","source_class","published_at","text"])||!platforms.includes(r.platform)||!kinds.includes(r.source_class)||typeof r.text!=="string"||r.text.trim().length<30||r.text.length>MAX_CHARS)throw Error("RECORD");
      if(typeof r.published_at!=="string"||r.published_at.length>40||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(r.published_at))throw Error("DATE");
      const stamp=Date.parse(r.published_at);
      if(!Number.isFinite(stamp)||stamp>now||stamp<start.getTime())throw Error("DATE");
      const n=normalize(r.text);if(n.length<30)throw Error("RECORD");
      // Deduplicate only identical publication rows, not publications at different recorded times.
      // No source IDs, individuals, raw publication excerpts or row-level results are exposed.
      const key=JSON.stringify([r.platform,stamp,n]);
      if(!seen.has(key)){seen.add(key);out.push({platform:r.platform,day:new Date(stamp).toISOString().slice(0,10),normalized:n,tokens:tokens(n)});}
    }
    return out;
  }
  function compare(raw,seed,origin,now=Date.now()){
    if(typeof seed!=="string"||seed.trim().length<30||seed.length>MAX_CHARS)throw Error("SEED");
    if(origin!==""&&!platforms.includes(origin))throw Error("SEED");
    const rows=parseBatch(raw,now),q=normalize(seed),qt=tokens(q);
    const daily=new Map();
    const bins=Object.fromEntries(platforms.map(p=>[p,{platform:p,total:0,exact:0,similar:0}]));
    for(const row of rows){
      const b=bins[row.platform];b.total++;
      const key=row.day+"|"+row.platform;
      if(!daily.has(key))daily.set(key,{day:row.day,platform:row.platform,total:0,exact:0,similar:0});
      const d=daily.get(key);d.total++;
      if(row.normalized===q){b.exact++;d.exact++;}
      else if(overlap(qt,row.tokens)>=0.8){b.similar++;d.similar++;}
    }
    const items=Object.values(bins);
    return {rows:items,timeline:[...daily.values()].sort((a,b)=>a.day.localeCompare(b.day)||platforms.indexOf(a.platform)-platforms.indexOf(b.platform)),total:rows.length,exact:items.reduce((a,b)=>a+b.exact,0),similar:items.reduce((a,b)=>a+b.similar,0),origin,
      samePlatform:origin?items.find(r=>r.platform===origin).exact+items.find(r=>r.platform===origin).similar:null,
      otherPlatforms:origin?items.filter(r=>r.platform!==origin).reduce((a,r)=>a+r.exact+r.similar,0):null,
      verifiedReshares:null,platformsWithMatches:items.filter(r=>r.exact+r.similar>0).length,
      distinctPublishers:null,seedInSamplePossible:true,similarity:"token_set_jaccard_0.8",translatedMatchesNotSupported:true};
  }
  if(typeof module==="object"&&module.exports){module.exports={parseBatch,compare,normalize,overlap,tokens};return;}
  const mount=document.getElementById("publisherContentCompareMount");if(!mount)return;
  const el=(tag,txt)=>{const a=document.createElement(tag);if(txt!==undefined)a.textContent=txt;return a;};
  const text=(hu,en)=>document.documentElement.lang==="en"?en:hu;
  const bilingual=(node,hu,en)=>{node.dataset.hu=hu;node.dataset.en=en;node.textContent=text(hu,en);return node;};
  const form=el("form");form.style.cssText="display:grid;gap:10px;margin-top:12px";
  form.append(bilingual(el("p"),"Engedélyezett, nyilvános szerkesztőségi / intézményi publikációk összevetése. A fájl és a szöveg a böngészőben marad, nincs lekérdezés vagy mentés.","Compare authorized public editorial/institutional publications. The file and text remain in your browser; no network query or persistence."));
  const label=el("label");label.htmlFor="publisherCompareSeed";bilingual(label,"Vizsgált kiadói szöveg (30–2500 karakter)","Publisher text to compare (30–2500 characters)");
  const seed=el("textarea");seed.id=label.htmlFor;seed.rows=5;seed.required=true;seed.minLength=30;seed.maxLength=2500;seed.style.cssText="width:100%;resize:vertical;box-sizing:border-box;padding:.6rem;border:1px solid #d5e0e8;border-radius:8px;font:inherit";
  form.append(label,seed);
  const pl=el("label");pl.htmlFor="publisherComparePlatform";bilingual(pl,"Kiinduló platform (opcionális)","Starting platform (optional)");
  const origin=el("select");origin.id=pl.htmlFor;const first=el("option");first.value="";bilingual(first,"Nincs megadva","Not specified");origin.append(first);for(const p of platforms){const o=el("option",display[p]);o.value=p;origin.append(o);}form.append(pl,origin);
  const fl=el("label");fl.htmlFor="publisherCompareBatch";bilingual(fl,"Engedélyezett kiadói JSON-minta (legfeljebb 100 rekord, 48 kB, utolsó 30 UTC-nap)","Authorized publisher JSON sample (up to 100 records, 48 kB, last 30 UTC days)");
  const file=el("input");file.type="file";file.id=fl.htmlFor;file.accept=".json,application/json";form.append(fl,file);
  const connect=bilingual(el("button"),"Helyi fájl összekapcsolása (automatikus újraolvasás)","Connect local file (automatic reread)");connect.type="button";connect.className="secondary-btn";
  if(typeof window.showOpenFilePicker==="function"&&window.isSecureContext)form.append(connect);
  const sourceStatus=el("p");sourceStatus.setAttribute("role","status");sourceStatus.style.cssText="margin:0;color:#315b70";form.append(sourceStatus);
  const confirmLabel=el("label");confirmLabel.style.cssText="display:flex;align-items:flex-start;gap:.5rem";
  const auth=el("input");auth.type="checkbox";auth.required=true;auth.style.cssText="width:16px!important;height:16px!important;min-width:16px!important;flex:0 0 16px;margin:2px 0 0!important;padding:0!important";confirmLabel.append(auth,bilingual(el("span"),"A szöveg és a minta jogszerűen használható, nyilvános kiadói publikációkat tartalmaz, személyes fiókok vagy csoportok adatai nélkül.","The text and sample are authorized public publisher material, without personal-account or group data."));form.append(confirmLabel);
  const controls=el("div");controls.style.cssText="display:flex;flex-wrap:wrap;gap:8px";
  const run=bilingual(el("button"),"Összehasonlítás","Compare");run.type="submit";run.className="secondary-btn";
  const clear=bilingual(el("button"),"Keresés törlése","Clear search");clear.type="button";clear.className="secondary-btn";
  const detach=bilingual(el("button"),"Minta leválasztása","Disconnect sample");detach.type="button";detach.className="secondary-btn";
  controls.append(run,clear,detach);form.append(controls);
  const result=el("div");result.setAttribute("role","status");result.setAttribute("aria-live","polite");result.style.cssText="margin:.75rem 0";mount.append(form,result);
  let generation=0,last=null,error=null,rawSample=null,handle=null,sourceError=false,busy=false;
  async function readSample(f){
    if(!f||f.size>MAX_BYTES)throw Error("SIZE");
    const raw=await f.text();parseBatch(raw);return raw;
  }
  function status(){
    run.disabled=busy||!rawSample;
    connect.disabled=busy;
    file.disabled=busy;
    detach.disabled=!busy&&!rawSample&&!handle&&!sourceError;
    clear.disabled=busy;
    sourceStatus.textContent=busy?text("Minta ellenőrzése…","Checking sample…"):
      sourceError?text("Nem sikerült betölteni a mintát. Válassz jogosult, érvényes JSON-fájlt.","Could not load sample. Select a valid authorized JSON file."):
      rawSample?(handle?text("Helyi kapcsolat aktív: minden kereséskor újraolvassa a fájlt.","Local connection active: file reread for each search."):text("Minta betöltve: az oldal bezárásáig újra használható.","Sample loaded: reusable until this page is closed.")):
      text("Nincs adatforrás csatlakoztatva. Válassz helyi mintát.","No data source connected. Select a local sample.");
  }
  async function attach(f,localHandle=null){
    const n=++generation;rawSample=null;handle=null;sourceError=false;last=null;error=null;auth.checked=false;busy=true;show();status();
    try{const raw=await readSample(f);if(n!==generation)return;rawSample=raw;handle=localHandle;}
    catch{if(n===generation){sourceError=true;file.value="";}}
    finally{if(n===generation){busy=false;status();}}
  }
  file.addEventListener("change",()=>{const f=file.files?.[0];if(f)void attach(f);});
  connect.addEventListener("click",async()=>{
    try{
      const [h]=await window.showOpenFilePicker({multiple:false,types:[{description:"JSON",accept:{"application/json":[".json"]}}]});
      if(!h)return;
      file.value="";await attach(await h.getFile(),h);
    }catch(e){if(e?.name!=="AbortError"){generation++;rawSample=null;handle=null;auth.checked=false;last=null;error=null;sourceError=true;busy=false;file.value="";show();status();}}
  });
  function show(){
    result.replaceChildren();
    if(error){result.append(el("p",text("A minta vagy a szöveg érvénytelen. Ellenőrizd a jogosultságot, a JSON-sémát, a méretet és a 30 napos időablakot.","Invalid sample or text. Check authorization, JSON schema, size and 30-day window.")));return;}
    if(!last)return;
    const r=last;result.append(el("strong",text("Vizsgált mintarekordok: ","Sample records: ")+r.total));
    const wrap=el("div");wrap.style.overflowX="auto";
    const table=el("table");const head=el("thead"),hr=el("tr");
    for(const h of [["Platform","Platform"],["Minta","Sample"],["Pontos szövegegyezés","Exact text match"],["Lexikai hasonlóság","Lexical similarity"]])hr.append(el("th",text(...h)));
    head.append(hr);table.append(head);const tbody=el("tbody");
    for(const b of r.rows){const row=el("tr");for(const v of [display[b.platform],b.total,b.total?b.exact:"—",b.total?b.similar:"—"])row.append(el("td",String(v)));tbody.append(row);}table.append(tbody);wrap.append(table);result.append(wrap);
    if(r.origin)result.append(el("p",text("Egyezésjelöltek a kiinduló platformon: ","Candidate matches on starting platform: ")+r.samePlatform+" · "+text("Más platformon: ","Other platforms: ")+r.otherPlatforms));
    result.append(el("strong",text("Idővonal – publikációs nap, UTC","Timeline – publication day, UTC")));
    const tw=el("div");tw.style.overflowX="auto";const tt=el("table"),th=el("thead"),tr=el("tr");
    for(const h of [["Nap (UTC)","Day (UTC)"],["Platform","Platform"],["Vizsgált","Sample"],["Pontos","Exact"],["Hasonló","Similar"]])tr.append(el("th",text(...h)));
    th.append(tr);tt.append(th);const tb=el("tbody");
    for(const b of r.timeline){const rr=el("tr");for(const v of [b.day,display[b.platform],b.total,b.exact,b.similar])rr.append(el("td",String(v)));tb.append(rr);}
    tt.append(tb);tw.append(tt);result.append(tw);
    result.append(el("p",text("A napok a mintában szereplő publikációs időmezőket követik. Az azonos napon belüli sorrend nem látható; a napok sorrendje nem bizonyít átvételt vagy terjedési irányt.","Days reflect publication timestamps in the sample. Order within a day is not shown; the order of days does not prove reuse or direction of spread.")));
    result.append(el("p",text("Igazolt továbbosztás: nem mérhető. Egyedi kiadók száma: nem mérhető. A kiinduló bejegyzés is szerepelhet a mintában. A hasonlóság 0,8-as lexikai küszöb, nem fordítás- vagy szemantikai egyezés. A nulla csak a mintában jelent nulla találatot; a — jel azt mutatja, hogy az adott platformról nincs mintarekord.","Verified reshares: not measurable. Unique publishers: not measurable. The starting publication may be included in the sample. Similarity uses a 0.8 lexical threshold, not translation or semantic matching. Zero means no match in the sample only; — means that platform has no sampled records.")));
  }
  clear.addEventListener("click",()=>{generation++;seed.value="";origin.value="";auth.checked=false;last=null;error=null;busy=false;status();show();});
  detach.addEventListener("click",()=>{generation++;form.reset();rawSample=null;handle=null;last=null;error=null;sourceError=false;busy=false;status();show();});
  form.addEventListener("submit",async e=>{
    e.preventDefault();if(busy)return;
    const n=++generation;last=null;error=null;busy=true;status();
    result.textContent=text("Összehasonlítás…","Comparing…");
    try{
      if(!auth.checked||!rawSample)throw Error("SCOPE");
      const seedText=seed.value,platform=origin.value;
      const current=handle?await readSample(await handle.getFile()):rawSample;
      if(n!==generation)return;
      const v=compare(current,seedText,platform);if(n!==generation)return;
      rawSample=current;sourceError=false;last=v;
    }catch{if(n!==generation)return;error=true;}
    finally{if(n===generation){busy=false;status();show();}}
  });
  new MutationObserver(()=>{show();status();}).observe(document.documentElement,{attributes:true,attributeFilter:["lang"]});
  status();
})();
