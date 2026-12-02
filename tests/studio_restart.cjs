const {chromium}=require("playwright");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const crypto=require("node:crypto");
(async()=>{
 const report=JSON.parse(fs.readFileSync("studio-results/report.json","utf8"));
 const origin=process.env.DRUMSCRIBE_ORIGIN;
 const browser=await chromium.launch({headless:true,args:["--no-sandbox"],...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
 try{
  const ctx=await browser.newContext({httpCredentials:{username:process.env.DRUMSCRIBE_USER,password:process.env.DRUMSCRIBE_PASSWORD,origin},viewport:{width:390,height:844}});
  const p=await ctx.newPage(),errors=[];p.on("pageerror",e=>errors.push(e.message));
  const s=await (await ctx.request.get(origin+"/api/studio/status")).json();assert.equal(s.status,"idle");
  await p.goto(origin+"/experiments/structure/");
  await p.waitForFunction(()=>renderReady);
  await p.locator("#library-connect").click();
  await p.locator("#library-item").selectOption(report.id);
  await p.locator("#library-open").click();
  await p.waitForFunction(id=>remote?.id===id&&remote.revision===2&&renderReady,report.id,{timeout:90000});
  assert.equal(await p.locator("#color-chorus").inputValue(),"#123abc");
  assert.deepEqual(await p.evaluate(()=>marks.slice(0,2).map(m=>[m.label,m.source])),[["chorus","manual"],["chorus","manual"]]);
  const score=await (await ctx.request.get(origin+"/api/section-library/"+report.id+"/score")).body();
  assert.equal(crypto.createHash("sha256").update(score).digest("hex"),report.score_sha256);
  assert.deepEqual(errors,[]);
  report.server_restart_verified=true;report.new_browser_verified=true;
  fs.writeFileSync("studio-results/report.json",JSON.stringify(report,null,2));
  console.log("Restart verified",JSON.stringify(report));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
