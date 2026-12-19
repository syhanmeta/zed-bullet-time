import {orbitPose,viewFromPose,perspective,mat4Mul,toGL} from "./btmath.js";

const vertex = `#version 300 es
layout(location=0) in vec3 p;
layout(location=1) in vec3 rgb;
layout(location=2) in float diameter;
uniform mat4 vp;
uniform float scale;
uniform float height;
uniform bool hideWall;
uniform float pulse;
uniform float cropRadius;
uniform highp int splatPass;
out float extent;
out vec3 color;
void main(){
 gl_Position=vp*vec4(p*scale,1.);
 if(cropRadius>0. && (length(p.xz)*scale>cropRadius || p.y*scale<-.945 || p.y*scale>2.5)) gl_Position=vec4(2.,2.,2.,1.);
 if(hideWall && p.z < -2.78 && abs(p.x)<5.5 && p.y<3.2) gl_Position=vec4(2.,2.,2.,1.);
 gl_PointSize=clamp(height*diameter* (scale<.01?.002:1.)/max(.1,gl_Position.w),1.3,88.);
 extent=diameter*.002;
 if(splatPass>0){
  // Widen fine samples only. Large, sparse samples already cover the silhouette.
  gl_PointSize=clamp(gl_PointSize*mix(1.18,1.,smoothstep(.025,.065,extent)),2.,128.);
 }
 color=rgb*(1.+pulse*float(p.z< -1.75));
}`;
const fragment = `#version 300 es
precision highp float;
in vec3 color;
in float extent;
uniform highp int splatPass;
uniform float weightScale;
out vec4 pixel;
void main(){
 vec2 v=gl_PointCoord-.5;
 if(dot(v,v)>.25) discard;
 gl_FragDepth=gl_FragCoord.z;
 if(splatPass==0){
  pixel=vec4(color,1.);
  return;
 }
 // Convert the camera-space tolerance into a depth-buffer bias (near .05, far 100).
 float r2=dot(v,v)*4.;
 float bias=.050025*min(.085,extent*.8)*gl_FragCoord.w*gl_FragCoord.w;
 if(splatPass==1){
  gl_FragDepth+=bias*r2*1.1;
  pixel=vec4(0.);
 }else{
  gl_FragDepth-=bias*(1.-r2*.7);
  pixel=vec4(color,1.)*(weightScale*exp(-3.5*r2));
 }
}`;

const resolveVertex=`#version 300 es
void main(){
 vec2 pos=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
 gl_Position=vec4(pos*2.-1.,0.,1.);
}`;
const resolveFragment=`#version 300 es
precision highp float;
uniform highp sampler2D accum;
uniform highp sampler2D surface;
uniform float weightScale;
out vec4 pixel;
void main(){
 ivec2 pos=ivec2(gl_FragCoord.xy);
 vec4 sum=texelFetch(accum,pos,0);
 if(sum.a<=0.)discard;
 float opacity=smoothstep(.003,.048,sum.a/weightScale);
 pixel=vec4(sum.rgb/sum.a,opacity);
 gl_FragDepth=texelFetch(surface,pos,0).r;
}`;

function linkProgram(gl,vs,fs){
 const program=gl.createProgram();
 for(const [type,src] of [[gl.VERTEX_SHADER,vs],[gl.FRAGMENT_SHADER,fs]]){
  const shader=gl.createShader(type);
  gl.shaderSource(shader,src);gl.compileShader(shader);
  if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(shader));
  gl.attachShader(program,shader);gl.deleteShader(shader);
 }
 gl.linkProgram(program);
 if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
 return program;
}

function splatTarget(gl){
 const program=linkProgram(gl,resolveVertex,resolveFragment);
 const fbo=gl.createFramebuffer(),color=gl.createTexture(),depth=gl.createTexture();
 const half=!!gl.getExtension("EXT_color_buffer_float");
 const factor=half?1:1/12;
 gl.useProgram(program);
 gl.uniform1i(gl.getUniformLocation(program,"accum"),0);
 gl.uniform1i(gl.getUniformLocation(program,"surface"),1);
 gl.uniform1f(gl.getUniformLocation(program,"weightScale"),factor);
 let width=0,height=0;
 function attach(texture,attachment,format,type,dataType){
  gl.bindTexture(gl.TEXTURE_2D,texture);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.NEAREST);
  gl.texImage2D(gl.TEXTURE_2D,0,format,width,height,0,type,dataType,null);
  gl.framebufferTexture2D(gl.FRAMEBUFFER,attachment,gl.TEXTURE_2D,texture,0);
 }
 return {
  factor,
  begin(w,h){
   gl.bindFramebuffer(gl.FRAMEBUFFER,fbo);
   if(width!==w||height!==h){
    width=w;height=h;
    attach(color,gl.COLOR_ATTACHMENT0,half?gl.RGBA16F:gl.RGBA8,gl.RGBA,half?gl.HALF_FLOAT:gl.UNSIGNED_BYTE);
    attach(depth,gl.DEPTH_ATTACHMENT,gl.DEPTH_COMPONENT24,gl.DEPTH_COMPONENT,gl.UNSIGNED_INT);
    if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE){
     gl.bindFramebuffer(gl.FRAMEBUFFER,null);width=0;
     return false;
    }
   }
   gl.clearColor(0,0,0,0);
   gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
   gl.clearColor(.045,.032,.106,1);
   return true;
  },
  resolve(){
   gl.bindFramebuffer(gl.FRAMEBUFFER,null);
   gl.useProgram(program);gl.bindVertexArray(null);
   gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,depth);
   gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,color);
   gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
   gl.drawArrays(gl.TRIANGLES,0,3);
  }
 };
}

export function renderer(canvas,demo) {
 const gl=canvas.getContext("webgl2",{alpha:false,antialias:true});
 if(!gl)throw Error("WebGL 2를 지원하는 브라우저에서 열어 주세요.");
 const prog=linkProgram(gl,vertex,fragment);
 let smooth=!demo,target=null;
 gl.useProgram(prog);
 gl.enable(gl.DEPTH_TEST);
 gl.clearColor(.045,.032,.106,1);
 const loc=key=>gl.getUniformLocation(prog,key);
 const vp=loc("vp"), height=loc("height");
 const unit=loc("scale"),crop=loc("cropRadius");
 let venue=null,cutoff=0;
 function layer(raw){
  const buffer=gl.createBuffer(),vao=gl.createVertexArray();
  gl.bindVertexArray(vao);gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
  gl.enableVertexAttribArray(0);gl.enableVertexAttribArray(1);
  gl.vertexAttribPointer(0,3,raw?gl.SHORT:gl.FLOAT,false,raw?10:28,0);
  gl.vertexAttribPointer(1,3,raw?gl.UNSIGNED_BYTE:gl.FLOAT,raw,raw?10:28,raw?6:12);
  gl.enableVertexAttribArray(2);
  gl.vertexAttribPointer(2,1,raw?gl.UNSIGNED_BYTE:gl.FLOAT,false,raw?10:28,raw?9:24);
  let count=0;
  return {
   upload(data){
    count=data.byteLength/(raw?10:28);
    gl.bindBuffer(gl.ARRAY_BUFFER,buffer);gl.bufferData(gl.ARRAY_BUFFER,data,gl.DYNAMIC_DRAW);
   },
   draw(){gl.bindVertexArray(vao);gl.drawArrays(gl.POINTS,0,count)}
  };
 }
 const scene=layer(!demo),actors=layer(false);
 if(demo)scene.upload(arena());
 const wall=loc("hideWall"),pulse=loc("pulse"),pass=loc("splatPass"),weight=loc("weightScale");
 function gaussian(width,h){
  if(!target){
   target=splatTarget(gl);
   gl.useProgram(prog);
   gl.uniform1f(weight,target.factor);
  }
  if(!target.begin(width,h))return false;
  gl.uniform1i(pass,1);
  gl.colorMask(false,false,false,false);
  scene.draw();
  gl.colorMask(true,true,true,true);
  gl.uniform1i(pass,2);
  gl.depthMask(false);
  gl.enable(gl.BLEND);gl.blendFunc(gl.ONE,gl.ONE);
  scene.draw();
  target.resolve();
  gl.disable(gl.BLEND);gl.depthMask(true);
  gl.useProgram(prog);gl.uniform1i(pass,0);
  return true;
 }
 return {
  smooth(on){smooth=!demo&&on},
  venue(radius){
   cutoff=radius;
   if(radius&&!venue){venue=layer(false);venue.upload(arena())}
  },
  update(data){
   if(demo){
    gl.uniform1f(pulse,.24*Math.exp(-8*(data%.5)));
    actors.upload(performers(data));
   }else scene.upload(data);
  },
  draw(pose,width,h){
   const aspect=width/h;
   const fovy=2*Math.atan(.39*Math.max(1,1.35/aspect));
   const view=viewFromPose(orbitPose(pose.target,pose.r,pose.a,pose.e));
   gl.uniformMatrix4fv(vp,false,toGL(mat4Mul(perspective(fovy,aspect),view)));
   gl.uniform1f(height,h/(2*Math.tan(fovy/2)));
   gl.uniform1f(crop,0);
   gl.uniform1f(unit,1);
   gl.uniform1i(wall,Math.cos(pose.a*Math.PI/180)<0?1:0);
   gl.viewport(0,0,width,h);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
   if(!demo){
    if(cutoff)venue.draw();
    gl.uniform1i(wall,0);
    gl.uniform1f(unit,.001);
    gl.uniform1f(crop,cutoff);
   }
   if(smooth&&!gaussian(width,h)){
    smooth=false;
    canvas.dispatchEvent(new Event("splatfallback"));
   }
   if(!smooth)scene.draw();
   if(demo)actors.draw();
  }
 };
}

const {sin,cos,PI}=Math;
function arena(){
 const dots=[];
 let seed=123;
 function rand(){seed=(seed*16807)%2147483647;return seed/2147483647}
 for(let i=-100;i<=100;i++)for(let j=-55;j<=55;j++){
  const x=i*.05,z=j*.05,line=Math.abs(i)%100===0||Math.abs(j)===55;
  const s=.15+.1*sin(2*x+z);
  dots.push(x,-1,z,line?1:s,line?.45:.06,line?.74:s+.08,.084);
 }
 for(let i=0;i<16000;i++){
  const a=rand()*PI*2,r=6+rand()*13;
  dots.push(r*sin(a),-.8+(r-6)*.23+rand()*.5,r*cos(a),...(
   rand()>.5?[1,.19+rand()*.35,.54]:[.24,.56,1]),.025+rand()*.05);
 }
 for(let i=-104;i<=104;i++)for(let j=0;j<80;j++){
  const x=i*.052,y=j*.052-1;
  const s=.5+.5*sin(1.8*x+2*y+cos(x));
  dots.push(x,y,-2.8,.19+.58*s,.07+.13*s,.34+.26*s,.079);
 }
 for(let k=0;k<9;k++){
  const x=(k-4)*1.15;
  for(let j=0;j<2000;j++){
   const a=rand(), b=rand()*6.28,r=a*rand()*.42;
   dots.push(x+a*x*.33+r*cos(b),-.92+a*5,-2+a*2+r*sin(b),...(
    k%2?[.34,.75,1]:[1,.38,.66]),.013);
  }
 }
 return new Float32Array(dots);
}

export function member(t,i){
 return [(i-1)*1.65+.18*sin(t*PI/2+i),.12+.06*cos(4*PI*t+i*.4),i===1?.65:0];
}

function performers(t){
 const dots=[];
 for(let i=0;i<3;i++){
  const [x,y,z]=member(t,i),beat=sin(t*PI+i),sway=sin(t*2*PI+i);
  const suit=[[.33,.61,1],[1,.68,.83],[.8,.44,1]][i];
  function tube(a,b,r1,r2,c){
   const delta=b.map((v,k)=>v-a[k]);
   const length=Math.hypot(...delta),[dx,dy,dz]=delta.map(v=>v/length);
   const l=Math.hypot(dx,dy)||1,u=dy/l,v=-dx/l;
   const n=Math.ceil(length/.021),m=Math.max(12,Math.ceil(Math.max(r1,r2)*2*PI/.021));
   for(let j=0;j<=n;j++){
    const f=j/n,r=r1+(r2-r1)*f;
    for(let k=0;k<m;k++){
     const h=k*2*PI/m, nx=u*cos(h)-dz*v*sin(h),ny=v*cos(h)+dz*u*sin(h),nz=-l*sin(h);
     const light=.5+.36*nx+.22*ny+.1*nz+.5*Math.pow(Math.max(0,nx*.7+nz*.714),12);
     dots.push(x+a[0]+delta[0]*f+r*nx,y+a[1]+delta[1]*f+r*ny,z+a[2]+delta[2]*f+r*nz,
      c[0]*light+.13,c[1]*light+.095,c[2]*light+.16,.036);
    }
   }
  }
  const white=[1,1,1],dark=[.12,.1,.25];
  tube([0,-.32,0],[0,.27,0],.15,.22,suit);
  tube([0,.27,0],[0,.36,0],.22,.075,white);
  for(let j=0;j<16;j++){
   const a=PI*j/16,b=PI*(j+1)/16;
   tube([0,.54-.213*cos(a),0],[0,.54-.213*cos(b),0],.19*sin(a),.19*sin(b),
        j>=7&&j<10?dark:white);
  }
  for(const s of [-1,1]){
   const hip=[s*.1,-.28,0],foot=[s*.28,-.93-y,.03],knee=[s*(.2+beat*.07),-.67,.1+.09*s*sway];
   tube(hip,knee,.106,.085,suit);tube(knee,foot,.08,.059,dark);
   tube(foot,[foot[0],foot[1],.24],.07,.055,white);
   const raise=s===(i===0?-1:1),h=raise?.55+beat*.35:-.4;
   const elbow=[s*(.42+.1*cos(h)),.19+h*.34,.1];
   const hand=[elbow[0]+s*.3*cos(h*2),elbow[1]+.34*sin(h*2),.18+.06*sway];
   tube([s*.17,.25,0],elbow,.088,.066,suit);
   tube(elbow,hand,.068,.048,white);
   tube(hand,[hand[0],hand[1]+(raise?.13:-.13),hand[2]],.06,.045,suit);
  }
 }
 return new Float32Array(dots);
}
