const test = require("node:test");
const assert = require("node:assert/strict");
const {mapSegments,editRange,TYPES} = require("../experiments/structure/sections.js");
const timing={bpm:120,offset:.24,measures:32};
const segments=[{start:0,end:15.99,label:"intro"},{start:15.99,end:31.98,label:"intro"},{start:31.98,end:47.99,label:"intro"},{start:47.99,end:63.99,label:"outro"},{start:63.99,end:64,label:"start"}];
test("real synthetic report maps to 24 intro and 8 outro bars without merging segment identities",()=>{
 const bars=mapSegments(segments,timing);
 assert.equal(bars.length,32);
 assert.equal(bars.filter(b=>b.label==="intro").length,24);
 assert.equal(bars.filter(b=>b.label==="outro").length,8);
 assert.deepEqual([bars[0].segmentId,bars[8].segmentId,bars[16].segmentId,bars[24].segmentId],[1,2,3,4]);
});
test("manual corrections preserve original suggestions and measure numbers",()=>{
 const bars=mapSegments(segments,timing);
 const edited=editRange(bars,9,16,"verse");
 assert.equal(bars[8].label,"intro");
 assert.equal(edited[8].label,"verse");
 assert.equal(edited[15].source,"manual");
 assert.deepEqual(edited[16],bars[16]);
 assert.deepEqual(edited.map(b=>b.measure),bars.map(b=>b.measure));
 assert.throws(()=>editRange(bars,0,4,"chorus"));
 assert.throws(()=>editRange(bars,1,33,"chorus"));
 assert.throws(()=>editRange(bars,1,4,"constructor"));
});
test("nonzero audio offset, unknown gaps, pre-chorus normalization, tie goes to earlier segment",()=>{
 const bars=mapSegments([{start:.24,end:1.24,label:"pre-chorus"},{start:1.24,end:2.24,label:"chorus"}],{bpm:120,offset:.24,measures:2});
 assert.equal(bars[0].label,"prechorus");
 assert.equal(bars[1].label,"unknown");
 assert.equal(mapSegments([{start:0,end:1,label:"constructor"}],{bpm:120,measures:1})[0].label,"unknown");
 assert.equal(Object.keys(TYPES).length,10);
});
test("reject invalid and overlapping timings",()=>{
 assert.throws(()=>mapSegments(segments,{...timing,bpm:0}));
 assert.throws(()=>mapSegments([{start:0,end:2},{start:1,end:3}],timing));
 assert.throws(()=>mapSegments([{start:0,end:NaN}],timing));
 assert.throws(()=>mapSegments(segments,{...timing,measures:10001}));
});

test("record validation binds palette and bars to exact score fingerprint",()=>{
 const {defaults,validateRecord}=require("../experiments/structure/sections.js");
 const fingerprint="a".repeat(64);
 const bars=mapSegments(segments,timing);
 const record={version:2,fingerprint,timing,bars,palette:{...defaults(),intro:"#123abc"},enabled:true};
 const r=validateRecord(record,fingerprint,timing);
 assert.deepEqual(r,record);
 assert.throws(()=>validateRecord(record,"b".repeat(64),timing));
 assert.throws(()=>validateRecord({...record,timing:{...timing,bpm:121}},fingerprint,timing));
 assert.throws(()=>validateRecord({...record,palette:{...defaults(),intro:"red"}},fingerprint,timing));
 assert.throws(()=>validateRecord({...record,bars:bars.map((b,i)=>i===0?{...b,label:"constructor"}:b)},fingerprint,timing));
});

test("variable bar clock drives section overlap and audio navigation",()=>{
 const {barBoundaries,barAtTime,defaults,validateRecord}=require("../experiments/structure/sections.js");
 const meta={bpm:120,offset:.25,measures:3,measureBpms:[120,100,150]};
 const starts=barBoundaries(meta);
 assert.deepEqual(starts,[.25,2.25,4.65,6.25]);
 assert.equal(barAtTime(starts,0),0);
 assert.equal(barAtTime(starts,4.5),1);
 assert.equal(barAtTime(starts,starts[2]),2);
 assert.equal(barAtTime(starts,100),2);
 const bars=mapSegments([{start:.25,end:4.65,label:"verse"},{start:4.65,end:6.25,label:"chorus"}],meta);
 assert.deepEqual(bars.map(b=>b.label),["verse","verse","chorus"]);
 const fingerprint="a".repeat(64);
 const record={version:2,fingerprint,timing:meta,bars,palette:defaults(),enabled:true};
 assert.deepEqual(validateRecord(record,fingerprint,meta),record);
 assert.throws(()=>validateRecord(record,fingerprint,{...meta,measureBpms:[120,120,150]}));
 assert.throws(()=>barBoundaries({...meta,measureBpms:[120,0,150]}));
 assert.throws(()=>barBoundaries({...meta,measureBpms:[120]}));
});
