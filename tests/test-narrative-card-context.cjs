const assert=require("node:assert/strict");
const {context}=require("../narrative-card-context.js");
const report={
 schema_version:1,method:"publisher_public_policy_context_v1",scope:"authorized_public_publisher_publications_only",
 representative:false,narrative_identity_matched:false,causal_transfer_inferred:false,generated_at:"2026-12-21T15:00:41Z",status:"NO_PUBLISHER_BATCH",
 existing_context:{window_utc_days:["2026-12-14","2026-12-21"],comparable_publication_times:false,representative:false,
 denominators:{x:6450,facebook:8,reddit:0,mastodon:1824,telegram:83},
 themes:{policy_legal:{x:144,facebook:0,reddit:0,mastodon:11,telegram:0}}}
};
const result=context(report,"policy_legal");
assert.equal(result.publisherStatus,"NO_PUBLISHER_BATCH");
assert.equal(result.rows.find(r=>r.label==="X").display,"144 / 6450");
assert.equal(result.rows.find(r=>r.label==="Facebook").display,null);
assert.equal(result.rows.find(r=>r.label==="Mastodon").display,"11 / 1824");
assert.equal(context(report,"not_a_theme"),null);
for(const [field,value] of [["narrative_identity_matched",true],["causal_transfer_inferred",true],["schema_version",2],["generated_at","x"]]){
 assert.equal(context({...report,[field]:value},"policy_legal"),null);
}
const malformed=structuredClone(report);malformed.existing_context.themes.policy_legal.x=7000;
assert.equal(context(malformed,"policy_legal"),null);
const small=structuredClone(report);small.existing_context.denominators.x=146;
assert.equal(context(small,"policy_legal").rows.find(r=>r.label==="X").display,null);
const date=structuredClone(report);date.existing_context.window_utc_days[0]="2026-02-31";
assert.equal(context(date,"policy_legal"),null);
console.log("Aggregate context tests: OK");
