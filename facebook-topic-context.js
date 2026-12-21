(() => {
 "use strict";
 const slots=[...document.querySelectorAll("[data-facebook-context]")];if(!slots.length)return;
 const themes={policy_legal:["Közpolitika / jog","Policy / legal"],humanitarian:["Humanitárius témák","Humanitarian themes"],border_security:["Határbiztonság","Border security"]};
 const platforms=["x","reddit","mastodon","telegram"], names=["X","Reddit","Mastodon","Telegram"];
 const commonPlatforms=["facebook",...platforms], commonNames=["Facebook",...names];
 const t=(hu,en)=>document.documentElement.lang==="en"?en:hu;
 const e=(tag,txt)=>{const a=document.createElement(tag);if(txt!==undefined)a.textContent=txt;return a;};
 let data=null,state="loading",history=null,busy=false;
 const chartInstances=new Map();
 const COLORS=["#1877f2"];
 function drawChart(root,labels,datasets,type="bar"){
   if(typeof Chart==="undefined")return;
   const box=e("div");box.className="chart-container";box.style.height="230px";
   const canvas=e("canvas");box.append(canvas);root.append(box);
   chartInstances.set(root,new Chart(canvas,{type,data:{labels,datasets},options:{responsive:true,maintainAspectRatio:false,animation:false,plugins:{legend:{display:true,position:"bottom"}},scales:{y:{beginAtZero:true,ticks:{precision:0}}}}}));
 }
 function historyRows(h){
   if(h?.schema_version!==1||h.platform!=="facebook"||h.status!=="OK"||h.aggregation_scope!=="bounded_sample"||h.representative_sample!==false||!Array.isArray(h.daily_history))return null;
   const rows=h.daily_history;
   if(!rows.every(r=>typeof r.day==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(r.day)&&number(r.rows_received)&&number(r.usable_text_rows)&&number(r.migration_keyword_matches)&&r.migration_keyword_matches<=r.usable_text_rows&&r.usable_text_rows<=r.rows_received))return null;
   if(new Set(rows.map(r=>r.day)).size!==rows.length)return null;
   return [...rows].sort((a,b)=>a.day.localeCompare(b.day));
 }
 const number=x=>Number.isSafeInteger(x)&&x>=0;
 const display=v=>number(v)?v.toLocaleString(document.documentElement.lang==="en"?"en-GB":"hu-HU"):"—";
 const stamp=x=>Number.isFinite(Date.parse(x))?new Date(x).toLocaleString(document.documentElement.lang==="en"?"en-GB":"hu-HU",{timeZone:"UTC",dateStyle:"short",timeStyle:"short"})+" UTC":"—";
 function valid(d){
   if(!d||d.schema_version!==1) return false;
   if(d.status==="NO_DATA")return true;
   return d.status==="OK"&&d.method==="related_theme_context_v1"&&d.narrative_identity_matched===false&&d.publication_order_inferred===false&&d.representative_sample===false&&
     number(d.facebook_migration_matches)&&number(d.facebook_usable)&&d.facebook_migration_matches<=d.facebook_usable&&
     Array.isArray(d.themes)&&d.themes.length===3&&new Set(d.themes.map(r=>r.theme)).size===3&&
     d.themes.every(r=>Object.hasOwn(themes,r.theme)&&number(r.facebook_hits)&&r.facebook_hits<=d.facebook_migration_matches&&number(r.existing_narrative_clusters)&&platforms.every(p=>number(r.other_platform_topic_posts?.[p])&&number(d.other_platform_cell_posts?.[p])&&r.other_platform_topic_posts[p]<=d.other_platform_cell_posts[p]));
 }
 // The numerator and denominator are already published aggregate counts.
 // A missing denominator is never a measured zero. Ratios are descriptive only.
 function observation(d,theme,platform){
   const facebook=platform==="facebook";
   const base=facebook?d.facebook_usable:d.other_platform_cell_posts[platform];
   const count=facebook?theme.facebook_hits:theme.other_platform_topic_posts[platform];
   if(!number(base)||!number(count)||count>base||base===0)return null;
   return {count,base,small:base<30,share:100*count/base};
 }
 function ratioText(obs){
   if(!obs)return "—";
   const counts=display(obs.count)+" / "+display(obs.base);
   // Show the ratio, but suppress percentages for small observed samples.
   return obs.small?counts+" · "+t("kis minta","small sample"):
      counts+" ("+obs.share.toLocaleString(document.documentElement.lang==="en"?"en-GB":"hu-HU",{maximumFractionDigits:1})+"%)";
 }
 function commonMatrix(d,root,narrative){
   const wrap=e("div");wrap.className="table-wrap";wrap.style.overflowX="auto";
   const table=e("table");table.setAttribute("aria-label",t("Ötplatformos tematikus összevetés","Five-platform thematic comparison"));
   const thead=e("thead"),head=e("tr");
   [t("Kapcsolódó téma","Related theme"),...commonNames,...(narrative?[t("Meglévő narratívacsoportok (nem Facebook)","Existing narrative clusters (not Facebook)")]:[])].forEach(v=>head.append(e("th",v)));
   thead.append(head);table.append(thead);const body=e("tbody"),base=e("tr");
   base.append(e("th",t("Megfigyelt nevező","Observed denominator")));
   for(const p of commonPlatforms){
     const n=p==="facebook"?d.facebook_usable:d.other_platform_cell_posts[p];
     base.append(e("td",n>0?display(n)+(n<30?" · "+t("kis minta","small sample"):""):"—"));
   }
   if(narrative)base.append(e("td","—"));
   body.append(base);
   for(const theme of d.themes){
     const row=e("tr");row.append(e("th",t(...themes[theme.theme])));
     for(const p of commonPlatforms)row.append(e("td",ratioText(observation(d,theme,p))));
     if(narrative)row.append(e("td",display(theme.existing_narrative_clusters)));
     body.append(row);
   }
   table.append(body);wrap.append(table);root.append(wrap);
   const p=e("p",t("Találat / megfigyelt nevező. Facebook: értékelhető szöveg az utolsó mintában; más platformok: a közzétett regionális aggregátum rekordjai a jelzett naptári ablakban. A százalék csak az adott megfigyelt adathalmaz leírása, nem platformok közötti aktivitási arány. 30 alatti nevezőnél csak darabszámot mutatunk; ez tájékoztató küszöb. A témák átfedhetik egymást.","Hits / observed denominator. Facebook: usable text in the latest sample; other platforms: records in the published regional aggregates in the stated calendar window. Percentages describe the observed data only, not comparative platform activity. Below 30 observations, display counts only; this is an indicative threshold. Themes may overlap."));
   p.className="v162-method";root.append(p);
 }
 function render(){
   for(const root of slots){
     chartInstances.get(root)?.destroy();chartInstances.delete(root);
     root.replaceChildren();
     const narrative=root.dataset.facebookContext==="narrative";
     const h=e("h3",narrative?t("Ötplatformos tematikus narratívakörnyezet","Five-platform thematic narrative context"):t("Ötplatformos tematikus összevetés","Five-platform thematic comparison"));root.append(h);
     if(state!=="ready"||data.status==="NO_DATA"){
       root.append(e("p",state==="loading"?t("Betöltés…","Loading…"):t("Nincs elérhető összevetés. Ez nem nulla aktivitás.","No comparison available. This is not zero activity.")));continue;
     }
     const d=data;
     const row=e("p",t("Facebook-minta: ","Facebook sample: ")+stamp(d.facebook_sample_at)+" · "+display(d.facebook_migration_matches)+"/"+display(d.facebook_usable)+" "+t("migrációs találat / értékelhető szöveg","migration matches / usable text"));row.className="v162-method";root.append(row);
     const window=e("p",t("Kapcsolódó UTC naptári napok: ","Related calendar days (UTC): ")+d.window_start_utc_day+" – "+d.window_end_utc_day+" · "+t("Más platformok exportja: ","Other platform export: ")+stamp(d.regional_generated_at)+" · "+t("Narratívaexport: ","Narrative export: ")+stamp(d.narrative_generated_at));window.className="v162-method";root.append(window);
     commonMatrix(d,root,narrative);
     if(narrative){
       root.append(e("h4",t("Facebook migrációs mintatalálatok időben","Facebook migration sample matches over time")));
       const rows=history;
       if(rows?.length){
         drawChart(root,rows.map(r=>r.day),[{label:t("Migrációs kulcsszó-találat","Migration keyword matches"),data:rows.map(r=>r.migration_keyword_matches),backgroundColor:COLORS[0],borderColor:COLORS[0]}]);
         const p=e("p",t("Mintavételi napok (UTC), nem közzétételi napok. Átfedő minták; nem adhatók össze. Nem narratívacsoportok vagy igazolt terjedés.","Sampling days (UTC), not publication days. Overlapping samples; do not sum. Not narrative groups or verified propagation."));p.className="v162-method";root.append(p);
         const methods=new Set(rows.map(r=>typeof r.classification_method==="string"?r.classification_method:"unknown"));
         if(methods.size>1||methods.has("unknown")){
           const m=e("p",t("A történetben eltérő vagy ismeretlen besorolási módszerek szerepelnek. A találatszámok változása nem feltétlenül tartalmi trend.","The history includes different or unknown classification methods. Changes in hit counts are not necessarily content trends."));m.className="v162-method";root.append(m);
         }
       }else root.append(e("p",t("Nincs elérhető mintatörténet.","Sample history unavailable.")));
     }
     const note=e("p",t("Kapcsolódó, nem azonos kategóriák. A Facebook kis kulcsszavas mintáját nem adjuk hozzá a többi platform bejegyzéseihez vagy narratívacsoportjaihoz; nincs igazolt konkrét narratívaegyezés vagy terjedési sorrend. A dátumablak naptári napokra kerekített, a többi export korábbi vagy részleges lehet. — = nincs értékelhető adat.","Related, not identical categories. The small Facebook keyword sample is not added to other post or narrative counts; no verified narrative match or propagation order. Date window is rounded to calendar days; other exports may be older or partial. — = unavailable."));
     note.className="v162-method";root.append(note);
     if(number(d.regional_export_omitted_cells_posts)&&d.regional_export_omitted_cells_posts>0){const n=e("p",t("A regionális export teljes vizsgált időszakában kihagyott rekordok száma: ","Records omitted across the regional export's full time range: ")+display(d.regional_export_omitted_cells_posts));n.className="v162-method";root.append(n);}
   }
 }
 new MutationObserver(render).observe(document.documentElement,{attributes:true,attributeFilter:["lang"]});
 async function refresh(){
   if(busy)return;busy=true;
   const json=async path=>{const r=await fetch(path,{cache:"no-cache",signal:AbortSignal.timeout(15000)});if(!r.ok)throw Error("HTTP");return r.json();};
   const [context,aggregate]=await Promise.allSettled([json("./facebook-topic-context.json"),json("./facebook-aggregate.json")]);
   data=context.status==="fulfilled"&&valid(context.value)?context.value:null;
   history=aggregate.status==="fulfilled"?historyRows(aggregate.value):null;
   state=data?"ready":"error";busy=false;render();
 }
 render();refresh();
 document.getElementById("refreshButton")?.addEventListener("click",refresh);
 setInterval(()=>{if(!document.hidden)refresh()},300000);
})();
