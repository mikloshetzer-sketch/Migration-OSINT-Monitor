(() => {
  'use strict';
  const root=document.getElementById('narrativeEngagement14');
  if(!root)return;
  const $=id=>root.querySelector('#'+id);
  const hu=()=>document.documentElement.lang!=='en';
  const t=(h,e)=>hu()?h:e;
  const topics={all:['Összes besorolt téma','All classified themes'],human_trafficking:['Emberkereskedelem','Human trafficking'],migration_routes:['Migrációs útvonalak','Migration routes'],migration_policy:['Migrációs politika','Migration policy'],anti_migration_messaging:['Migrációellenes üzenetek','Anti-migration messaging'],pro_migration_messaging:['Migrációpárti üzenetek','Pro-migration messaging'],border_security:['Határbiztonság','Border security'],human_smuggling:['Embercsempészet','Human smuggling'],verification_related:['Ellenőrzés','Verification'],humanitarian_situation:['Humanitárius helyzet','Humanitarian situation'],security_related:['Biztonság','Security']};
  const platforms={x:['X','#263c4d'],mastodon:['Mastodon','#7658ce'],telegram:['Telegram','#087fa9'],facebook:['Facebook / Inoreader','#1877f2'],reddit:['Reddit','#c95c21']};
  const measures={
    shares:['Megosztásszám','Share counts'],quotes:['Idézésszám','Quote counts'],replies:['Válaszszám','Reply counts'],
    reactions:['Reakciók / kedvelések','Reactions / likes'],views:['Megtekintések','Views'],
    'link:share':['Natív továbbosztási kapcsolatok','Native reshare references'],
    'link:quote':['Natív idézési kapcsolatok','Native quote references'],
    'link:reply':['Natív válaszkapcsolatok','Native reply references'],
    'link:reported_reference':['Inoreader jelzett kapcsolatok','Inoreader reported references']
  };
  const pair=a=>a[hu()?0:1];
  const fmt=n=>Number.isSafeInteger(n)&&n>=0?n.toLocaleString(hu()?'hu-HU':'en-GB'):'—';
  const coverage=n=>n===null?t('1–4 (rejtett)','1–4 (hidden)'):fmt(n);
  const label=(obj,k)=>pair(obj[k]||[k,k]);
  const svgNS='http://www.w3.org/2000/svg';
  function svg(tag,attrs={},text){
    const e=document.createElementNS(svgNS,tag);
    for(const [k,v] of Object.entries(attrs))e.setAttribute(k,String(v));
    if(text!==undefined)e.textContent=text;
    return e;
  }
  function el(tag,text,parent){
    const e=document.createElement(tag);if(text!==undefined)e.textContent=text;
    if(parent)parent.append(e);return e;
  }
  let data=null,err='',ready=false;
  function choices(){
    const a=$('enTopic'),b=$('enMeasure'),av=a.value||'all',bv=b.value||'shares';
    a.replaceChildren();b.replaceChildren();
    for(const k of ['all',...Object.keys(data?.topics||{}).filter(x=>topics[x])]){
      const e=el('option',label(topics,k),a);e.value=k;
    }
    for(const k of Object.keys(measures)){const e=el('option',label(measures,k),b);e.value=k;}
    a.value=Array.from(a.options).some(o=>o.value===av)?av:'all';b.value=measures[bv]?bv:'shares';
    a.disabled=b.disabled=!data;
  }
  function metricValue(p,measure){
    if(!p||!p.posts)return '—';
    if(measure.startsWith('link:')){
      if(p.metadata_posts===0)return '—';
      const n=p.references?.[measure.slice(5)]?.observed_links;
      return n===null?t('1–4 (rejtett)','1–4 (hidden)'):fmt(n);
    }
    const m=p.metrics?.[measure];
    return fmt(m?.total);
  }
  function graph(scope,measure){
    const g=$('enGraph');
    g.replaceChildren();
    const cx=460,cy=208;
    const points={x:[160,83],mastodon:[460,62],telegram:[760,83],facebook:[740,335],reddit:[180,335]};
    for(const [k,[x,y]] of Object.entries(points)){
      const p=scope.platforms[k]||{},color=platforms[k][1];
      const width=p.posts?Math.min(10,1.3+Math.log2(1+p.posts)):1;
      g.append(svg('path',{d:'M '+cx+' '+cy+' Q '+x+' '+cy+' '+x+' '+y,fill:'none',stroke:color,'stroke-opacity':p.posts ? .38 : .13,'stroke-width':width,'stroke-dasharray':p.metadata_posts===0?'5 5':'none'}));
    }
    g.append(svg('circle',{cx,cy,r:74,fill:'#11445c',stroke:'#c2dfe9','stroke-width':7}));
    g.append(svg('text',{x:cx,y:cy-24,'text-anchor':'middle',fill:'#d3eaf3','font-size':14},t('Kiválasztott téma','Selected theme')));
    g.append(svg('text',{x:cx,y:cy+7,'text-anchor':'middle',fill:'#fff','font-size':29,'font-weight':750},fmt(scope.posts)));
    g.append(svg('text',{x:cx,y:cy+28,'text-anchor':'middle',fill:'#fff','font-size':12},t('bejegyzés','posts')));
    for(const [k,[x,y]] of Object.entries(points)){
      const p=scope.platforms[k]||{},color=platforms[k][1];
      const box=svg('g');
      box.append(svg('rect',{x:x-110,y:y-47,width:220,height:94,rx:14,fill:'#fff',stroke:color,'stroke-width':p.posts?2:1,opacity:p.posts?1:.75}));
      box.append(svg('rect',{x:x-110,y:y-43,width:6,height:86,rx:3,fill:color}));
      box.append(svg('text',{x,y:y-21,'text-anchor':'middle',fill:color,'font-size':15,'font-weight':700},platforms[k][0]));
      box.append(svg('text',{x,y:y-2,'text-anchor':'middle',fill:'#466373','font-size':12},t('Posztok: ','Posts: ')+fmt(p.posts)));
      box.append(svg('text',{x,y:y+15,'text-anchor':'middle',fill:'#466373','font-size':12},t('Metaadat: ','Metadata: ')+coverage(p.metadata_posts)));
      box.append(svg('text',{x,y:y+36,'text-anchor':'middle',fill:'#103e55','font-size':16,'font-weight':750},metricValue(p,measure)));
      g.append(box);
    }
  }
  function table(scope,measure){
    const tb=$('enTable');tb.replaceChildren();
    const head=el('thead',undefined,tb),tr=el('tr',undefined,head);
    const isLink=measure.startsWith('link:');
    for(const s of [t('Platform','Platform'),t('Posztok','Posts'),t('Metaadatokkal','With metadata'),label(measures,measure),isLink?t('Témán belüli kapcsolat','Within-theme reference'):t('Számlálóval rendelkező posztok','Posts with counter')])el('th',s,tr);
    const body=el('tbody',undefined,tb);
    for(const k of Object.keys(platforms)){
      const p=scope.platforms[k]||{},row=el('tr',undefined,body);
      el('th',platforms[k][0],row);el('td',fmt(p.posts),row);el('td',coverage(p.metadata_posts),row);
      el('td',metricValue(p,measure),row);
      const n=isLink?p.references?.[measure.slice(5)]?.within_scope_links:p.metrics?.[measure]?.observed_posts;
      el('td',p.metadata_posts===0?'—':coverage(n),row);
    }
  }
  function timeline(scope){
    const area=$('enTimeline');area.replaceChildren();
    const rows=Array.isArray(scope.daily)?scope.daily:[];
    if(!rows.length){el('p',t('Nincs megfigyelt közzététel.','No observed publication.'),area);return;}
    const max=Math.max(1,...rows.map(x=>x.posts));
    for(const r of rows){
      const item=el('div',undefined,area);item.className='en-day';
      const plot=el('div',undefined,item);plot.className='en-day-plot';
      const bars=el('div',undefined,plot);bars.className='en-bar';bars.style.height=(100*r.posts/max)+'%';
      const subset=el('div',undefined,bars);subset.className='en-bar-meta';
      subset.style.height=(r.metadata_posts===null?0:100*(r.metadata_posts||0)/Math.max(1,r.posts))+'%';
      item.title=r.date+' · '+t('Posztok: ','Posts: ')+fmt(r.posts)+' · '+t('Metaadattal: ','Metadata: ')+coverage(r.metadata_posts);
      el('div',String(r.date).slice(5),item).className='en-date';
    }
    area.scrollLeft=area.scrollWidth;
  }
  function render(){
    $('enHeading').textContent=t('14. Témák terjedése és interakciói','14. Theme diffusion and interaction');
    $('enTopicLabel').textContent=t('Téma','Theme');
    $('enMeasureLabel').textContent=t('Mutató','Metric');
    $('enTimelineTitle').textContent=t('Közzétételi idővonal (UTC)','Publication timeline (UTC)');
    $('enLegend').textContent=t('Világoskék: összes poszt · sötétkék: metaadattal rendelkező poszt','Light blue: all posts · dark blue: posts with metadata');
    $('enMethod').textContent=t('A vonalak tématagságot mutatnak, nem platformok közötti terjedési irányt. A számlálók a legutóbbi tárolt állapotot jelzik, nem egyedi eseményszámot. A Facebook értékek nem függetlenül igazoltak. Az 1–4 közötti lefedettségnél a részletes számláló rejtett; a — hiányzó vagy nem kijelezhető adat. A vélemények iránya és a hozzászólások szövege ebből nem állapítható meg.','Lines indicate theme membership, not causal platform-to-platform spread. Counters are latest stored snapshots, not unique events. Facebook values are not independently verified. Detailed counters are suppressed for coverage of 1–4 posts; — means unavailable or suppressed. Neither comment text nor opinion stance can be inferred from these values.');
    const scope=data&&($('enTopic').value==='all'?data.classified:data.topics[$('enTopic').value]);
    $('enContent').hidden=!scope;
    if(!scope){
      $('enStatus').textContent=err?t('Az új háló nem érhető el. A 13. ábra továbbra is használható.','New network unavailable. Section 13 remains usable.'):
        ready?t('A következő sikeres narratívafutás tölti fel a nézetet.','The next successful narrative run will populate this view.'):
        t('A terjedési adatok betöltése…','Loading engagement data…');
      return;
    }
    $('enStatus').textContent=t('Forráspillanatkép: ','Source snapshot: ')+data.source_timeline_generated_at+
      ' · '+t('Metaadat-lefedettség: ','Metadata coverage: ')+coverage(scope.metadata_posts)+' / '+fmt(scope.posts);
    const measure=$('enMeasure').value;
    $('enSelected').textContent=label(measures,measure);
    $('enGroups').textContent=fmt(scope.groups)+' '+t('meglévő narratívacsoport','existing narrative groups');
    graph(scope,measure);table(scope,measure);timeline(scope);
  }
  $('enTopic').addEventListener('change',render);
  $('enMeasure').addEventListener('change',render);
  new MutationObserver(()=>{choices();render()}).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
  choices();render();
  fetch('./narrative-timelines.json',{cache:'no-cache',signal:AbortSignal.timeout(30000)})
    .then(r=>{if(!r.ok)throw Error('HTTP '+r.status);return r.json()})
    .then(d=>{const n=d.engagement_network;if(n&&n.method==='existing_narrative_engagement_v1'&&n.source_timeline_generated_at===d.generated_at&&n.classified&&n.topics)data=n;ready=true;choices();render()})
    .catch(()=>{err='load';ready=true;render()});
})();
