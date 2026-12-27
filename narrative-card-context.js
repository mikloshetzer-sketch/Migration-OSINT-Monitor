/* Broad public-policy context for post cards. No post text, URLs, author
   metadata, locations, identifiers or card-specific timestamps are read. */
(() => {
  "use strict";
  const platforms = {facebook:"Facebook",x:"X",reddit:"Reddit",mastodon:"Mastodon",telegram:"Telegram"};
  const topics = {policy_legal:["Közpolitika / jog","Policy / law"],humanitarian:["Humanitárius / közszolgáltatások","Humanitarian / public services"]};
  const day = v => typeof v==="string" && /^\d{4}-\d{2}-\d{2}$/.test(v) && Number.isFinite(Date.parse(v)) && new Date(v).toISOString().slice(0,10)===v;
  const count = v => Number.isSafeInteger(v) && v>=0;
  function context(report, theme) {
    if(!Object.hasOwn(topics,theme) || !report || report.schema_version!==1 ||
       report.method!=="publisher_public_policy_context_v1" ||
       report.scope!=="authorized_public_publisher_publications_only" ||
       report.representative!==false || report.narrative_identity_matched!==false ||
       report.causal_transfer_inferred!==false || !Number.isFinite(Date.parse(report.generated_at)) ||
       !["NO_PUBLISHER_BATCH","SMALL_SAMPLE","OK"].includes(report.status)) return null;
    const c=report.existing_context;
    if(!c || c.comparable_publication_times!==false || c.representative!==false ||
      !Array.isArray(c.window_utc_days) || c.window_utc_days.length!==2 ||
      !c.window_utc_days.every(day) || c.window_utc_days[0]>c.window_utc_days[1] ||
      !Object.keys(platforms).every(p=>count(c.denominators?.[p])&&count(c.themes?.[theme]?.[p])&&c.themes[theme][p]<=c.denominators[p])) return null;
    return {
      start:c.window_utc_days[0],end:c.window_utc_days[1],generatedAt:report.generated_at,
      publisherStatus:report.status,
      rows:Object.entries(platforms).map(([key,label])=>{
        const n=c.themes[theme][key], total=c.denominators[key];
        // Do not display small cells or allow complementary small-cell inference.
        return {label,display: total>=5 && n>=5 && total-n>=5 ? n+" / "+total : null};
      })
    };
  }
  if(typeof module==="object" && module.exports){module.exports={context};return;}
  const tr=(hu,en)=>document.documentElement.lang==="en"?en:hu;
  const el=(tag,text)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e;};
  let memo=null,memoAt=0,pending=null;
  async function report(){
    if(memo && Date.now()-memoAt<60000)return memo;
    if(pending)return pending;
    pending=(async()=>{
      try{
        const r=await fetch("./publisher-narrative-context.json",{cache:"no-cache",signal:AbortSignal.timeout(15000)});
        if(!r.ok)throw Error("HTTP");
        const data=await r.json();memo=data;memoAt=Date.now();return data;
      }finally{pending=null;}
    })();
    return pending;
  }
  function attach(root){
    if(root.dataset.policyContextReady)return;
    const theme=root.dataset.policyCardContext;
    if(!Object.hasOwn(topics,theme))return;
    root.dataset.policyContextReady="1";
    const details=el("details");details.style.cssText="margin:.75rem 0;border:1px solid #d5e0e8;border-radius:8px;padding:.65rem .8rem;font-size:.85rem;";
    const summary=el("summary",tr("Közpolitikai narratívakontextus","Public-policy narrative context"));
    summary.style.cssText="cursor:pointer;font-weight:600;";details.append(summary);
    const body=el("div");body.setAttribute("aria-live","polite");body.style.marginTop=".6rem";details.append(body);
    root.append(details);
    details.addEventListener("toggle",async()=>{
      if(!details.open)return;
      summary.textContent=tr("Közpolitikai narratívakontextus","Public-policy narrative context");
      body.replaceChildren(el("p",tr("Betöltés…","Loading…")));
      let c=null;try{c=context(await report(),theme);}catch{}
      if(!details.isConnected || !details.open)return;
      body.replaceChildren();
      if(c){
        body.append(el("strong",tr(...topics[theme])));
        body.append(el("p",tr("Összesített korábbi témaminta: ","Previous aggregate topic sample: ")+c.start+" – "+c.end+" UTC"));
        const list=el("ul");list.style.cssText="list-style:none;padding-left:0;margin:.35rem 0;";
        for(const row of c.rows){const li=el("li",row.label+": "+(row.display??tr("nem közölhető / nincs adat","withheld / unavailable")));list.append(li);}
        body.append(list);
        body.append(el("p",tr("A számok témabesorolások / mintarekordok. Nem egyedi posztok egyezései, nem összehasonlítható publikációs időpontok.","Counts are topic labels / sampled records. Not individual post matches or comparable publication timestamps.")));
        if(c.publisherStatus==="NO_PUBLISHER_BATCH")body.append(el("p",tr("Engedélyezett kiadói szövegminta nincs. Konkrét tartalmi egyezés nem igazolt.","No authorized publisher text batch. Exact content match is unverified.")));
        else body.append(el("p",tr("Konkrét bejegyzésegyezés ebből az összesítésből nem állapítható meg.","This aggregate cannot establish a specific post match.")));
      }else body.append(el("p",tr("Nincs érvényes összesített témakontextus.","No valid aggregate topic context.")));
      const a=el("a",tr("Meglévő narratívaelemzés megnyitása →","Open existing narrative analysis →"));
      a.href="./bot-coordination.html#narratives";a.className="source-link";body.append(a);
    });
  }
  function scan(){document.querySelectorAll("[data-policy-card-context]").forEach(attach);}
  scan();
  const container=document.getElementById("topAccessPosts");
  if(container)new MutationObserver(scan).observe(container,{childList:true,subtree:true});
})();
