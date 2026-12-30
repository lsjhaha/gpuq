// Orthographic camera. World x,z span the floor, y is height above it.
export type Point = [number,number]
export type Rack = {
  name:string; offline?:boolean; colors:string[]; guards:boolean[]; marked:boolean[]; candidate:boolean; active:boolean
}
export type Camera = {yaw:number; pitch:number; zoom:number; x:number; y:number}
export type Label = {offline?:boolean;x:number;y:number;name:string;active:boolean;candidate:boolean;width:number}
export type Hit = {x:number;y:number;rx:number;ry:number;name:string}
export const initial=():Camera=>({yaw:.55,pitch:.59,zoom:1,x:0,y:0})
const PI=Math.PI
function layout(n:number):Point[]{
  if(n===1)return [[1,0]]
  if(n===2)return [[-1,0],[1,0]]
  if(n===3)return [[-.89,-.55],[1,-.65],[.05,1.03]]
  // Add complete shells from the centre out, with a dedicated space for the planner.
  const sites:Point[]=[]
  for(let k=1;sites.length<n;k++){
    for(let i=-k;i<k;i++)sites.push([i,-k],[-i,k],[k,i],[-k,-i])
  }
  // Keep hosts near the planner as the fleet grows. Fill each ring
  // symmetrically, preferring side centres over isolated far corners.
  return sites.sort(([x,z],[a,b])=>x*x+z*z-a*a-b*b).slice(0,n)
}
export function projectFleet(canvas:HTMLCanvasElement,w:number,h:number,cam:Camera,racks:Rack[],dark:boolean,accent:string){
  const ctx=canvas.getContext('2d')!
  const dpr=Math.min(window.devicePixelRatio||1,2)
  if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){
    canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr)
  }
  ctx.setTransform(dpr,0,0,dpr,0,0)
  ctx.clearRect(0,0,w,h)
  const sites=layout(racks.length), dense=racks.length>18
  const {yaw,pitch}=cam
  const c=Math.cos(yaw),s=Math.sin(yaw),u=Math.sin(pitch),v=Math.cos(pitch)
  const depth=(x:number,z:number)=>x*s+z*c
  const spanX=Math.max(1,...sites.map(([x,z])=>Math.abs(x*c-z*s)))
  const spanZ=Math.max(.8,...sites.map(([x,z])=>Math.abs(depth(x,z))))
  const scale=Math.min((w-26)/(2*spanX+.9),Math.max(60,h-(dense?110:128))/(2*spanZ*u+.82),230)*cam.zoom
  const ox=w/2+cam.x,oy=h/2-9+cam.y+scale*.2*v
  const pt=(x:number,z:number,y=0):Point=>[ox+scale*(x*c-z*s),oy+scale*(u*depth(x,z)-y*v)]
  const path=(pts:Point[],fill:string,stroke='',line=1)=>{
    ctx.beginPath()
    pts.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y))
    if(fill){ctx.closePath();ctx.fillStyle=fill;ctx.fill()}
    if(stroke){ctx.strokeStyle=stroke;ctx.lineWidth=line;ctx.stroke()}
  }
  const ring=(p:Point,r:number,col:string,line:number,fill='')=>{
    ctx.beginPath();ctx.ellipse(...p,r,r*u,0,0,2*PI)
    if(fill){ctx.fillStyle=fill;ctx.fill()}
    if(col){ctx.lineWidth=line;ctx.strokeStyle=col;ctx.stroke()}
  }
  // A projected floor with fixed world spacing, including during camera motion.
  const limit=Math.ceil(Math.hypot(w+Math.abs(cam.x),h+Math.abs(cam.y))/(scale*u))
  const step=scale>80?.25:scale>38?.5:1
  ctx.beginPath()
  for(let i=-limit;i<=limit;i+=step){
    ctx.moveTo(...pt(i,-limit));ctx.lineTo(...pt(i,limit))
    ctx.moveTo(...pt(-limit,i));ctx.lineTo(...pt(limit,i))
  }
  ctx.lineWidth=.75;ctx.strokeStyle=dark?'#4395c328':'#347eca29';ctx.stroke()
  const nodes=sites.map(([x,z],i)=>({x,z,r:racks[i],d:depth(x,z)})).sort((a,b)=>a.d-b.d)
  const labels:Label[]=[],hits:Hit[]=[],centres=new Map<string,Point>()
  let link='',from=pt(0,0,.37),to:Point|undefined
  const wire=dark?'#50d9fe':'#1284d9'
  for(const {x,z,r} of nodes){
    const tip=pt(x,z)
    if(!dense||r.active||r.candidate){
      const end=pt(x,z*.55),start=pt(x*.45,0)
      const track=[pt(0,0),start,end,tip]
      ctx.globalAlpha=r.active?.96:r.candidate?.64:dense?.13:.44
      if(r.candidate)ctx.setLineDash([4,5])
      path(track,'',r.active?accent:wire,r.active?2.8:1.4)
      ctx.setLineDash([]);ctx.globalAlpha=1
    }
    if(r.active){
      to=pt(x,z,.48)
      const arch=Math.min(1.8,Math.hypot(x,z)*.32)
      const apex=pt(x*.54,z*.54,.54+arch)
      apex[1]=Math.max(8,apex[1])
      const length=Math.hypot(apex[0]-from[0],apex[1]-from[1])||1
      const shift=Math.min(.68,Math.max(9,scale*.17)/length)
      from=[from[0]+(apex[0]-from[0])*shift,from[1]+(apex[1]-from[1])*shift]
      link='M '+from.join(' ')+' Q '+apex.join(' ')+' '+to.join(' ')
    }
  }
  // Render back to front. Draw only the two camera-facing sides and lid.
  function box(x:number,z:number,b:number,t:number,r:number,top:string,left:string,right:string,edge=''){
    const X=Math.sign(s)||1,Z=Math.sign(c)||1
    const face=(a:number,k:number,d:number,f:number,fill:string)=>{
      path([pt(a,k,b),pt(d,f,b),pt(d,f,t),pt(a,k,t)],fill,edge,.65)
    }
    face(x-X*r,z+Z*r,x+X*r,z+Z*r,left)
    face(x+X*r,z-Z*r,x+X*r,z+Z*r,right)
    path([pt(x-r,z-r,t),pt(x+r,z-r,t),pt(x+r,z+r,t),pt(x-r,z+r,t)],top,edge,.65)
  }
  function core(){
    const glow=ctx.createRadialGradient(ox,oy,0,ox,oy,scale*.65)
    glow.addColorStop(0,dark?'#0cf7d94d':'#327cff59');glow.addColorStop(1,'#02c7fa00')
    ctx.fillStyle=glow;ctx.fillRect(ox-scale,oy-scale,2*scale,2*scale)
    ctx.setLineDash([3,5]);ring([ox,oy],scale*.46,wire,1.4);ctx.setLineDash([])
    ring([ox,oy],scale*.39,wire,1.5,dark?'#0b3049':'#c6e7ff')
    const blue=dark?'#0eead4':'#156fff'
    for(let i=0;i<3;i++){
      const y=.03+i*.115
      box(0,0,y,y+.08,.242-i*.021,i===2?'#153679':blue,'#1345b2','#082965','#a3faff')
    }
    const p=pt(0,0,.37)
    ctx.beginPath();ctx.arc(...p,Math.max(9,scale*.17),0,PI*2);ctx.fillStyle='#0b2258';ctx.fill()
    ctx.strokeStyle='#56fbec';ctx.lineWidth=1.6;ctx.stroke()
    const a=Math.max(8,scale*.14)
    ctx.lineCap='round'
    for(const i of [-1,0,1]){
      const x=p[0]+i*a*.42,l=a*(i?.31:.54)
      path([[x,p[1]-l],[x,p[1]+l]],'','#63ffdf',a*.22)
    }
    ctx.lineCap='butt'
  }
  let drawn=false
  for(const {x,z,r,d} of nodes){
    if(!drawn&&d>=0){core();drawn=true}
    const [tx,ty]=pt(x,z,.19)
    centres.set(r.name,[tx,ty])
    if(tx< -scale||tx>w+scale||ty< -scale||ty>h+scale)continue
    const selected=r.active,base=pt(x,z)
    const big=scale>=72
    const rad=dense?.222:.197
    const color=r.offline?'#74869b':selected?accent:r.candidate?wire:dark?'#487b98':'#6397d5'
    hits.push({name:r.name,x:tx,y:ty,rx:Math.max(10,scale*.295),ry:Math.max(10,scale*(.24*v+.25*u))})
    const label=pt(x,z,-.01)
    labels.push({offline:r.offline,x:tx,y:label[1]+scale*.28*u+3,name:r.name,active:selected,candidate:r.candidate,width:scale})
    if(big){
      const [sx,sy]=pt(x+.07,z+.04)
      const shade=ctx.createRadialGradient(sx,sy,0,sx,sy,scale*.44)
      shade.addColorStop(0,dark?'#001026dd':'#0649846e');shade.addColorStop(1,'#03418500')
      ctx.fillStyle=shade;ctx.fillRect(sx-scale*.44,sy-scale*.44,scale*.88,scale*.88)
    }
    if(big||selected||r.candidate){
      ring(base,scale*.355,color,selected?2:1,dark?'#04172680':'#4589cc26')
      if(selected||r.candidate){
        ctx.setLineDash([5,4]);ring(base,scale*.42,selected?accent:wire,1.6);ctx.setLineDash([])
      }
    }
    if(r.offline)ctx.globalAlpha=.66
    box(x,z,0,.038,rad+.053,dark?'#244361':'#c2dcfa',color,dark?'#0e2846':'#4874b3',selected?accent:'#8abcf580')
    box(x,z,.038,.394,rad,'#90c9ff','#183b65','#10284d')
    const count=Math.max(1,r.colors.length),dy=.31/count
    const X=Math.sign(s)||1,Z=Math.sign(c)||1
    for(let i=0;i<count;i++){
      const t=.06+dy*(count-i-.5)
      const col=r.offline?'#9facc2':r.colors[i]||'#8397b4'
      const line=Math.max(.8,dy*v*scale*.62)
      // Each light strip corresponds to one physical card, ordered top to bottom.
      path([pt(x-.82*rad,z+Z*rad,t),pt(x+rad*.82,z+Z*rad,t)],'',col,line)
      path([pt(x+X*rad,z-.82*rad,t),pt(x+X*rad,z+rad*.82,t)],'',col,line)
      if(big){
        path([pt(x-.53*rad,z+Z*rad,t),pt(x+.48*rad,z+Z*rad,t)],'','#0c204b99',line*.76)
        path([pt(x+X*rad,z-.6*rad,t),pt(x+X*rad,z+.48*rad,t)],'','#0c204b99',line*.76)
      }
      if(r.marked[i]||r.guards[i]){
        const glow=r.guards[i]?'#ffb738':'#fff'
        path([pt(x-.38*rad,z+Z*rad,t),pt(x+.38*rad,z+Z*rad,t)],'',glow,line*.78)
        path([pt(x+X*rad,z-.38*rad,t),pt(x+X*rad,z+.38*rad,t)],'',glow,line*.78)
      }
    }
    box(x,z,.394,.43,rad+.008,r.offline?'#95a6b7':selected?accent:dark?'#376892':'#f2faff',dark?'#709cd3':'#aac2e4','#6997ce','#b9eaff')
    if(big){
      for(let i=-2;i<=2;i++)path([pt(x-.079,z+i*.033,.432),pt(x+.079,z+i*.033,.432)],'',selected?'#ffffffa0':'#649ed4',1.2)
    }
    ctx.globalAlpha=1
  }
  if(!drawn)core()
  return {labels,hits,link,from,to,scale,centres}
}
