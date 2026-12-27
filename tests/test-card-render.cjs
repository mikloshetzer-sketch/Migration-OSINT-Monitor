const assert=require("node:assert/strict"),vm=require("node:vm"),fs=require("node:fs");
class E {
 constructor(tag){this.tagName=tag;this.children=[];this.style={};this.dataset={};this.listeners={};this.isConnected=true;}
 append(...nodes){this.children.push(...nodes)}
 replaceChildren(...nodes){this.children=nodes}
 addEventListener(event,fn){this.listeners[event]=fn}
 setAttribute(){}
}
const root=new E("div");root.dataset.policyCardContext="policy_legal";
const container=new E("div");
let roots=[root],observeCallback;
const report={schema_version:1,method:"publisher_public_policy_context_v1",scope:"authorized_public_publisher_publications_only",representative:false,narrative_identity_matched:false,causal_transfer_inferred:false,generated_at:"2026-12-21T15:00:41Z",status:"NO_PUBLISHER_BATCH",existing_context:{window_utc_days:["2026-12-14","2026-12-21"],comparable_publication_times:false,representative:false,denominators:{x:6450,facebook:8,reddit:0,mastodon:1824,telegram:83},themes:{policy_legal:{x:144,facebook:0,reddit:0,mastodon:11,telegram:0}}}};
vm.runInNewContext(fs.readFileSync(require("node:path").join(__dirname,"../narrative-card-context.js"),"utf8"),{
 document:{documentElement:{lang:"hu"},createElement:t=>new E(t),getElementById:()=>container,querySelectorAll:()=>roots},
 MutationObserver:class {constructor(fn){observeCallback=fn}observe(){}},
 fetch:async()=>({ok:true,json:async()=>report}),AbortSignal,Date
});
function textOf(e){return [e.textContent||"",...e.children.map(textOf)].join(" ")}
(async()=>{
 assert.equal(root.children.length,1);
 let detail=root.children[0];detail.open=true;await detail.listeners.toggle();
 assert.match(textOf(detail),/X: 144 \/ 6450/);
 assert.match(textOf(detail),/Konkrét tartalmi egyezés nem igazolt/);
 const root2=new E("div");root2.dataset.policyCardContext="policy_legal";roots=[root2];observeCallback();
 assert.equal(root2.children.length,1);
 detail=root2.children[0];detail.open=true;await detail.listeners.toggle();
 assert.match(textOf(detail),/X: 144 \/ 6450/);
 console.log("Simulated DOM render, expansion and refresh: OK");
})().catch(e=>{console.error(e);process.exit(1)});
