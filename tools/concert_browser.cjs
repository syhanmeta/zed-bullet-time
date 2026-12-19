// Integration test using a disposable headless browser. Pass demo URL, scan URL and output directory.
const {chromium}=require("playwright-core");
const assert=require("node:assert/strict"),path=require("node:path");
(async()=>{
 const [demo,scan,out]=process.argv.slice(2);
 const browser=await chromium.launch({channel:"chrome",headless:true,args:["--enable-unsafe-swiftshader"]});
 try{
  const errors=[];
  async function visit(url,width=1200,height=890){
   const page=await browser.newPage({viewport:{width,height}});
   page.on("pageerror",e=>{console.error(e.message);errors.push(e.message)});
   await page.goto(url);
   await page.waitForFunction(()=>document.querySelector("#message").textContent==="",null,{timeout:15000});
   return page;
  }
  const a=await visit(demo);
  await a.screenshot({path:path.join(out,"stage.png"),fullPage:true});
  const b=await visit(demo,390,844);
  await b.locator("#member").selectOption("2");
  await b.waitForFunction(()=>document.querySelector("#angle").textContent.includes("Iris"));
  assert.equal(await a.locator("#angle").textContent(),"무대 정면");
  await b.screenshot({path:path.join(out,"mobile.png"),fullPage:true});
  await a.mouse.move(800,300);await a.mouse.down();await a.mouse.move(300,300);await a.mouse.up();
  await a.waitForFunction(()=>document.querySelector("#angle").textContent.includes("175°"));
  await a.screenshot({path:path.join(out,"reverse.png"),fullPage:true});
  await a.keyboard.press("3");
  await a.locator("#plus").click();
  await a.waitForFunction(()=>document.querySelector("#angle").textContent.includes("32°"));
  assert.equal(await b.evaluate(()=>document.body.scrollWidth),390);
  await b.close();
  await a.close();
  const c=await visit(scan);
  await c.screenshot({path:path.join(out,"scan.png"),fullPage:true});
  await c.keyboard.press("4");
  await c.waitForFunction(()=>document.querySelector("#angle").textContent.includes("팔로우"));
  await c.mouse.move(400,250);await c.mouse.down();await c.mouse.move(650,250);await c.mouse.up();
  await c.waitForFunction(()=>document.querySelector("#angle").textContent.includes("°"));
  assert.deepEqual(errors,[]);
  console.log("PASS desktop, mobile, independent member and camera controls, RGB-D scan");
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
