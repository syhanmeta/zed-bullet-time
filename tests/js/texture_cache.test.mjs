import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";
import test from "node:test";

test("long take bounds textures and releases evicted RGB/depth pairs after seek", async () => {
  const source = readFileSync(new URL("../../viewer/viewer.js", import.meta.url), "utf8");
  const funcs = source.slice(source.indexOf("const resident ="), source.indexOf("// ------------------------------------------------------------------ scene setup"));
  const S = {frames: Array(1800), cams: Array.from({length:4}, () => ({tex:[]})), pos:0};
  let released = 0;
  const ctx = vm.createContext({S, M:{gpuBytes:() => 4*480*270*6}, gl:{deleteTexture:() => released++},
    $:() => ({}), loadFrame: async (p,i) => { S.cams[i].tex[p]={rgb:{},depth:{}}; }});
  await vm.runInContext(funcs+"\nloadAll()", ctx);
  const count = S.cams[0].tex.filter(Boolean).length;
  assert.ok(count > 0 && count*4*480*270*6 <= 128*1024**2);
  S.pos = 900;
  await vm.runInContext("loadAll()", ctx);
  assert.equal(released,count*4*2);
  assert.ok(S.cams.every(cam => cam.tex[900] && !cam.tex[0]));
});
