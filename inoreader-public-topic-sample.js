(function () {
  "use strict";
  const fields = ["items_returned","invalid_items","nonempty_summary_text","summary_at_least_100_chars","nonempty_title","published_field_present","ingestion_timestamp_present","canonical_http_link_present"];
  const topicKeys = ["policy_legal","humanitarian_services","public_discourse","other_policy","uncertain"];
  const nonnegative = n => Number.isSafeInteger(n) && n >= 0;
  function valid(r) {
    if (!r || r.schema_version !== 2 || r.provider !== "inoreader" || r.platform !== "facebook" ||
        r.content_saved !== false || r.credentials_saved !== false ||
        !["OK","EMPTY_SAMPLE","PARTIAL_EMPTY_SAMPLE"].includes(r.status) ||
        typeof r.sampled_at !== "string" || !/Z$|\+00:00$/.test(r.sampled_at) || !Number.isFinite(Date.parse(r.sampled_at)) ||
        !nonnegative(r.sources_tested) || r.sources_tested < 1 || r.sources_tested > 15 ||
        !nonnegative(r.sample_limit_per_source) || r.sample_limit_per_source < 1 || r.sample_limit_per_source > 10 ||
        r.sample_limit_total !== r.sources_tested * r.sample_limit_per_source ||
        !Array.isArray(r.source_field_coverage) || r.source_field_coverage.length !== r.sources_tested) return false;
    const rows = r.source_field_coverage;
    if (!rows.every((s,i) => s && s.sample_number === i+1 &&
       s.sample_limit === r.sample_limit_per_source &&
       s.content_saved === false && s.credentials_saved === false &&
       fields.every(k=>nonnegative(s[k])) && s.items_returned<=s.sample_limit &&
       s.invalid_items<=s.items_returned && s.summary_at_least_100_chars<=s.nonempty_summary_text &&
       fields.slice(2).every(k=>s[k]<=s.items_returned-s.invalid_items) &&
       s.status === (s.items_returned ? "OK" : "EMPTY_SAMPLE"))) return false;
    if (!fields.every(k=>r[k]===rows.reduce((n,s)=>n+s[k],0)) ||
        r.sources_with_records!==rows.filter(s=>s.items_returned>0).length ||
        r.sources_with_text!==rows.filter(s=>s.nonempty_summary_text>0).length ||
        r.status !== (r.sources_with_records===r.sources_tested?"OK":r.sources_with_records===0?"EMPTY_SAMPLE":"PARTIAL_EMPTY_SAMPLE")) return false;
    const t=r.public_policy_topic_sample;
    if(!t || t.method!=="publisher_public_policy_lexical_sample_v1" || t.minimum_cell_texts!==5 ||
       t.classification_validated!==false || t.representative!==false || t.matched_individual_posts!==false ||
       t.time_basis!=="sample_utc_not_publication" ||
       !nonnegative(t.unique_usable_texts) || t.unique_usable_texts>r.nonempty_summary_text) return false;
    const c=t.topic_counts;
    return c===null || (typeof c==="object" && Object.keys(c).length===topicKeys.length &&
      t.unique_usable_texts>=10 && topicKeys.every(k=>nonnegative(c[k])&&(c[k]===0||c[k]>=5)) &&
      topicKeys.reduce((n,k)=>n+c[k],0)===t.unique_usable_texts);
  }
  if(typeof module==="object" && module.exports){module.exports={valid};return;}
  const anchor=document.querySelector('[data-facebook-context="narrative"]')||document.querySelector('[data-facebook-sample="main"]');
  if(!anchor||document.getElementById("inoreader-sample-panel"))return;
  const panel=document.createElement("article");
  panel.className="panel fb-sample";
  panel.id="inoreader-sample-panel";
  panel.style.marginTop="12px";
  panel.setAttribute("aria-live","polite");
  anchor.after(panel);
  const tr=(hu,en)=>document.documentElement.lang==="en"?en:hu;
  const el=(tag,txt)=>{const e=document.createElement(tag);if(txt!==undefined)e.textContent=txt;return e;};
  const labels=[
    ["nonempty_summary_text","Értékelhető szövegmező","Nonempty summary"],
    ["summary_at_least_100_chars","Legalább 100 karakter","At least 100 characters"],
    ["nonempty_title","Cím","Title"],
    ["published_field_present","Publikációs mező jelen van","Published field present"],
    ["ingestion_timestamp_present","Beolvasási időmező érvényes","Valid ingestion time field"],
    ["canonical_http_link_present","HTTP(S) hivatkozás jelen van","HTTP(S) link present"]];
  const topicLabels=[["Közpolitika / jog","Policy / law"],["Humanitárius / közszolgáltatások","Humanitarian / public services"],["Közéleti vita","Public discourse"],["Egyéb közpolitika","Other policy"],["Bizonytalan","Uncertain"]];
  const note=txt=>{const p=el("p",txt);p.className="v162-method";panel.append(p);};
  function table(headers,rows){
    const wrapper=el("div");wrapper.style.overflowX="auto";
    const tbl=el("table"),head=el("thead"),hr=el("tr");
    headers.forEach(x=>hr.append(el("th",x)));head.append(hr);tbl.append(head);
    const body=el("tbody");
    rows.forEach(vals=>{const row=el("tr");vals.forEach((v,i)=>row.append(el(i?"td":"th",String(v))));body.append(row);});
    tbl.append(body);wrapper.append(tbl);panel.append(wrapper);
  }
  let data=null,state="loading",sequence=0;
  function render(){
    panel.replaceChildren(el("h3",tr("Facebook · Inoreader – mintaminőség","Facebook · Inoreader – sample quality")));
    if(!data){note(state==="loading"?tr("Betöltés…","Loading…"):tr("Nincs érvényes Inoreader-összesítés.","No valid Inoreader summary."));return;}
    const r=data;
    note(tr("Mintavétel: ","Sample: ")+new Date(r.sampled_at).toLocaleString(document.documentElement.lang==="en"?"en-GB":"hu-HU",{timeZone:"UTC",dateStyle:"short",timeStyle:"short"})+" UTC");
    table([tr("Mutató","Metric"),tr("Érték","Value")],[
     [tr("Rekordot adó források","Sources returning records"),r.sources_with_records+" / "+r.sources_tested],
     [tr("Visszaadott rekordok","Returned records"),r.items_returned+" / "+r.sample_limit_total],
     [tr("Érvénytelen rekordok","Invalid records"),r.invalid_items],
     [tr("Egyedi, legalább 30 karakteres normalizált szövegek","Unique normalized texts (at least 30 characters)"),r.public_policy_topic_sample.unique_usable_texts],
     ...labels.map(([k,hu,en])=>[tr(hu,en),r[k]+" / "+r.items_returned+(r.items_returned?" ("+(r[k]/r.items_returned*100).toLocaleString(document.documentElement.lang==="en"?"en-GB":"hu-HU",{maximumFractionDigits:1})+"%)":"")])]);
    panel.append(el("h4",tr("Forrásonkénti mezőlefedettség (anonim)","Field coverage per source (anonymous)")));
    table([tr("Minta","Sample"),tr("Rekord","Records"),tr("Szöveg","Text"),"100+",tr("Időmező","Published field"),tr("Beolvasás","Ingestion"),tr("Link","Link")],
     r.source_field_coverage.map(s=>[s.sample_number,s.items_returned+"/"+s.sample_limit,s.nonempty_summary_text,s.summary_at_least_100_chars,s.published_field_present,s.ingestion_timestamp_present,s.canonical_http_link_present]));
    panel.append(el("h4",tr("Kísérleti közpolitikai témabesorolás","Experimental public-policy topic classification")));
    const t=r.public_policy_topic_sample;
    if(t.topic_counts===null)note(tr("A témabontás nem jeleníthető meg (kis minta vagy 5 alatti cella). Ez nem nulla találat.","Topic breakdown withheld (small sample or cell below 5). This does not mean zero matches."));
    else table([tr("Téma","Topic"),tr("Szövegek","Texts")],topicKeys.map((k,i)=>[tr(...topicLabels[i]),t.topic_counts[k]]));
    note(tr("Nem reprezentatív, egyszeri kiadói minta. A mezők megléte nem bizonyít teljes posztszöveget, eredeti publikációs időt vagy eredeti Facebook-linket. A besorolás nem validált. Nincs konkrét narratívaegyezés vagy igazolt terjedés; a korábbi Apify- és platformmutatókat nem módosítja.","Non-representative, one-off publisher sample. Field coverage does not prove complete posts, original publication times or original Facebook links. Classification is unvalidated. No individual narrative match or confirmed transmission; existing Apify and platform metrics are unchanged."));
  }
  async function refresh(){
    const seq=++sequence;state="loading";data=null;render();
    try{const response=await fetch("./inoreader-public-topic-sample.json",{cache:"no-cache",signal:AbortSignal.timeout(15000)});
      if(!response.ok)throw Error();const v=await response.json();if(!valid(v))throw Error();
      if(seq!==sequence)return;data=v;state="ready";
    }catch{if(seq!==sequence)return;state="error";data=null;}
    render();
  }
  new MutationObserver(render).observe(document.documentElement,{attributes:true,attributeFilter:["lang"]});
  document.getElementById("refreshButton")?.addEventListener("click",refresh);
  refresh();
})();
