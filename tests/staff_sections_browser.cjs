// Real Chromium test of the isolated AlphaTab preview; no user audio.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
(async()=>{
 const browser=await chromium.launch({headless:true,args:["--no-sandbox"],...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
 const page=await browser.newPage({viewport:{width:390,height:844}});
 const errors=[];
 page.on("pageerror",e=>errors.push(e.message));
 try{
  await page.goto("http://127.0.0.1:8765/experiments/structure/",{waitUntil:"domcontentloaded"});
  // Off-screen SVG blocks may be detached by AlphaTab's lazy renderer.
  // Bounds and overlay readiness are independent of SVG visibility.
  const ready=async(stage)=>{
   console.log("Checking:",stage);
   await page.waitForFunction(()=>renderReady &&
    document.querySelectorAll("#staff .staff-section").length===32 &&
    [...document.querySelectorAll("#staff .staff-section")].every(b=>b.offsetWidth>0&&b.offsetHeight>0),{},{timeout:30000});
  };
  await ready("initial layout");
  assert.equal(await page.locator("#score-bars").textContent(),"32");
  assert.equal(await page.locator("#score-bpm").textContent(),"120");
  assert.equal(await page.locator("#section-timeline button").count(),2);
  assert.equal(await page.locator("#section-timeline button").first().getAttribute("aria-label"),"Introdução · compassos 1–24");
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1),"Mobile layout must not overflow viewport");
  await page.locator('#staff .staff-section[data-measure="1"]').scrollIntoViewIfNeeded();
  await page.waitForFunction(()=>!!document.querySelector("#staff .at-surface svg"));
  console.log("Visible SVG verified");
  assert.equal(await page.locator('#staff .staff-section[data-section="intro"]').count(),24);
  assert.equal(await page.locator('#staff .staff-section[data-section="outro"]').count(),8);
  const geometry=()=>page.locator("#staff .staff-section").evaluateAll(nodes=>nodes.map(n=>({x:n.offsetLeft,y:n.offsetTop,w:n.offsetWidth,h:n.offsetHeight})));
  const before=await geometry();
  assert.ok(before.every(b=>b.w>0&&b.h>0));
  // AlphaTab lazily renders visible SVG blocks as the viewport scrolls.
  // Compare actual musical data rather than transient surface HTML.
  const snapshot=()=>page.evaluate(()=>({
   tempo:api.score.tempo,
   masterBars:api.score.masterBars.map(b=>({index:b.index,start:b.start,duration:b.calculateDuration()})),
   tracks:api.score.tracks.map(t=>t.staves.map(s=>s.bars.map(b=>b.voices.map(v=>v.beats.map(beat=>({
    duration:beat.duration,playbackStart:beat.playbackStart,playbackDuration:beat.playbackDuration,
    notes:beat.notes.map(n=>({percussionArticulation:n.percussionArticulation,realValue:n.realValue,octave:n.octave,tone:n.tone,string:n.string,fret:n.fret}))
   })))))) 
  }));
  const originalNotes=await snapshot();
  assert.equal(originalNotes.masterBars.length,32);
  assert.ok(originalNotes.tracks.flat(5).some(b=>b?.notes?.length>0),"Expected actual rendered musical notes");
  await page.locator("#apply").click();
  assert.equal(await page.locator('#staff .staff-section[data-section="verse"]').count(),8);
  assert.equal(await page.locator("#section-timeline button").count(),4);
  assert.deepEqual(await snapshot(),originalNotes,"Overlay must not change musical notes or timing");
  await page.locator("#enabled").uncheck();
  assert.equal(await page.locator("#staff .staff-section").count(),0);
  assert.equal(await page.locator("#timeline-region").isVisible(),false);
  await page.locator("#enabled").check();
  await ready("colors re-enabled");
  await page.locator("#layout").selectOption("4");
  await ready("four bars per row");
  assert.notDeepEqual(await geometry(),before,"Layout must update overlay geometry");
  const layout=await geometry();
  await page.locator("#zoom").selectOption("1.2");
  await ready("zoom");
  assert.notDeepEqual(await geometry(),layout,"Zoom must update overlay geometry");
  await page.setViewportSize({width:900,height:850});
  await page.waitForTimeout(500);
  await ready("resize");
  assert.ok((await geometry()).every(b=>b.w>0&&b.h>0));
  await page.locator("#view").selectOption("grid");
  assert.equal(await page.locator("#grid .section-colored").count(),32);
  await page.locator("#view").selectOption("staff");
  await ready("return to staff");
  // A silent, generated WAV verifies navigation without external music.
  const sampleRate=8000, duration=65, samples=sampleRate*duration;
  const wav=Buffer.alloc(44+samples*2);
  wav.write("RIFF",0);wav.writeUInt32LE(wav.length-8,4);wav.write("WAVEfmt ",8);
  wav.writeUInt32LE(16,16);wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);
  wav.writeUInt32LE(sampleRate,24);wav.writeUInt32LE(sampleRate*2,28);wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);
  wav.write("data",36);wav.writeUInt32LE(samples*2,40);
  await page.locator("#audio-file").setInputFiles({name:"synthetic-silence.wav",mimeType:"audio/wav",buffer:wav});
  await page.waitForFunction(()=>Number.isFinite(document.getElementById("audio").duration));
  await page.locator("#section-timeline").getByRole("button",{name:"Verso · compassos 9–16",exact:true}).click();
  await page.waitForFunction(()=>Math.abs(document.getElementById("audio").currentTime-16.24)<.1);
  assert.equal(await page.locator("#staff .preview-cursor").isVisible(),true);
  assert.equal(await page.locator("#score-current").textContent(),"9");
  await page.locator("#jump-bar").fill("13");await page.locator("#jump-go").click();
  await page.waitForFunction(()=>Math.abs(document.getElementById("audio").currentTime-24.24)<.1);
  await page.locator("#audio").evaluate(a=>{a.currentTime=48.5});
  await page.waitForFunction(()=>{
   const c=document.querySelector("#staff .preview-cursor"), b=document.querySelector('#staff .staff-section[data-measure="25"]');
   return c&&b&&Math.abs(c.offsetTop-b.offsetTop)<2&&Math.abs(c.offsetLeft-b.offsetLeft)<2;
  });
  assert.deepEqual(await snapshot(),originalNotes,"Layout changes must preserve musical data");
  console.log("Checking: custom palette, persistence and score isolation");
  await page.locator("#color-verse").evaluate(el=>{el.value="#123abc";el.dispatchEvent(new Event("input",{bubbles:true}))});
  assert.equal(await page.locator('#staff .staff-section[data-section="verse"]').first().evaluate(n=>n.style.borderTopColor),"rgb(18, 58, 188)");
  assert.equal(await page.locator('#grid .section-colored').nth(8).evaluate(n=>n.style.getPropertyValue("--section-color")),"#123abc");
  await page.locator("#save-sections").click();
  await page.waitForFunction(()=>document.getElementById("save-state").textContent.startsWith("Marcações e cores salvas"));
  const stored=await page.evaluate(()=>record());
  const originalXml=await page.evaluate(()=>new TextDecoder().decode(demoXml()));
  await page.reload({waitUntil:"domcontentloaded"});
  await ready("restored score");
  assert.equal(await page.locator("#color-verse").inputValue(),"#123abc");
  assert.equal(await page.locator('#staff .staff-section[data-section="verse"]').count(),8);
  assert.deepEqual(await page.evaluate(()=>record()),stored);
  // Different score bytes with the same timing and bar count must not reuse metadata.
  const other=originalXml.replace("<part-name>Drums</part-name>","<part-name>Other drums</part-name>");
  await page.locator("#xml").setInputFiles({name:"different.musicxml",mimeType:"application/xml",buffer:Buffer.from(other)});
  await page.waitForFunction(id=>fingerprint&&fingerprint!==id&&renderReady&&marks.every(m=>m.label==="unknown"),stored.fingerprint);
  await ready("other score");
  assert.equal(await page.locator("#color-verse").inputValue(),"#15803d");
  await page.locator("#json").setInputFiles({name:"wrong.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(stored))});
  await page.waitForFunction(()=>document.getElementById("status").textContent.includes("outra partitura"));
  assert.equal(await page.locator('#staff .staff-section[data-section="verse"]').count(),0);
  await page.locator("#sample").click();
  await page.waitForFunction(id=>fingerprint===id&&renderReady&&marks[8]?.label==="verse",stored.fingerprint);
  await ready("original score restored");
  assert.equal(await page.locator("#color-verse").inputValue(),"#123abc");
  await page.locator("#reset-colors").click();
  assert.equal(await page.locator("#color-verse").inputValue(),"#15803d");
  assert.deepEqual(await snapshot(),originalNotes,"Saved metadata must not alter musical data");
  const variable=originalXml.replace('<measure number="2">','<measure number="2"><direction><direction-type><metronome><beat-unit>quarter</beat-unit><per-minute>100</per-minute></metronome></direction-type><sound tempo="100"/></direction>');
  assert.notEqual(variable,originalXml);
  await page.locator("#xml").setInputFiles({name:"variable.musicxml",mimeType:"application/xml",buffer:Buffer.from(variable)});
  await page.waitForFunction(()=>timing.measureBpms?.[1]===100&&renderReady);
  const boundaries=await page.evaluate(()=>barBoundaries(timing).slice(0,4).map(t=>t-timing.offset));
  [0,2,4.4,6.8].forEach((v,i)=>assert.ok(Math.abs(boundaries[i]-v)<1e-9));
  await page.locator("#sample").click();
  await page.waitForFunction(()=>timing.measureBpms===undefined&&renderReady);
  assert.deepEqual(errors,[]);
  fs.mkdirSync("section-browser-results",{recursive:true});
  await page.locator("#score-workspace").scrollIntoViewIfNeeded();
  await page.screenshot({path:"section-browser-results/desktop.png",fullPage:false});
  await page.setViewportSize({width:390,height:844});await page.waitForTimeout(500);await ready("mobile return");
  await page.locator("#score-workspace").scrollIntoViewIfNeeded();await page.screenshot({path:"section-browser-results/preview.png",fullPage:false});
  fs.writeFileSync("section-browser-results/report.json",JSON.stringify({status:"passed",responsive_layout:true,section_timeline:true,bar_jump:true,measures:32,manual_edit:8,original_notes_unchanged:true,toggle:true,layout:true,zoom:true,resize:true,grid_switch:true,audio_seek:true,cursor:true,custom_palette:true,local_persistence:true,score_isolation:true,wrong_score_import_rejected:true,limitations:"Isolated preview, generated silence for seek; not the production player, real music, or Safari."},null,2));
  console.log("Browser checks passed: AlphaTab overlays, edit, toggle, layout, zoom, resize, grid, audio seek and cursor.");
 }catch(e){
  fs.mkdirSync("section-browser-results",{recursive:true});
  await page.screenshot({path:"section-browser-results/failure.png",fullPage:false}).catch(()=>{});
  const diagnostics=await page.evaluate(()=>({
   ready:typeof renderReady==="undefined"?null:renderReady,
   staffStatus:document.getElementById("staff-status")?.textContent,
   colors:document.querySelectorAll("#staff .staff-section").length,
   svgCount:document.querySelectorAll("#staff svg").length,
   modelBars:typeof api==="undefined"?null:api?.score?.masterBars?.length,
   view:document.getElementById("view")?.value,
   scrollY:window.scrollY,
   audioTime:document.getElementById("audio")?.currentTime
  })).catch(()=>null);
  console.log("Browser diagnostics:",JSON.stringify({diagnostics,pageErrors:errors}));
  fs.writeFileSync("section-browser-results/failure.json",JSON.stringify({error:String(e),pageErrors:errors,diagnostics},null,2));
  throw e;
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
