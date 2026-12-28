'use strict';
// Data and code use different channels: only the three fixed, local library files become modules.
const el = id => document.getElementById(id);
const bytes = text => Uint8Array.from(atob(text), c => c.charCodeAt(0));
async function unpack(text) {
  const stream = new Blob([bytes(text)]).stream().pipeThrough(new DecompressionStream('gzip'));
  return new Response(stream).text();
}
function moduleURL(code) {
  return URL.createObjectURL(new Blob([code], {type:'text/javascript'}));
}
function failed() {
  document.body.dataset.status = 'failed';
  el('notice').textContent = '无法建立三维视图，请使用支持 WebGL 2 和 gzip 解压的新版浏览器。';
}
async function main() {
  const {stats, draws, options:o, capture} = JSON.parse(await unpack(bundle.data));
  const core = moduleURL(await unpack(bundle.core));
  const three = moduleURL((await unpack(bundle.three)).replaceAll('./three.core.js',core));
  const tween = capture ? null : moduleURL(await unpack(bundle.tween));
  const T = await import(three);
  const TW = capture ? null : await import(tween);
  for (const u of [core,three,tween]) if (u) URL.revokeObjectURL(u);

  const canvas = el('model'), scene = new T.Scene();
  const dark = o.theme === 'ink';
  const renderer = new T.WebGLRenderer({canvas, antialias:true, alpha:true});
  renderer.setClearColor(0,0);
  renderer.toneMapping = T.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = !capture;
  renderer.shadowMap.type = T.PCFShadowMap;
  renderer.shadowMap.autoUpdate = false;
  renderer.shadowMap.needsUpdate = true;
  canvas.addEventListener('webglcontextlost', failed);

  // A small procedural studio map supplies softbox reflections even for fully metallic objects.
  const studio = document.createElement('canvas');
  studio.width = 512;
  studio.height = 256;
  const paint = studio.getContext('2d');
  const grad = paint.createLinearGradient(0,0,0,256);
  for (const [stop,color] of [[0,'#d4e6ff'],[.34,'#818fa7'],[.52,'#263141'],[.62,'#a8a39d'],[1,'#393c42']]) {
    grad.addColorStop(stop,color);
  }
  paint.fillStyle = grad;
  paint.fillRect(0,0,512,256);
  for (const [x,y,w,h,color] of [[15,24,70,112,'#ffead3'],[166,56,29,118,'#fff8ed'],
      [255,10,126,80,'white'],[408,45,13,115,'#d8eeff']]) {
    paint.fillStyle=color;
    paint.fillRect(x,y,w,h);
  }
  const map = new T.CanvasTexture(studio);
  map.colorSpace = T.SRGBColorSpace;
  map.mapping = T.EquirectangularReflectionMapping;
  scene.environment = map;
  scene.environmentIntensity = 1.25;
  scene.add(new T.HemisphereLight(0xf4f8ff,0xffd5bc,.9));
  const key = new T.DirectionalLight(0xfff3dd,2.4);
  key.position.set(-3,5,3.5);
  key.castShadow = !capture;
  key.shadow.mapSize.set(1024,1024);
  Object.assign(key.shadow.camera,{left:-2.3,right:2.3,top:2.3,bottom:-2.3,near:1,far:15});
  key.shadow.camera.updateProjectionMatrix();
  key.shadow.normalBias = .005;
  key.shadow.bias = -.0002;
  key.shadow.radius = 3;
  scene.add(key);
  const edge = new T.DirectionalLight(0xb5dbff,2.8);
  edge.position.set(3,2,-4);
  scene.add(edge);
  const fill = new T.DirectionalLight(0xffe3c2,.75);
  fill.position.set(2,-1,3);
  scene.add(fill);

  const group = new T.Group();
  const lo = new T.Vector3().fromArray(stats.bounds.min), hi = new T.Vector3().fromArray(stats.bounds.max);
  const center = new T.Vector3().addVectors(lo,hi).multiplyScalar(.5);
  const sample = new T.Vector3();
  let radius = 0;
  for (const d of draws) {
    const g = new T.BufferGeometry(), m = d.material;
    const position = new T.BufferAttribute(new Float32Array(bytes(d.p).buffer),3);
    g.setAttribute('position', position);
    if (d.i) {
      const Index = {1:Uint8Array,2:Uint16Array,4:Uint32Array}[d.bytes];
      g.setIndex(new T.BufferAttribute(new Index(bytes(d.i).buffer),1));
    }
    if (d.n) g.setAttribute('normal', new T.BufferAttribute(new Float32Array(bytes(d.n).buffer),3));
    else g.computeVertexNormals();
    const mat = new T.MeshStandardMaterial({
      color:new T.Color(...m.color), emissive:new T.Color(...m.emissive),
      metalness:m.mr[0], roughness:m.mr[1], side:m.both ? T.DoubleSide : T.FrontSide, flatShading:!d.n
    });
    const mesh = new T.Mesh(g,mat);
    mesh.matrixAutoUpdate = false;
    mesh.matrix.fromArray(d.matrix);
    mesh.castShadow = mesh.receiveShadow = !capture;
    for (let j=0; j<position.count; j++) {
      radius = Math.max(radius, sample.fromBufferAttribute(position,j).applyMatrix4(mesh.matrix).distanceTo(center));
    }
    group.add(mesh);
  }
  group.scale.setScalar(1/radius);
  group.position.copy(center).multiplyScalar(-1/radius);
  scene.add(group);
  let floor;
  if (!capture) {
    floor = new T.Mesh(new T.PlaneGeometry(12,12),
      new T.ShadowMaterial({color:dark?0x000609:0x142c38,opacity:dark?.48:.23}));
    floor.rotation.x=-Math.PI/2;
    floor.position.y=(lo.y-center.y)/radius-.004;
    floor.receiveShadow=true;
    scene.add(floor);
  }
  const camera = capture ? new T.OrthographicCamera(-1.08,1.08,1.08,-1.08,.01,40)
                         : new T.PerspectiveCamera(32,1,.01,40);
  const state = {az:o.azimuth, el:o.elevation, zoom:1};
  const radians = Math.PI/180;
  function render() {
    const az = state.az*radians, y = state.el*radians;
    const half = Math.atan(Math.tan(16*radians)*Math.min(1,camera.aspect || 1));
    const distance = capture ? 5 : 1.08/(Math.sin(half)*state.zoom);
    camera.position.set(Math.sin(az)*Math.cos(y), Math.sin(y), Math.cos(az)*Math.cos(y)).multiplyScalar(distance);
    camera.lookAt(0,0,0);
    if (floor) floor.visible = y > 0;
    renderer.render(scene,camera);
  }
  if (capture) {
    renderer.setSize(o.size,o.size,false);
    window.assetFrame = index => {
      state.az = o.azimuth + index*360/o.frames;
      render();
      return canvas.toDataURL('image/png').split(',')[1];
    };
    document.body.dataset.status='ready';
    return;
  }

  document.body.dataset.theme = o.theme;
  document.title = o.title;
  el('count').textContent=stats.meshes+' 个网格  /  '+stats.triangles.toLocaleString('zh-CN')+' 个三角面';
  el('dims').textContent=hi.clone().sub(lo).toArray().map(v=>String(+v.toPrecision(4))).join(' × ')+' m';
  document.querySelector('h1').textContent=o.title;
  function resize() {
    const w=Math.max(1,canvas.clientWidth), h=Math.max(1,canvas.clientHeight);
    camera.aspect=w/h;
    camera.far=Math.max(40,16/camera.aspect);
    camera.updateProjectionMatrix();
    renderer.setPixelRatio(Math.min(devicePixelRatio,2,Math.sqrt(6000000/(w*h))));
    renderer.setSize(w,h,false);
    render();
  }
  new ResizeObserver(resize).observe(el('stage'));
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  const preset = {home:[o.azimuth,o.elevation], front:[0,0], side:[90,0], top:[0,89.99]};
  let motion, playing=false, previous=0, scheduled=false;
  function mark(name) {
    document.body.dataset.pose=name;
    for (const id of Object.keys(preset)) el(id).setAttribute('aria-pressed',String(id===name));
  }
  function animate(now) {
    scheduled=false;
    if (motion) motion.update(now);
    if (playing && previous) state.az += Math.min(80,now-previous)*.006*o.rpm;
    previous=now;
    render();
    if (playing || motion) queue();
  }
  function queue() {
    if (!scheduled) {scheduled=true; requestAnimationFrame(animate)}
  }
  function play(enable) {
    playing=enable;
    previous=0;
    if (motion) {motion.stop(); motion=null}
    if (playing) {mark('orbit'); queue()}
    el('play').setAttribute('aria-pressed',String(playing));
  }
  function pose(name) {
    play(false);
    mark('moving');
    const [az,y] = preset[name];
    const delta=((az-state.az)%360+540)%360-180;
    const target={az:state.az+delta,el:y,zoom:1};
    motion = new TW.Tween(state).to(target,reduce.matches?0:580)
      .easing(TW.Easing.Cubic.InOut).onComplete(()=>{motion=null; mark(name)}).start();
    queue();
  }
  const clamp=(v,lo,hi)=>Math.min(hi,Math.max(lo,v));
  function adjust(dx,dy,scale=1) {
    play(false);
    mark('manual');
    state.az-=dx;
    state.el=clamp(state.el+dy,-89.99,89.99);
    state.zoom=clamp(state.zoom*scale,.5,2.8);
    queue();
  }
  for (const id of Object.keys(preset)) el(id).onclick=()=>pose(id);
  el('play').onclick=()=>play(!playing);
  el('wire').onclick=()=>{
    const enabled=el('wire').getAttribute('aria-pressed')!=='true';
    for (const mesh of group.children) mesh.material.wireframe=enabled;
    renderer.shadowMap.needsUpdate=true;
    el('wire').setAttribute('aria-pressed',String(enabled));
    queue();
  };
  el('save').onclick=()=>{
    render();
    const shot=document.createElement('canvas');
    shot.width=canvas.width; shot.height=canvas.height;
    const ctx=shot.getContext('2d'), styles=getComputedStyle(document.body);
    const gradient=ctx.createRadialGradient(shot.width*.48,shot.height*.34,0,
      shot.width*.48,shot.height*.34,Math.max(shot.width,shot.height)*.78);
    gradient.addColorStop(.2,styles.getPropertyValue('--paper'));
    gradient.addColorStop(1,styles.getPropertyValue('--edge'));
    ctx.fillStyle=gradient;
    ctx.fillRect(0,0,shot.width,shot.height);
    ctx.drawImage(canvas,0,0);
    shot.toBlob(blob=>{
      if (!blob) return;
      const a=document.createElement('a');
      a.download='studio.png'; a.href=URL.createObjectURL(blob);
      a.click();
      setTimeout(()=>URL.revokeObjectURL(a.href),3000);
    },'image/png');
  };
  const pointers=new Map();
  const gap=()=>Math.hypot(...[...pointers.values()].reduce((a,b)=>[a[0]-b[0],a[1]-b[1]]));
  canvas.onpointerdown=e=>{
    if (e.button!==0 || pointers.size>1) return;
    play(false);
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId,[e.clientX,e.clientY]);
  };
  canvas.onpointermove=e=>{
    const prev=pointers.get(e.pointerId);
    if (!prev) return;
    const pinch=pointers.size===2, before=pinch?gap():0;
    pointers.set(e.pointerId,[e.clientX,e.clientY]);
    if (pinch) adjust(0,0,before>1?gap()/before:1);
    else adjust((e.clientX-prev[0])*.38,(e.clientY-prev[1])*.35);
  };
  canvas.onpointercancel=canvas.onlostpointercapture=canvas.onpointerup=e=>pointers.delete(e.pointerId);
  canvas.ondblclick=()=>pose('home');
  canvas.addEventListener('wheel',e=>{
    e.preventDefault();
    adjust(0,0,Math.exp(-clamp(e.deltaY,-500,500)*.0013));
  },{passive:false});
  window.addEventListener('keydown',e=>{
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    const keys={ArrowUp:[0,6],ArrowDown:[0,-6],ArrowRight:[-10,0],ArrowLeft:[10,0],
                '+':[0,0,1.12],'=':[0,0,1.12],'-':[0,0,1/1.12]};
    if (Object.hasOwn(keys,e.key)) adjust(...keys[e.key]);
    else if (/^[1-4]$/.test(e.key)) pose(Object.keys(preset)[Number(e.key)-1]);
    else if (e.key===' ' && e.target.tagName!=='BUTTON') play(!playing);
    else if (e.key.toLowerCase()==='w') el('wire').click();
    else return;
    e.preventDefault();
  });
  reduce.addEventListener('change',()=>{if(reduce.matches) play(false)});
  resize(); mark('home'); play(o.autoplay && !reduce.matches);
  document.body.dataset.status='ready';
}
main().catch(error=>{failed(); console.error(error)});
