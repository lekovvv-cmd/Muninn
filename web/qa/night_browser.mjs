import {chromium,expect} from "@playwright/test"
import assert from "node:assert/strict"
import fs from "node:fs"
const n=Number(process.argv[2]),mode=process.argv[3]
const prefix='docs/night/'+mode+'-'+n
const report={n,mode,query:[],mapRequests:[],errors:[]}
const b=await chromium.launch({args:["--enable-unsafe-swiftshader"]})
const p=await b.newPage({viewport:{width:1280,height:800},reducedMotion:"reduce"})
p.setDefaultTimeout(12000)
const time=()=>performance.now()
const wait=()=>p.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(true)))))
const root='http://127.0.0.1:8185'
try{
 const tiles=p.locator('.grid .tile')
 const start=time()
 await p.goto(root)
 await expect(tiles).toHaveCount(Math.min(100,n),{timeout:10000})
 await wait()
 report.gallery=time()-start
 if(n>=200){
  await p.getByText('Показать ещё',{exact:false}).click()
  await expect(tiles).toHaveCount(200)
  assert.equal(new Set(await tiles.evaluateAll(nodes=>nodes.map(el=>el.dataset.card))).size,200)
 }
 const search=p.getByLabel("Поиск",{exact:true})
 for(let i=0;i<31;i++){
   const k="маркер"+((i*7)%n+1)+"х"
   const t=time()
   await search.fill(k)
   await tiles.filter({hasText:k}).first().waitFor()
   await wait()
   report.query.push(time()-t)
 }
 await search.fill("")
 await tiles.first().click()
 await p.locator("aside h2").first().waitFor()
 await p.keyboard.press("Escape")
 await p.locator("aside").waitFor({state:"detached"})
 const t=time()
 await tiles.first().evaluate(el=>el.click())
 await p.locator("aside h2").first().waitFor()
 await wait()
 report.cached=time()-t
 await p.keyboard.press("Escape")
 if(n<1000||mode!=="before"){
 p.on("response",async r=>{if(/\/(map|items)\?/.test(r.url())&&r.ok())try{const d=await r.json();report.mapRequests.push({path:new URL(r.url()).pathname.split("/").pop(),count:d.items.length})}catch{}})
 await p.getByRole("button",{name:"Карта",exact:true}).click()
 const world=p.locator("[data-camera]")
 await world.waitFor()
 await p.waitForTimeout(600)
 if(mode!=="before"&&await p.locator(".overview").count()){
   await p.locator(".overview").first().click()
   await p.locator(".node").first().waitFor()
 }
 report.frames=await world.evaluate(el=>new Promise(resolve=>{
   let last=0;const frames=[]
   function step(t){
     if(last)frames.push(t-last);last=t
     el.dispatchEvent(new WheelEvent("wheel",{bubbles:true,deltaY:-5,clientX:560,clientY:368}))
     if(frames.length===60)resolve(frames);else requestAnimationFrame(step)
   }requestAnimationFrame(step)
 }))
 await p.waitForTimeout(700)
 report.nodes=await p.locator('.node').count()
 }
} catch(e){report.errors.push(e.message.slice(0,200));process.exitCode=1}
finally{
 const vals=report.query.slice(1).sort((a,b)=>a-b)
 report.p50=vals[14];report.p95=vals[28]
 fs.writeFileSync(prefix+'-ui.json',JSON.stringify(report))
 console.log(n,report.gallery,report.p95,report.cached,report.errors)
 await b.close()
}