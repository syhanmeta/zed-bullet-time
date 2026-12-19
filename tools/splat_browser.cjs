// Compare two packed frames at a fixed camera pose. Run with a folder containing
// base.bin and detail.bin, using the same scene centred 3 m from the lens.
const {chromium}=require("playwright-core");
const fs=require("node:fs"),path=require("node:path"),assert=require("node:assert/strict");
const dir=process.argv[2];
(async()=>{
 const browser=await chromium.launch({channel:"chrome",args:["--enable-unsafe-swiftshader"]});
 try{
  const page=await browser.newPage();
  await page.route("http://stage.test/**",route=>{
   const file=new URL(route.request().url()).pathname.slice(1);
   if(!file)return route.fulfill({contentType:"text/html",body:"<html></html>"});
   if(["stage.js","btmath.js"].includes(file))return route.fulfill({path:path.join(__dirname,"../viewer",file),contentType:"application/javascript"});
   if(["base.bin","detail.bin"].includes(file))return route.fulfill({path:path.join(dir,file)});
   return route.abort();
  });
  await page.goto("http://stage.test/");
  const images=await page.evaluate(async()=>{
   const {renderer}=await import("./stage.js");
   const c=document.createElement("canvas");
   c.width=960;c.height=540;
   const gl=c.getContext("webgl2",{alpha:false,preserveDrawingBuffer:true});
   const r=renderer(c,false),result={};
   let fallback=false;
   c.addEventListener("splatfallback",()=>fallback=true);
   for(const name of ["points","smooth","detail","reset"]){
    r.update(await (await fetch(name==="detail"?"detail.bin":"base.bin")).arrayBuffer());
    r.smooth(name==="smooth"||name==="detail");
    r.draw({target:[0,0,0],r:3,a:0,e:0},960,540);
    if(gl.getError()||fallback)throw Error("WebGL splat failure");
    result[name]=c.toDataURL().split(",")[1];
   }
   return result;
  });
  assert.ok(images.points===images.reset && images.points!==images.smooth && images.smooth!==images.detail);
  for(const name of ["points","smooth","detail"])fs.writeFileSync(path.join(dir,name+".png"),Buffer.from(images[name],"base64"));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
