(() => {
 'use strict';
 const root=document.getElementById('narrativeEngagement14');
 if(!root)return;
 const topic=root.querySelector('#flowTopic'),group=root.querySelector('#flowNarrative'),open=root.querySelector('#flowOpen'),status=root.querySelector('#flowStatus');
 const hu=()=>document.documentElement.lang!=='en',t=(a,b)=>hu()?a:b;
 const names={human_trafficking:['Emberkereskedelem','Human trafficking'],migration_routes:['Migrációs útvonalak','Migration routes'],migration_policy:['Migrációs politika','Migration policy'],anti_migration_messaging:['Migrációellenes üzenetek','Anti-migration messaging'],pro_migration_messaging:['Migrációpárti üzenetek','Pro-migration messaging'],border_security:['Határbiztonság','Border security'],human_smuggling:['Embercsempészet','Human smuggling'],verification_related:['Ellenőrzés','Verification'],humanitarian_situation:['Humanitárius helyzet','Humanitarian situation'],security_related:['Biztonság','Security'],uncategorized:['Besorolatlan','Uncategorized']};
 const topicOf=r=>r.label?.topic||'uncategorized';
 const name=k=>names[k]?.[hu()?0:1]||k;
 const from=root.querySelector('#flowFrom'),to=root.querySelector('#flowTo'),sort=root.querySelector('#flowSort'),cross=root.querySelector('#flowCross'),fresh=root.querySelector('#flowFreshness');
 let rows=[],catalogue=null;
 const day=(v)=>String(v||'').slice(0,10);
 const platforms=r=>Object.keys(r.platform_first_lag_seconds||{}).length;
 function candidates(){return rows.filter(r=>(topic.value==='all'||topicOf(r)===topic.value)&&(!from.value||day(r.last_published_at)>=from.value)&&(!to.value||day(r.first_published_at)<=to.value)&&(!cross.checked||platforms(r)>1)).sort((a,b)=>sort.value==='size'?(b.posts||0)-(a.posts||0)||String(b.last_published_at).localeCompare(String(a.last_published_at)):String(b.last_published_at).localeCompare(String(a.last_published_at))||(b.posts||0)-(a.posts||0));}
 function freshness(){const src=catalogue?.daily_health?.source||{};fresh.textContent=t('Katalógus frissítése: ','Catalogue update: ')+(catalogue?.generated_at||'—')+' · '+t('Utolsó begyűjtés: ','Last collected: ')+(src.latest_collected_at||'—')+' · '+t('Rekordok: ','Records: ')+(src.records??'—');}

 function selected(){const r=rows.find(r=>r.narrative_id===group.value);open.hidden=!r;
  if(!r){open.removeAttribute('href');status.textContent=t('Nincs narratíva.','No narrative.');return;}
  open.href='https://migration-case-intelligence.mikloshetzer.workers.dev/narrative?id='+encodeURIComponent(r.narrative_id);
  status.textContent=group.options.length+' '+t('narratíva a szűrésben. Kiválasztva: ','matching narratives. Selected: ')+day(r.first_published_at)+' – '+day(r.last_published_at)+' · '+platforms(r)+' '+t('platform.','platforms.');
 }
 function fillGroups(){const old=group.value;group.replaceChildren();
  if(from.value&&to.value&&from.value>to.value){group.disabled=true;selected();status.textContent=t('A kezdő dátum későbbi a záró dátumnál.','Start date is after end date.');return;}
  for(const r of candidates()){
   const keywords=Object.keys(r.label?.counts?.keywords||r.counts?.keywords||r.keyword_counts||r.keywords||{}).slice(0,4).join(', ');
   group.add(new Option([name(topicOf(r)),keywords,day(r.first_published_at)+' – '+day(r.last_published_at),platforms(r)+' '+t('platform','platforms'),r.posts+' '+t('poszt','posts'),r.narrative_id.slice(0,8)].filter(Boolean).join(' · '),r.narrative_id));
  }
  if(Array.from(group.options).some(o=>o.value===old))group.value=old;
  group.disabled=!group.options.length;selected();
 }
 function fillTopics(){const old=topic.value;topic.replaceChildren(new Option(t('Összes téma','All topics'),'all'));
  for(const k of [...new Set(rows.map(topicOf))].sort())topic.add(new Option(name(k),k));
  if(Array.from(topic.options).some(o=>o.value===old))topic.value=old;topic.disabled=!rows.length;fillGroups();
 }
 for(const e of [from,to,sort,cross])e.addEventListener('change',fillGroups);topic.addEventListener('change',fillGroups);group.addEventListener('change',selected);
 new MutationObserver(()=>{if(rows.length){fillTopics();freshness();}}).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
 fetch('./narrative-timelines.json',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('fetch');return r.json()}).then(data=>{
  catalogue=data;rows=(Array.isArray(data.timelines)?data.timelines:[]).filter(r=>r&&/^[a-f0-9]{64}$/.test(r.narrative_id));fillTopics();freshness();
 }).catch(()=>{status.textContent=t('A narratívakatalógus nem tölthető be.','Narrative catalogue unavailable.');});
})();
