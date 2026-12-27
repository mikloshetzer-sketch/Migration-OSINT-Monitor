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
    const bins=Object.fromEntries(platforms.map(p=>[p,{platform:p,total:0,exact:0,similar:0}]));
    for(const row of rows){
      const b=bins[row.platform];b.total++;
      if(row.normalized===q)b.exact++;
      else if(overlap(qt,row.tokens)>=0.8)b.similar++;
    }
    const items=Object.values(bins);
    return {rows:items,total:rows.length,exact:items.reduce((a,b)=>a+b.exact,0),similar:items.reduce((a,b)=>a+b.similar,0),origin,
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
  const file=el("input");file.type="file";file.id=fl.htmlFor;file.accept=".json,application/json";file.required=true;form.append(fl,file);
  const confirmLabel=el("label");confirmLabel.style.cssText="display:flex;align-items:flex-start;gap:.5rem";
  const auth=el("input");auth.type="checkbox";auth.required=true;confirmLabel.append(auth,bilingual(el("span"),"A szöveg és a minta jogszerűen használható, nyilvános kiadói publikációkat tartalmaz, személyes fiókok vagy csoportok adatai nélkül.","The text and sample are authorized public publisher material, without personal-account or group data."));form.append(confirmLabel);
  const controls=el("div");controls.style.cssText="display:flex;flex-wrap:wrap;gap:8px";
  const run=bilingual(el("button"),"Összehasonlítás","Compare");run.type="submit";run.className="secondary-btn";
  const clear=bilingual(el("button"),"Törlés","Clear");clear.type="button";clear.className="secondary-btn";controls.append(run,clear);form.append(controls);
  const result=el("div");result.setAttribute("role","status");result.setAttribute("aria-live","polite");result.style.cssText="margin:.75rem 0";mount.append(form,result);
  let generation=0,last=null,error=null;
  function show(){
    result.replaceChildren();
    if(error){result.append(el("p",text("A minta vagy a szöveg érvénytelen. Ellenőrizd a jogosultságot, a JSON-sémát, a méretet és a 30 napos időablakot.","Invalid sample or text. Check authorization, JSON schema, size and 30-day window.")));return;}
    if(!last)return;
    const r=last;result.append(el("strong",text("Vizsgált mintarekordok: ","Sample records: ")+r.total));
    const wrap=el("div");wrap.style.overflowX="auto";
    const table=el("table");const head=el("thead"),hr=el("tr");
    for(const h of [["Platform","Platform"],["Minta","Sample"],["Pontos szövegegyezés","Exact text match"],["Lexikai hasonlóság","Lexical similarity"]])hr.append(el("th",text(...h)));
    head.append(hr);table.append(head);const tbody=el("tbody");
    for(const b of r.rows){const row=el("tr");for(const v of [display[b.platform],b.total,b.exact,b.similar])row.append(el("td",String(v)));tbody.append(row);}table.append(tbody);wrap.append(table);result.append(wrap);
    if(r.origin)result.append(el("p",text("Egyezésjelöltek a kiinduló platformon: ","Candidate matches on starting platform: ")+r.samePlatform+" · "+text("Más platformon: ","Other platforms: ")+r.otherPlatforms));
    result.append(el("p",text("Igazolt továbbosztás: nem mérhető. Egyedi kiadók száma: nem mérhető. A kiinduló bejegyzés is szerepelhet a mintában. A hasonlóság 0,8-as lexikai küszöb, nem fordítás- vagy szemantikai egyezés. Nulla csak a feltöltött mintában jelenti, hogy nem volt találat.","Verified reshares: not measurable. Unique publishers: not measurable. The starting publication may be included in the sample. Similarity uses a 0.8 lexical threshold, not translation or semantic matching. Zero means no match in the uploaded sample only.")));
  }
  clear.addEventListener("click",()=>{generation++;form.reset();last=null;error=null;run.disabled=false;show();});
  form.addEventListener("submit",async e=>{
    e.preventDefault();const n=++generation;last=null;error=null;run.disabled=true;
    result.textContent=text("Összehasonlítás…","Comparing…");
    try{if(!auth.checked||!file.files?.[0]||file.files[0].size>MAX_BYTES)throw Error("SIZE");const f=file.files[0],seedText=seed.value,platform=origin.value;const raw=await f.text();const v=compare(raw,seedText,platform);if(n!==generation)return;last=v;}
    catch{if(n!==generation)return;error=true;}
    finally{if(n===generation){run.disabled=false;show();}}
  });
  new MutationObserver(show).observe(document.documentElement,{attributes:true,attributeFilter:["lang"]});
})();
