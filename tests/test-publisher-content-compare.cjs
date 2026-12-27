const assert=require("node:assert/strict");
const {compare,parseBatch}=require("../publisher-content-compare.js");
const now=Date.parse("2026-12-27T12:00:00Z");
const seed="A public library publishes its annual report and proposes additional reading services for the community.";
const close=seed.replace("additional","expanded");
const unrelated="A city council announced a new budget for road improvements and public lighting.";
const make=(platform,text,day="2026-12-26T10:00:00Z")=>({platform,text,source_class:"public_institutional_publisher",published_at:day});
const records=[make("x",seed),make("x",seed,"2026-12-26T11:00:00Z"),make("x",seed),make("facebook",seed.toUpperCase()),make("mastodon",close),make("reddit",unrelated)];
const batch=rows=>JSON.stringify({authorized:true,scope:"public_publisher_original_publications",records:rows});
const r=compare(batch(records),seed,"x",now);
assert.equal(r.total,5);assert.equal(r.exact,3);assert.equal(r.similar,1);
assert.equal(r.samePlatform,2);assert.equal(r.otherPlatforms,2);
assert.equal(r.platformsWithMatches,3);assert.equal(r.verifiedReshares,null);
assert.equal(r.distinctPublishers,null);assert.equal(r.rows.find(x=>x.platform==="reddit").exact,0);
assert.throws(()=>compare(batch(records),"short","x",now));
assert.throws(()=>parseBatch(batch([make("x",seed,"2026-10-01T10:00:00Z")]),now));
assert.throws(()=>parseBatch(batch([{...make("x",seed),author:"unallowed"}]),now));
assert.throws(()=>parseBatch(batch([{...make("x",seed),source_class:"personal_account"}]),now));
assert.throws(()=>parseBatch(JSON.stringify({authorized:false,scope:"public_publisher_original_publications",records}),now));
assert.throws(()=>parseBatch(batch(Array.from({length:101},()=>make("x",seed))),now));
assert.throws(()=>compare(batch(records),seed,"invalid",now));
assert.ok(!JSON.stringify(r).includes(seed));
console.log("Comparison contract tests OK");
const dated=compare(batch([
  make("x",seed,"2026-12-27T09:00:00Z"),
  make("facebook",seed,"2026-12-25T10:00:00Z"),
  make("facebook",seed,"2026-12-25T10:00:00Z"),
  make("facebook",close,"2026-12-26T01:00:00+02:00"),
  make("reddit",unrelated,"2026-12-26T12:00:00Z")
]),seed,"facebook",now);
assert.deepEqual(dated.timeline,[
  {day:"2026-12-25",platform:"facebook",total:2,exact:1,similar:1},
  {day:"2026-12-26",platform:"reddit",total:1,exact:0,similar:0},
  {day:"2026-12-27",platform:"x",total:1,exact:1,similar:0}
]);
assert.equal(dated.timeline.reduce((n,r)=>n+r.total,0),dated.total);
assert.equal(dated.timeline.reduce((n,r)=>n+r.exact,0),dated.exact);
assert.equal(dated.timeline.reduce((n,r)=>n+r.similar,0),dated.similar);
assert.ok(!JSON.stringify(dated).includes(seed));
console.log("UTC timeline aggregation tests OK");
