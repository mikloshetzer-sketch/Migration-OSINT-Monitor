(() => {
  "use strict";
  const anchor = document.querySelector('[data-facebook-context="narrative"]');
  if (!anchor || document.getElementById("publisher-context-panel")) return;
  const panel = document.createElement("article");
  panel.className = "panel";
  panel.id = "publisher-context-panel";
  panel.style.marginTop="12px";
  panel.setAttribute("aria-live","polite");
  anchor.after(panel);
  const platforms = {facebook:"Facebook",x:"X",reddit:"Reddit",mastodon:"Mastodon",telegram:"Telegram"};
  const themes = {policy_legal:["Közpolitika / jog","Policy / law"],humanitarian_services:["Humanitárius / közszolgáltatások","Humanitarian / public services"],public_discourse:["Közéleti vita / egyenlő bánásmód","Public debate / equal treatment"]};
  const tr = (hu,en) => document.documentElement.lang==="en"?en:hu;
  const el = (tag,text) => {const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e;};
  const count = v => Number.isSafeInteger(v)&&v>=0;
  const day = v => typeof v==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(v)&&Number.isFinite(Date.parse(v));
  let data=null,loading=true;
  function valid(r) {
    if(!r||r.schema_version!==1||r.method!=="publisher_public_policy_context_v1"||
       r.scope!=="authorized_public_publisher_publications_only"||
       r.publication_granularity!=="UTC_day"||r.minimum_cell_texts!==5||
       r.representative!==false||r.narrative_identity_matched!==false||
       r.causal_transfer_inferred!==false||!Number.isFinite(Date.parse(r.generated_at)))return false;
    if(r.status==="NO_PUBLISHER_BATCH")return r.publisher===null;
    if(!["SMALL_SAMPLE","OK"].includes(r.status)||!r.publisher||!Array.isArray(r.publisher.themes))return false;
    const pub=r.publisher;
    if(!pub.platform_texts||!Object.keys(platforms).every(p=>pub.platform_texts[p]===null||(count(pub.platform_texts[p])&&pub.platform_texts[p]>=5)))return false;
    if(r.status==="SMALL_SAMPLE")return pub.themes.length===0;
    return pub.themes.length===3&&new Set(pub.themes.map(t=>t.theme)).size===3&&pub.themes.every(t=>{
      if(!Object.hasOwn(themes,t.theme)||!Array.isArray(t.cells)||!Array.isArray(t.first_reportable_days))return false;
      const seen=new Set(),first={};
      for(const c of t.cells) {
        if(!Object.hasOwn(platforms,c.platform)||!day(c.day)||!count(c.semantic)||c.semantic<5||
           c.semantic>pub.platform_texts[c.platform]||!(c.lexical===null||(count(c.lexical)&&c.lexical>=5&&c.lexical<=pub.platform_texts[c.platform])))return false;
        const key=c.platform+":"+c.day;if(seen.has(key))return false;seen.add(key);
        if(!first[c.platform]||c.day<first[c.platform])first[c.platform]=c.day;
      }
      const dates=Object.values(first),min=dates.length?dates.sort()[0]:null;
      return t.first_reportable_days.length===dates.length&&t.platforms_with_reportable_cells===dates.length&&
        new Set(t.first_reportable_days.map(x=>x.platform)).size===dates.length&&
        t.first_reportable_days.every(x=>first[x.platform]===x.first_reportable_utc_day&&day(x.first_reportable_utc_day)&&
          count(x.day_offset)&&x.day_offset===(Date.parse(x.first_reportable_utc_day)-Date.parse(min))/86400000);
    });
  }
  function note(txt) {const p=el("p",txt);p.className="v162-method";panel.append(p);}
  function table(headers,rows) {
    const wrap=el("div");wrap.style.overflowX="auto";
    const tbl=el("table"),hd=el("thead"),hr=el("tr");
    headers.forEach(v=>hr.append(el("th",v)));hd.append(hr);tbl.append(hd);
    const body=el("tbody");
    for(const values of rows){const row=el("tr");values.forEach((v,i)=>row.append(el(i?"td":"th",String(v??"—"))));body.append(row);}
    tbl.append(body);wrap.append(tbl);panel.append(wrap);
  }
  function render() {
    panel.replaceChildren(el("h3",tr("Ötplatformos közpolitikai témák · időbeli próba","Five-platform public-policy topics · timing pilot")));
    if(loading||!data){note(loading?tr("Betöltés…","Loading…"):tr("Még nincs közzétett jelentés.","No report published yet."));return;}
    const r=data;
    note(tr("Jelentés: ","Report: ")+new Date(r.generated_at).toLocaleString(document.documentElement.lang==="en"?"en-GB":"hu-HU",{timeZone:"UTC",dateStyle:"short",timeStyle:"short"})+" UTC");
    const c=r.existing_context;
    if(c&&c.comparable_publication_times===false&&c.representative===false&&Array.isArray(c.window_utc_days)&&c.window_utc_days.length===2&&c.window_utc_days.every(day)&&
       Object.keys(platforms).every(p=>count(c.denominators?.[p])&&["policy_legal","humanitarian"].every(t=>count(c.themes?.[t]?.[p])&&c.themes[t][p]<=c.denominators[p]))){
      panel.append(el("h4",tr("Meglévő aggregált kontextus (nem szemantikus)","Existing aggregate context (not semantic)")));
      note(c.window_utc_days.join(" – ")+" UTC");
      table([tr("Téma","Topic"),...Object.values(platforms)],[
       [tr("Közpolitika / jog","Policy / law"),...Object.keys(platforms).map(p=>c.denominators[p]?c.themes.policy_legal[p]+"/"+c.denominators[p]:"—")],
       [tr("Humanitárius","Humanitarian"),...Object.keys(platforms).map(p=>c.denominators[p]?c.themes.humanitarian[p]+"/"+c.denominators[p]:"—")]
      ]);
      note(tr("Eltérő minták és besorolás; a Facebook időbélyege mintavételi, nem publikálási idő. Nem közös szemantikus mérés.","Different samples and methods; Facebook timestamp is sampling time, not publication time. Not shared semantic measurement."));
    }
    panel.append(el("h4",tr("Engedélyezett kiadói publikációk szemantikus időbeli mintája","Semantic timing sample of authorized publisher publications")));
    if(r.status==="NO_PUBLISHER_BATCH"){note(tr("Nincs engedélyezett kiadói szövegminta. Nem történt szemantikus vagy időbeli besorolás.","No authorized publisher text batch. No semantic or timing classification performed."));return;}
    const p=r.publisher;
    table([tr("Platform","Platform"),tr("Értékelhető, egyedi szöveg (legalább 5)","Usable unique texts (at least 5)")],Object.keys(platforms).map(k=>[platforms[k],p.platform_texts[k]]));
    if(r.status==="SMALL_SAMPLE"){note(tr("Túl kevés szöveg.","Too few texts."));return;}
    for(const t of p.themes){
      panel.append(el("h4",tr(...themes[t.theme])));
      if(!t.cells.length){note(tr("Nincs közzétehető napi témacella (5 alatti vagy nincs adat).","No reportable daily topic cell (below 5 or no data)."));continue;}
      table([tr("Platform","Platform"),tr("Első jelenthető UTC-nap","First reportable UTC day"),tr("Eltérés napban","Offset in days")],t.first_reportable_days.map(x=>[platforms[x.platform],x.first_reportable_utc_day,x.day_offset]));
      table([tr("UTC-nap","UTC day"),tr("Platform","Platform"),tr("Szemantikus besorolás","Semantic labels"),tr("Kulcsszavas besorolás","Keyword labels")],t.cells.map(x=>[x.day,platforms[x.platform],x.semantic,x.lexical]));
    }
    note(tr("Öt alatti cellák nem jelennek meg. A napeltérés az első jelenthető témacellák különbsége, nem eredet, átvételi idő vagy konkrét narratívaegyezés. Nem reprezentatív minta; a szemantikus küszöb kísérleti. A régi platformmutatókat nem módosítja.","Cells below five are suppressed. Day offsets are differences between first reportable topic cells, not origins, adoption times or exact narrative matches. Non-representative sample; experimental semantic thresholds. Existing platform metrics are unchanged."));
  }
  async function refresh(){try{const response=await fetch("./publisher-narrative-context.json",{cache:"no-cache",signal:AbortSignal.timeout(15000)});if(!response.ok)throw Error();const v=await response.json();data=valid(v)?v:null;}catch{data=null;}loading=false;render();}
  new MutationObserver(render).observe(document.documentElement,{attributes:true,attributeFilter:["lang"]});
  document.getElementById("refreshButton")?.addEventListener("click",refresh);
  render();refresh();
})();
