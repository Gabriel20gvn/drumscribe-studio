const {chromium}=require("playwright");
const assert=require("node:assert/strict");
const fs=require("node:fs");
(async()=>{
 const origin=process.env.DRUMSCRIBE_ORIGIN,auth={username:process.env.DRUMSCRIBE_USER,password:process.env.DRUMSCRIBE_PASSWORD};
 const browser=await chromium.launch({headless:true,args:["--no-sandbox"],...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
 const ctx=await browser.newContext({httpCredentials:{...auth,origin},viewport:{width:390,height:844}}),page=await ctx.newPage(),errors=[];
 page.on("pageerror",e=>errors.push(e.message));
 try{
  const anon=await browser.newContext();
  assert.equal((await anon.request.get(origin+"/api/studio")).status(),401);await anon.close();
  assert.equal((await ctx.request.post(origin+"/api/studio/generate",{headers:{"Content-Type":"audio/wav"},data:Buffer.from("bad")})).status(),403);
  assert.equal((await ctx.request.post(origin+"/api/studio/generate",{headers:{"Origin":origin,"Content-Type":"audio/wav"},data:Buffer.from("bad")})).status(),415);
  await page.goto(origin+"/experiments/structure/");
  await page.locator("#studio-panel").waitFor({state:"visible"});
  await page.waitForFunction(()=>renderReady);
  await page.locator("#studio-title").fill("Teste de integração");
  await page.locator("#studio-file").setInputFiles(process.env.STUDIO_FIXTURE);
  await page.locator("#studio-generate").click();
  await page.waitForFunction(()=>document.getElementById("studio-status").textContent.includes("Partitura pronta"),{},{timeout:1220000});
  const s=await (await ctx.request.get(origin+"/api/studio/status")).json();
  console.log("Generation result",JSON.stringify(s));
  assert.equal(s.status,"completed");assert.equal(s.sections,"suggested",JSON.stringify(s));assert.ok(s.measures>0);
  assert.ok(s.performance.worker_total_seconds>0);
  assert.ok(s.performance.peak_worker_rss_mib>0);
  assert.ok(s.performance.sampled_server_tree_rss_mib>0);
  assert.ok(s.performance.rss_samples>1);
  assert.equal(s.performance.architecture,process.env.DRUMSCRIBE_STUDIO_MODE||"split");
  if(s.performance.architecture==="split"){assert.equal(s.performance.stages_sequential,true);assert.equal(s.performance.original_output_hashes_verified,true);}
  if(process.env.STUDIO_EXPECT_FULL==="1"){assert.equal(s.performance.audio_seconds,300);assert.ok(Math.abs(s.bpm-120)<2);assert.ok(Math.abs(s.measures-150)<=2);}
  assert.ok(s.output_bytes>0);
  await page.locator("#studio-open").click();
  await page.waitForFunction(id=>remote?.id===id&&renderReady,s.id,{timeout:90000});
  assert.equal(await page.evaluate(()=>remote.revision),1);
  assert.equal(await page.locator("#staff .staff-section").count(),s.measures);
  const score=await (await ctx.request.get(origin+"/api/section-library/"+s.id+"/score")).body();
  const exportedGrid=score.toString("utf8").match(/<divisions>\s*(\d+)\s*<\/divisions>/)?.[1];
  assert.ok(["4","12"].includes(exportedGrid));
  const triplet=exportedGrid==="12";
  if(triplet){
   const details=await page.evaluate(bytes=>{
    const data=new Uint8Array(bytes);
    const bars=parseDrumGrid(data);
    const xml=new DOMParser().parseFromString(new TextDecoder().decode(data),"application/xml");
    const expected=[];
    const laneById={"P1-I37":"Bu","P1-I39":"Cx","P1-I43":"Ch","P1-I48":"Tm","P1-I50":"Cr"};
    for(const m of xml.querySelectorAll("part > measure")){
     let cursor=0,onset=0;const hits=new Set();
     for(const el of m.children){
      const d=Number(el.querySelector("duration")?.textContent||0);
      if(el.localName==="backup"){cursor-=d;continue}
      if(el.localName==="forward"){cursor+=d;continue}
      if(el.localName!=="note")continue;
      const chord=!!el.querySelector("chord");if(!chord)onset=cursor;
      const lane=laneById[el.querySelector("instrument")?.getAttribute("id")];
      if(lane)hits.add(`${onset}:${lane}`);
      if(!chord)cursor+=d;
     }
     expected.push([...hits].sort());
    }
    const actual=bars.map(bar=>bar.slots.flatMap((slot,i)=>[...slot.keys()].map(lane=>`${i}:${lane}`)).sort());
    return {expected,actual,slots:bars.map(bar=>bar.slots.length),staffBars:api.score.masterBars.length,unchanged:formatGeneratedDrumScore(data)===data};
   },[...score]);
   assert.equal(details.staffBars,s.measures);
   assert.ok(details.unchanged);
   assert.ok(details.slots.every(n=>n===48));
   assert.deepEqual(details.actual,details.expected);
   await page.locator("#view").selectOption("grid");
   assert.equal(await page.locator("#grid .drum-grid-card").count(),s.measures);
   assert.equal(await page.locator("#grid .drum-grid-card").first().locator(".grid-count").count(),48);
   await page.locator("#view").selectOption("staff");
   await page.waitForFunction(()=>renderReady);
  }
  await page.locator("#from").fill("1");await page.locator("#to").fill("2");
  await page.locator("#type").selectOption("chorus");await page.locator("#apply").click();
  await page.locator("#color-chorus").evaluate(el=>{el.value="#123abc";el.dispatchEvent(new Event("input",{bubbles:true}))});
  await page.locator("#library-save").click();
  await page.waitForFunction(()=>remote?.revision===2);
  await page.locator("#studio-audio").click();
  await page.waitForFunction(()=>Number.isFinite(audio.duration)&&audio.duration>0);
  if(triplet){
   await page.evaluate(async()=>{audio.muted=true;audio.currentTime=barBoundaries(timing)[1]+0.1;await audio.play()});
   const start=await page.evaluate(()=>audio.currentTime);
   await page.waitForFunction(t=>audio.currentTime>t+0.15,start);
   await page.evaluate(()=>audio.pause());
   assert.equal(await page.locator("#score-current").textContent(),"2");
   assert.equal(await page.locator("#staff .preview-cursor").isVisible(),true);
   const tempoCheck=await page.evaluate(bytes=>{
    const xml=new DOMParser().parseFromString(new TextDecoder().decode(new Uint8Array(bytes)),"application/xml");
    let bpm=timing.bpm;
    const expected=[...xml.querySelectorAll("part > measure")].map(m=>{
     for(const sound of m.querySelectorAll("direction > sound[tempo]"))bpm=Number(sound.getAttribute("tempo"));
     return bpm;
    });
    return {expected,actual:timing.measureBpms??Array(timing.measures).fill(timing.bpm)};
   },[...score]);
   assert.deepEqual(tempoCheck.actual,tempoCheck.expected);
   console.log("Triplet grid, AlphaTab bar count and audio-follow playback verified");
  }
  assert.equal((await ctx.request.get(origin+"/api/studio/media/"+s.id+"/meta.json")).status(),404);
  assert.equal((await ctx.request.get(origin+"/api/studio/media/"+s.id+"/partitura_bateria.mid")).status(),200);
  const zip=await ctx.request.get(origin+"/api/studio/media/"+s.id+"/audio_kit_bateria.zip",{headers:{Range:"bytes=0-3"}});
  assert.equal(zip.status(),206);assert.equal((await zip.body()).subarray(0,2).toString(),"PK");
  await page.reload();await page.waitForFunction(()=>renderReady);
  await page.locator("#library-connect").click();
  await page.locator("#library-item").selectOption(s.id);await page.locator("#library-open").click();
  await page.waitForFunction(()=>remote?.revision===2&&renderReady);
  assert.equal(await page.locator("#color-chorus").inputValue(),"#123abc");
  assert.deepEqual(await page.evaluate(()=>marks.slice(0,2).map(m=>[m.label,m.source])),[["chorus","manual"],["chorus","manual"]]);
  await page.locator("#enabled").uncheck();assert.equal(await page.locator("#staff .staff-section").count(),0);
  await page.locator("#enabled").check();
  assert.deepEqual(await (await ctx.request.get(origin+"/api/section-library/"+s.id+"/score")).body(),score);
  assert.deepEqual(errors,[]);
  fs.mkdirSync("studio-results",{recursive:true});
  await page.screenshot({path:"studio-results/mobile.png"});
  fs.writeFileSync("studio-results/score.musicxml",score);
  fs.writeFileSync("studio-results/report.json",JSON.stringify({status:"passed",id:s.id,measures:s.measures,bpm:s.bpm,section_status:s.sections,revision:2,score_unchanged:true,score_sha256:require("node:crypto").createHash("sha256").update(score).digest("hex"),audio_playable:true,authenticated:true,output_bytes:s.output_bytes,performance:s.performance,limitations:"Synthetic local research fixture only; sampled aggregate RSS may double count shared pages and miss brief peaks"},null,2));
  console.log("PASS",JSON.stringify(s));
  }catch(e){console.error("Browser errors",errors);console.error("Status",await page.locator("#studio-status").textContent().catch(()=>null));fs.mkdirSync("studio-results",{recursive:true});await page.screenshot({path:"studio-results/failure.png"}).catch(()=>{});throw e}
 finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
