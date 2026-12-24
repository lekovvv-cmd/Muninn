import {chromium,expect} from "@playwright/test"
import assert from "node:assert/strict"
const root="http://127.0.0.1:8185"
const n=Number(process.argv[2])
const b=await chromium.launch()
const p=await b.newPage({viewport:{width:1280,height:800}})
p.setDefaultTimeout(45000)
const api=root+"/api/v1/spaces/personal/items"
const metrics=async(q)=>{
 const start=performance.now()
 const res=await fetch(api+"?q="+encodeURIComponent(q))
 const body=await res.text()
 assert.equal(res.status,200)
 const ms=performance.now()-start
 const result=JSON.parse(body)
 if(q)assert(result.items.some(x=>x.title.endsWith(q)))
 else assert.equal(result.total,n)
 return {ms:Math.round(ms),bytes:Buffer.byteLength(body)}
}
const p95=a=>a.sort((x,y)=>x-y)[Math.ceil(a.length*.95)-1]
try{
 const sample=i=>"маркер"+(i*17+2)+"х"
 const first=await metrics("")
 console.log("initial page",first,"cold query",await metrics(sample(0)))
 await p.goto(root)
 const tiles=p.locator(".grid [data-card]")
 await expect(tiles).toHaveCount(100,{timeout:45000})
 await p.getByText("Показать ещё",{exact:false}).click()
 await expect(tiles).toHaveCount(200,{timeout:45000})
 assert.equal(new Set(await tiles.evaluateAll(nodes=>nodes.map(el=>el.dataset.card))).size,200)
 const a=[],d=[],f=[],bytes=[]
 for(let i=1;i<=20;i++){
   const k=sample(i)
   const m=await metrics(k)
   a.push(m.ms)
   bytes.push(m.bytes)
   const start=performance.now()
   await p.getByLabel("Поиск",{exact:true}).fill(k)
   await p.locator(".tile").filter({hasText:k}).first().waitFor()
   d.push(Math.round(performance.now()-start))
 }
 await p.evaluate(()=>new Promise(done=>{let last=0;window.framesMs=[];function run(t){if(last)window.framesMs.push(t-last);last=t;if(window.framesMs.length<60)requestAnimationFrame(run);else done()}requestAnimationFrame(run)}))
 f.push(...await p.evaluate(()=>window.framesMs))
 console.log(JSON.stringify({n,api95:p95(a),ui95:p95(d),frame95:p95(f),bytes95:p95(bytes),heap:await p.evaluate(()=>performance.memory.usedJSHeapSize)}))
}finally{await b.close()}