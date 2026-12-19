// Headless QA against a local rolling concert feed.
const {chromium}=require("playwright-core"),assert=require("node:assert/strict"),path=require("node:path");
const [url,dir]=process.argv.slice(2);
(async()=>{
 const browser=await chromium.launch({channel:"chrome",args:["--enable-unsafe-swiftshader"]});
 const errors=[];
 try{
  async function participant(width,height){
   const page=await browser.newPage({viewport:{width,height}});
   page.setDefaultTimeout(8000);
   page.on("pageerror",e=>{console.error(e.message);errors.push(String(e))});
   page.on("console",m=>{if(m.type()==="warning")console.error(m.text().slice(0,140))});
   if(process.argv.includes("--audio"))await page.addInitScript(()=>{
    const start=AudioBufferSourceNode.prototype.start;
    window.sounds=[];
    AudioBufferSourceNode.prototype.start=function(...args){
     const data=this.buffer.getChannelData(0);
     if(data.length>128)window.sounds.push({start:args[0],end:args[0]+this.buffer.duration-(args[1]||0),
      level:data.reduce((sum,v)=>sum+v*v,0)/data.length});
     return start.apply(this,args);
    };
   });
   await page.goto(url);
   await page.waitForFunction(()=>Number(document.querySelector("#view").dataset.sequence)>0||document.querySelector("#room").textContent.includes("확인 필요"));
   if(!await page.locator("#view").getAttribute("data-sequence"))throw Error(await page.locator("#message").textContent());
   return page;
  }
  const a=await participant(1200,960),b=await participant(390,844);
  const seq=p=>p.locator("#view").getAttribute("data-sequence").then(Number);
  await b.locator("#quality").selectOption("points");
  assert.equal(await a.locator("#quality").inputValue(),"smooth");
  await b.locator("#quality").selectOption("smooth");
  const start=await seq(a);
  await a.locator("#compose").click();
  await a.keyboard.press("4");
  await a.waitForFunction(()=>document.querySelector("#angle").textContent.includes("팔로우"));
  await b.keyboard.press("3");
  await b.waitForFunction(()=>document.querySelector("#angle").textContent.includes("무대 위"));
  await a.waitForFunction(n=>Number(document.querySelector("#view").dataset.sequence)>n+15,start);
  assert.equal(await b.locator("#range").isVisible(),false);
  assert.equal(await a.locator("#range").isVisible(),true);
  assert.equal(await b.evaluate(()=>document.body.scrollWidth),390);
  if(process.argv.includes("--audio")){
   for(const p of [a,b]){
    await p.locator("#sound").click();
    await p.waitForFunction(()=>window.sounds.length>=5);
   }
   await b.waitForFunction(()=>window.sounds.length>=24);
   for(const p of [a,b]){
    const stats=await p.evaluate(()=>({
     age:Number(document.querySelector("#view").dataset.age),
     lead:Number(document.querySelector("#sound").dataset.lead),
     count:window.sounds.length,
     gaps:window.sounds.filter((v,i,a)=>i&&Math.abs(v.start-a[i-1].end)>.002).length,
     power:window.sounds.reduce((s,x)=>s+x.level,0)
    }));
    console.log(stats);
    assert(stats.age>=.418&&stats.age<.75&&stats.power>0&&stats.gaps<3);
   }
   if(process.argv.includes("--record")){
    await a.locator("#record").click();
    assert.equal(await b.locator("#record").getAttribute("aria-pressed"),"false");
    await a.keyboard.press("2");
    await a.waitForTimeout(1200);
    await a.keyboard.press("3");
    await a.waitForTimeout(1700);
    const download=a.waitForEvent("download");
    await a.locator("#record").click();
    const file=await download;
    await file.saveAs(path.join(dir,"MyView"+path.extname(file.suggestedFilename())));
    assert.match(await a.locator("#duration").textContent(),/음향 포함/);
   }
   await a.locator("#sound").click();
   await a.waitForFunction(()=>Number(document.querySelector("#view").dataset.age)<.3);
   assert.equal(await b.locator("#sound").getAttribute("aria-pressed"),"true");
  }
  await a.screenshot({path:path.join(dir,"live.png"),fullPage:true});
  await b.screenshot({path:path.join(dir,"mobile.png"),fullPage:true});
  console.log("two continuous viewers",start,await seq(a),await seq(b));
  assert.deepEqual(errors,[]);
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
