import {chromium,expect} from "@playwright/test"
import assert from "node:assert/strict"
import https from "node:https"
import {X509Certificate, createHash} from "node:crypto"
import fs from "node:fs"
const host="http://127.0.0.1:8185/api/v1/",portal="https://127.0.0.1:8443",api=portal+"/api/v1/"
const ca=fs.readFileSync(".smoke/night.crt")
const checkReq=(size=0)=>new Promise((resolve,reject)=>{
 const r=https.request(api+"session",{ca,method:size?"POST":"GET",headers:{"Content-Length":size}},res=>{res.resume();resolve(res.statusCode)})
 r.on("error",reject);r.end()
})
assert.equal(await checkReq(),200)
assert.equal(await checkReq(67*1024*1024),413)
const spki=createHash("sha256").update(new X509Certificate(ca).publicKey.export({type:"spki",format:"der"})).digest("base64")
const b=await chromium.launch({args:["--ignore-certificate-errors-spki-list="+spki]})
const deadline=setTimeout(()=>{console.error("QA deadline");b.close();process.exitCode=1},130000)
const c=await b.newContext({ignoreHTTPSErrors:true,viewport:{width:360,height:800},hasTouch:true,isMobile:true})
const p=await c.newPage()
const created=[],devices=[]
const json=async(s,options)=>{const r=await fetch(host+s,options);assert(r.ok,s);return await r.json()}
async function pair(role){
 const name="Night"+crypto.randomUUID().slice(-8)
 const {code}=await json("invites",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name,role})})
 const device=(await json("invites")).find(d=>d.name===name)
 devices.push(device.id)
 await p.goto("about:blank");await p.goto(portal+"/#join="+code)
 await expect(p.getByLabel("Поиск",{exact:true})).toBeVisible()
 assert(!p.url().includes(code))
 console.log("paired",role)
 await p.evaluate(()=>Promise.race([navigator.serviceWorker.register("/sw.js").then(()=>navigator.serviceWorker.ready).then(()=>true),new Promise((_,reject)=>setTimeout(()=>reject(new Error("Service worker not ready")),12000))]))
 await p.waitForFunction(()=>!!navigator.serviceWorker.controller)
 return device.id
}
async function share(text,file){
 const data=file?fs.readFileSync(file).toString('base64'):""
 await p.evaluate(({text,data,file})=>{
  const f=document.createElement("form")
  f.method="POST";f.action="/share";f.enctype="multipart/form-data"
  const field=document.createElement("input")
  if(file){
   field.name="files";field.type="file"
   const dt=new DataTransfer()
   dt.items.add(new File([Uint8Array.from(atob(data),c=>c.charCodeAt(0))],file,{type:file.endsWith("png")?"image/png":"video/mp4"}))
   field.files=dt.files
  }else{field.name=text.startsWith("http")?"url":"text";field.value=text}
  f.appendChild(field);document.body.appendChild(f);f.submit()
 },{text,data,file})
}
try{
 assert.equal((await c.request.get(api+"spaces/personal/items")).status(),403)
 await pair("viewer")
 assert.equal((await c.request.post(api+"spaces/shared/items",{data:{text:"test"}})).status(),403)
 assert.equal((await c.request.get(api+"spaces/personal/items")).status(),403)
 await json("invites/"+devices[0],{method:"DELETE"})
 console.log("viewer checked");const id=await pair("phone")
 const s=await(await c.request.get(api+"session")).json()
 assert.equal(s.automatic,true)
 assert.equal((await c.request.get(api+"spaces/shared/items")).status(),403)
 const testWs=()=>p.evaluate(()=>new Promise(resolve=>{const ws=new WebSocket("wss://"+location.host+"/api/v1/live");ws.onopen=()=>{resolve(false);ws.close()};ws.onclose=()=>resolve(true)}))
 assert(await testWs())
 const initial=(await json("spaces/personal/items")).total
 const text="Черновик без интернета "+crypto.randomUUID().slice(-6)
 console.log("phone checked");await c.setOffline(true)
 await share(text)
 await expect(p.getByText(/Черновик сохранён на устройстве/)).toBeVisible({timeout:15000})
 console.log("offline");await p.screenshot({path:"docs/night/offline.png"})
 assert.equal((await json("spaces/personal/items")).total,initial)
 const saved=p.waitForResponse(r=>r.request().method()==="POST"&&r.url().includes("spaces/personal/items"))
 await c.setOffline(false)
 await p.reload().catch(()=>{})
 const record=await(await saved).json()
 assert(record.id)
 created.push(record.id)
 await p.waitForTimeout(1000)
 await p.reload()
 await expect(p.getByText(text).first()).toBeVisible()
 assert.equal((await json("spaces/personal/items")).total,initial+1)
 await p.screenshot({path:"docs/night/mobile.png"})
 for(const [text,file] of [["https://127.0.0.1/closed",null],["",".runtime/20.png"],["",".runtime/test.mp4"]]){
   const res=p.waitForResponse(r=>r.request().method()==="POST"&&r.url().includes("spaces/personal/items"))
   await share(text,file)
   const result=await res
   assert.equal(result.status(),201)
   const row=await result.json()
   created.push(row.id)
   await p.waitForURL(portal+"/")
   await p.waitForFunction(()=>!!navigator.serviceWorker.controller)
   const item=await json("items/"+row.id)
   assert.equal(item.space_id,"personal")
   if(file)assert(item.assets.length)
   else assert.equal(item.source_url,text)
   await json("items/"+row.id,{method:"DELETE"})
 }
 // Chromium quota emulation on this disposable browser profile only.
 const debug=await c.newCDPSession(p)
 await debug.send("Storage.overrideQuotaForOrigin",{origin:portal,quotaSize:1})
 await share("",".runtime/test.mp4")
 await expect(p.getByText(/Не удалось записать черновик/)).toBeVisible({timeout:15000})
 await debug.send("Storage.overrideQuotaForOrigin",{origin:portal})
 await debug.detach()
 assert.equal((await json("spaces/personal/items")).total,initial+1)
 console.log("PASS storage full, no false confirmation")
 const wrong=await c.request.post(api+"spaces/personal/items",{headers:{"Idempotency-Key":crypto.randomUUID(),"X-Muninn-Device":"other"},data:{text:"wrong"}})
 assert.equal(wrong.status(),403)
 await json("invites/"+id,{method:"DELETE"})
 assert.equal((await c.request.get(api+"items/"+record.id)).status(),403)
 console.log("PASS temporary TLS trust, limit, viewer, phone WS denied, offline + single replay, URL, text, PNG, MP4, wrong account, revoked")
}finally{
 for(const id of created)await fetch(host+"items/"+id,{method:"DELETE"})
 for(const id of devices)await fetch(host+"invites/"+id,{method:"DELETE"})
 clearTimeout(deadline);await b.close()
}