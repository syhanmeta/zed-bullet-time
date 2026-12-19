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
  await a.screenshot({path:path.join(dir,"live.png"),fullPage:true});
  await b.screenshot({path:path.join(dir,"mobile.png"),fullPage:true});
  console.log("two continuous viewers",start,await seq(a),await seq(b));
  assert.deepEqual(errors,[]);
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
