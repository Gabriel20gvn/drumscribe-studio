const {chromium}=require("playwright");
const assert=require("node:assert/strict");
const fs=require("node:fs");
(async()=>{
 const origin="http://127.0.0.1:8765";
 const browser=await chromium.launch({headless:true,args:["--no-sandbox"],...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
 const auth={username:process.env.DRUMSCRIBE_USER,password:process.env.DRUMSCRIBE_PASSWORD};
 const a=await browser.newContext({httpCredentials:{...auth,origin},viewport:{width:390,height:844}});
 const b=await browser.newContext({httpCredentials:{...auth,origin},viewport:{width:900,height:850}});
 const pages=[await a.newPage(),await b.newPage()], errors=[];
 for(const page of pages)page.on("pageerror",e=>errors.push(e.message));
 const [p,q]=pages;
 const status=(page,part)=>page.waitForFunction(part=>document.getElementById("library-status").textContent.includes(part),part,{timeout:30000});
 async function open(page,id){
  await page.locator("#library-item").selectOption(id);
  await page.locator("#library-open").click();
  await page.waitForFunction(id=>remote?.id===id&&renderReady,id,{timeout:30000});
 }
 async function edit(page,type){
  await page.locator("#type").selectOption(type);
  await page.locator("#apply").click();
 }
 try{
  const anonymous=await browser.newContext();
  assert.equal((await anonymous.request.get(origin+"/api/section-library")).status(),401);
  await anonymous.close();
  const font=await a.request.get(origin+"/vendor/alphatab/font/Bravura.woff2");
  assert.equal(font.status(),200,"Authenticated music font must be served");
  assert.ok((await font.body()).length>1000);
  assert.equal((await a.request.get(origin+"/vendor/alphatab/font/unknown.woff2")).status(),404);
  console.log("Authenticated music font route verified");
  for(const page of pages){
   await page.goto(origin+"/experiments/structure/");
   await page.waitForFunction(()=>renderReady);
   await page.locator("#library-connect").click();
   await status(page,"2 músicas disponíveis");
   await open(page,"song-a");
   assert.equal(await page.evaluate(()=>remote.revision),0);
  }
  console.log("Two isolated authenticated browsers opened the same score");
  await edit(p,"verse");
  await p.locator("#color-verse").evaluate(el=>{el.value="#123abc";el.dispatchEvent(new Event("input",{bubbles:true}))});
  await p.locator("#library-save").click();
  await status(p,"Salvo no servidor · revisão 1");
  await edit(q,"chorus");
  await q.locator("#library-save").click();
  await status(q,"Conflito:");
  assert.equal(await q.locator('#staff .staff-section[data-section="chorus"]').count(),8);
  q.once("dialog",d=>d.accept());
  await q.locator("#library-reload").click();
  await status(q,"Marcações recuperadas · revisão 1");
  assert.equal(await q.locator("#color-verse").inputValue(),"#123abc");
  assert.equal(await q.locator('#staff .staff-section[data-section="verse"]').count(),8);
  assert.equal(await q.locator('#staff .staff-section[data-section="chorus"]').count(),0);
  console.log("Conflict detected; local changes preserved until explicit reload");
  await edit(q,"bridge");
  await q.locator("#library-save").click();
  await status(q,"Salvo no servidor · revisão 2");
  await p.locator("#library-reload").click();
  await status(p,"Marcações recuperadas · revisão 2");
  assert.equal(await p.locator('#staff .staff-section[data-section="bridge"]').count(),8);
  await open(p,"song-b");
  assert.equal(await p.evaluate(()=>remote.revision),0);
  assert.equal(await p.locator('#staff .staff-section[data-section="unknown"]').count(),32);
  await open(p,"song-a");
  assert.equal(await p.evaluate(()=>remote.revision),2);
  assert.equal(await p.locator('#staff .staff-section[data-section="bridge"]').count(),8);
  assert.equal((await a.request.get(origin+"/library/song-a/meta.json")).status(),404);
  assert.equal((await a.request.get(origin+"/.git/config")).status(),404);
  assert.deepEqual(errors,[]);
  console.log("PASS: remote save, independent clients, revision conflict, reload, palette, isolation, protected assets");
  fs.mkdirSync("section-sync-results",{recursive:true});
  await p.screenshot({path:"section-sync-results/preview.png"});
  fs.writeFileSync("section-sync-results/report.json",JSON.stringify({status:"passed",clients:2,revision:2,conflict_preserved:true,score_isolation:true,private_assets:true,limitations:"Synthetic local loopback; no production server or cloud storage"},null,2));
 }catch(e){
  console.error("Browser diagnostics",JSON.stringify(errors));
  for(const page of pages)console.log("Preview state:",await page.evaluate(()=>({status:document.getElementById("status")?.textContent,staff:document.getElementById("staff-status")?.textContent,library:document.getElementById("library-status")?.textContent,ready:typeof renderReady==="undefined"?null:renderReady})).catch(()=>null));
  fs.mkdirSync("section-sync-results",{recursive:true});
  await p.screenshot({path:"section-sync-results/failure-a.png"}).catch(()=>{});
  await q.screenshot({path:"section-sync-results/failure-b.png"}).catch(()=>{});
  throw e;
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
