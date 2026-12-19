(() => {
  "use strict";
  const hosts = [...document.querySelectorAll("[data-facebook-sample]")];
  if (!hosts.length) return;
  let doc = null, failed = false, seq = 0;
  const langs = {en:["Angol","English"],ru:["Orosz","Russian"],ar:["Arab","Arabic"],fr:["Francia","French"],es:["Spanyol","Spanish"],other:["Egyéb","Other"],unknown:["Ismeretlen","Unknown"]};
  const topics = {policy_legal:["Közpolitika / jog","Policy / legal"],humanitarian:["Humanitárius","Humanitarian"],public_discourse:["Közéleti vita","Public discourse"],border_security:["Határbiztonság","Border security"]};
  const en = () => document.documentElement.lang.toLowerCase().startsWith("en");
  const t = (hu,english) => en()?english:hu;
  const el = (tag, cls, txt) => {const e=document.createElement(tag);if(cls)e.className=cls;if(txt!==undefined)e.textContent=txt;return e;};
  const n = v => typeof v==="number"&&Number.isFinite(v)?v.toLocaleString(en()?"en-GB":"hu-HU"):"—";
  const pct = (a,b) => b>0?n(Math.round(1000*a/b)/10)+"%":"—";
  const count = v => Number.isInteger(v)&&v>=0&&v<=15;
  function verifySlots(d) {
    if(d.daily_slot_history===undefined)return; // old published exports remain readable
    if(d.daily_slot_method!=="latest_snapshot_per_utc_halfday_v1"||
       d.daily_slot_counts_are_unique_posts!==false||!Array.isArray(d.daily_slot_history)||
       d.daily_slot_history.length>30)throw Error("slot schema");
    const keys=["requested_rows","rows_received","usable_text_rows","migration_keyword_matches"];
    const methods=["multilingual_keyword_screen_v1","shared_migration_lexicon_v2"];
    const seen=new Set();
    for(const day of d.daily_slot_history){
      if(!day||typeof day.day!=="string"||!/^\d{4}-\d{2}-\d{2}$/.test(day.day)||seen.has(day.day))throw Error("slot day");
      seen.add(day.day);
      const samples=[];
      for(const [key,first] of [["morning",true],["evening",false]]){
        const s=day[key];
        if(s===null)continue;
        if(!s||!keys.every(k=>count(s[k]))||s.requested_rows<1||
           s.rows_received>s.requested_rows||s.usable_text_rows>s.rows_received||
           s.migration_keyword_matches>s.usable_text_rows||
           !methods.includes(s.classification_method)||!Number.isFinite(Date.parse(s.generated_at)))throw Error("slot sample");
        const dt=new Date(s.generated_at);
        if(dt.toISOString().slice(0,10)!==day.day||(dt.getUTCHours()<12)!==first)throw Error("slot time");
        samples.push(s);
      }
      const m=[...new Set(samples.map(s=>s.classification_method))].sort();
      if(!samples.length||day.sample_count!==samples.length||
         JSON.stringify(day.classification_methods)!==JSON.stringify(m))throw Error("slot count");
      for(const key of keys){
        const expected=key==="migration_keyword_matches"&&m.length>1?null:samples.reduce((a,s)=>a+s[key],0);
        if(day[key]!==expected)throw Error("slot total");
      }
    }
    if(d.status==="NO_DATA"&&seen.size)throw Error("slot status");
  }
  function verify(d) {
    if(!d||d.platform!=="facebook"||d.schema_version!==1||d.representative_sample!==false||
       d.history_method!=="latest_successful_sample_per_utc_day"||!Array.isArray(d.daily_history)||d.daily_history.length>30)throw Error("schema");
    verifySlots(d);
    if(d.status==="NO_DATA"&&d.latest===null&&d.daily_history.length===0)return;
    const s=d.latest;
    if(d.status!=="OK"||!s||s.platform!=="facebook"||!["OK","EMPTY"].includes(s.status)||!Number.isFinite(Date.parse(s.generated_at))||
       !["rows_received","usable_text_rows","migration_keyword_matches","approved_groups","posts_per_group_requested","empty_text_rows","invalid_rows","duplicate_rows","older_than_7_days","unrelated_rows"].every(k=>count(s[k]))||
       s.migration_keyword_matches>s.usable_text_rows||s.usable_text_rows>s.rows_received||
       !Object.keys(langs).every(k=>count(s.language_estimates?.[k]))||
       !Object.keys(topics).every(k=>count(s.keyword_topic_hits?.[k]))||
       !d.daily_history.every(r=>typeof r.day==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(r.day)&&count(r.rows_received)&&count(r.usable_text_rows)&&count(r.migration_keyword_matches)&&r.migration_keyword_matches<=r.usable_text_rows&&r.usable_text_rows<=r.rows_received))throw Error("schema");
  }
  function metric(grid, label, value){const box=el("div","fb-metric");box.append(el("strong","",value),el("span","",label));grid.append(box);}
  function bars(title, labels, vals, denominator, note){
    const box=el("div","fb-chart");box.append(el("h3","",title));
    for(const [key,pair] of Object.entries(labels)){
      const row=el("div","fb-bar"),track=el("div","fb-track"),fill=el("div","fb-fill"),num=vals[key];
      fill.style.width=(denominator>0?Math.min(100,100*num/denominator):0)+"%";
      track.append(fill);row.append(el("span","",t(...pair)),track,el("b","",n(num)));box.append(row);
    }
    box.append(el("p","",note));return box;
  }
  function slotText(day,key) {
    const s=day[key], name=key==="morning"?t("Délelőtt","Morning"):t("Délután / este","Afternoon / evening");
    if(!s)return name+": "+t("nincs minta","no sample");
    return name+": "+n(s.rows_received)+"/"+n(s.requested_rows)+" "+t("rekord","rows")+
      ", "+n(s.usable_text_rows)+" "+t("értékelhető","usable")+
      ", "+n(s.migration_keyword_matches)+" "+t("találat","hits");
  }
  function dailyPanel(host) {
    if(!doc.daily_slot_history?.length)return;
    const day=doc.daily_slot_history[doc.daily_slot_history.length-1];
    const panel=el("div","fb-chart"), metrics=el("div","fb-metrics");
    panel.append(el("h3","",t("Napi mintavétel · ","Daily sampling · ")+day.day+" UTC"));
    metric(metrics,t("Félnapi minták","Half-day samples"),n(day.sample_count)+" / 2");
    metric(metrics,t("Mintarekordok (nem egyedi)","Sample rows (not unique)"),n(day.rows_received)+" / "+n(day.requested_rows));
    metric(metrics,t("Értékelhető szöveg","Usable text"),n(day.usable_text_rows));
    metric(metrics,t("Kulcsszótalálatok a mintákban","Keyword hits in samples"),day.migration_keyword_matches===null?"—":n(day.migration_keyword_matches));
    panel.append(metrics,el("p","",slotText(day,"morning")+" · "+slotText(day,"evening")));
    if(day.migration_keyword_matches===null)panel.append(el("p","",t("Eltérő osztályozók: a találatok külön értelmezendők.","Different classifiers: interpret hits separately.")));
    panel.append(el("p","",t("Félnaponként az utolsó eltárolt minta, a rekordok ismétlődhetnek. UTC időbélyeg alapján.","Latest stored sample per half-day; rows may repeat. Based on UTC snapshot timestamps.")));
    host.append(panel);
  }
  function render(host){
    host.replaceChildren();
    const head=el("div","fb-head"),label=el("div"),status=el("span","fb-status");
    head.append(label,status);host.append(head);
    label.append(el("h2","",t("Facebook · migrációs mintavétel","Facebook · migration sample")));
    if(failed||!doc||doc.status==="NO_DATA"){
      status.textContent=failed?t("Export nem elérhető","Export unavailable"):doc?t("Még nincs minta","No sample yet"):t("Betöltés…","Loading…");
      status.classList.add("fb-warn");
      host.append(el("p","",t("A hiányzó adat nem nulla aktivitás. A többi platform adatai ettől függetlenek.","Missing data is not zero activity. Other platform data is independent.")));return;
    }
    const s=doc.latest,dt=new Date(s.generated_at);
    const stale=Date.now()-dt.getTime()>48*3600000;
    status.textContent=stale?t("48 óránál régebbi minta","Sample older than 48 hours"):s.rows_received===0?t("Üres minta","Empty sample"):t("Korlátozott minta","Bounded sample");
    if(stale||!s.rows_received)status.classList.add("fb-warn");
    label.append(el("p","",t("Utolsó eltárolt mintavétel: ","Latest stored sample: ")+dt.toLocaleString(en()?"en-GB":"hu-HU",{timeZone:"UTC",dateStyle:"medium",timeStyle:"short"})+" UTC"));
    const grid=el("div","fb-metrics");
    metric(grid,t("Kiválasztott csoportok","Selected groups"),n(s.approved_groups));
    metric(grid,t("Visszaadott rekordok","Returned rows"),n(s.rows_received)+" / "+n(s.approved_groups*s.posts_per_group_requested));
    metric(grid,t("Migrációs kulcsszó-találat","Migration keyword hits"),n(s.migration_keyword_matches));
    metric(grid,t("Relevancia az értékelhető szövegben","Relevance among usable text"),pct(s.migration_keyword_matches,s.usable_text_rows));
    host.append(grid);
    const quality=el("p","",t("Szöveglefedettség: ","Text coverage: ")+pct(s.usable_text_rows,s.rows_received)+" · "+t("Üres: ","Empty: ")+n(s.empty_text_rows)+" · "+t("Érvénytelen: ","Invalid: ")+n(s.invalid_rows)+" · "+t("Duplikáció: ","Duplicates: ")+n(s.duplicate_rows)+" · "+t("7 napnál régebbi: ","Older than 7 days: ")+n(s.older_than_7_days));host.append(quality);
    dailyPanel(host);
    if(host.dataset.facebookSample==="health"){
      // No fake HTTP or runtime metrics: the snapshot only contains sample counts.
    }else{
      const graphs=el("div","fb-grid");
      graphs.append(bars(t("Találatok nyelve","Language of matches"),langs,s.language_estimates,s.migration_keyword_matches,t("Becsült nyelv, csak a migrációs kulcsszó-találatok között.","Estimated language among migration keyword matches only.")),
        bars(t("Tematikus kulcsszó-találatok","Topic keyword hits"),topics,s.keyword_topic_hits,s.migration_keyword_matches,t("Egy találat több témához tartozhat; a nulla nem kizárás.","One hit can match multiple topics; zero does not establish absence.")));
      host.append(graphs);
    }
    if(host.dataset.facebookSample!=="bot"){
      const chart=el("div","fb-chart"),history=el("div","fb-history");
      chart.append(el("h3","",t("Napi minták · legutóbbi 30 UTC nap","Daily samples · latest 30 UTC days")));
      const header=el("div","fb-history-head");header.append(el("span","",t("Nap","Day")),el("span","",t("Minta / találat","Sample / hits")),el("span","",t("Sor","Rows")),el("span","",t("Találat","Hits")));history.append(header);
      const slotHistory=doc.daily_slot_history!==undefined;
      const scale=slotHistory?30:15;
      for(const r of slotHistory?doc.daily_slot_history:doc.daily_history){
        const row=el("div","fb-history-row"),track=el("div","fb-history-track"),all=el("i"),hits=el("b");
        all.style.width=(r.rows_received/scale*100)+"%";hits.style.width=(r.migration_keyword_matches===null?0:r.migration_keyword_matches/scale*100)+"%";track.append(all,hits);
        row.append(el("span","",r.day),track,el("span","",n(r.rows_received)),el("span","",n(r.migration_keyword_matches)));history.append(row);
        if(slotHistory)history.append(el("p","",slotText(r,"morning")+" · "+slotText(r,"evening")+
          (r.migration_keyword_matches===null?t(" · eltérő osztályozók"," · different classifiers"):"")));
      }
      chart.append(history,el("p","",slotHistory?
        t("Naponta legfeljebb két minta (0–30 rekord). Nem egyedi posztszám; a hiányzó minták nem nullák.","At most two samples per day (0–30 rows). Not unique posts; missing samples are not zero."):
        t("Naponként az utolsó eltárolt minta; a hiányzó napokat nem tekintjük nullának. A minták átfedhetnek.","Latest stored sample per day; missing days are not zero. Samples may overlap.")));host.append(chart);
    }
    host.append(el("p","fb-method",t("Nem reprezentatív, legfeljebb 15 rekordos minta, 7 napos forrásablakkal. A kulcsszavas jelzés nem bizonyított esemény, narratíva vagy bottevékenység. Nem része a platformközi esemény-, poszt- és koordinációs mutatóknak.","Nonrepresentative sample of at most 15 rows, with a 7-day source window. Keyword hits are not verified events, narratives or bot activity. Excluded from cross-platform event, post and coordination totals.")));
  }
  const renderAll=()=>hosts.forEach(render);
  async function load(){
    const id=++seq;
    try{const r=await fetch("./facebook-aggregate.json",{cache:"no-cache"});if(!r.ok)throw Error("fetch");const d=await r.json();verify(d);if(id!==seq)return;doc=d;failed=false;}
    catch{if(id!==seq)return;failed=true;doc=null;}
    renderAll();
  }
  new MutationObserver(renderAll).observe(document.documentElement,{attributes:true,attributeFilter:["lang"]});
  document.getElementById("refreshBtn")?.addEventListener("click",load);
  renderAll();load();
})();


