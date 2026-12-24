import {chromium,expect} from "@playwright/test"
import assert from "node:assert/strict"
import fs from "node:fs"
const owner="http://127.0.0.1:8185/api/v1/", portal="http://127.0.0.1:8186"
const b=await chromium.launch()
const phone=await b.newContext({viewport:{width:360,height:800},isMobile:true,hasTouch:true})
const p=await phone.newPage()
const api=portal+"/api/v1/"
let device,item
try{
 assert.equal((await (await fetch(owner+"health")).json()).profile,"manual")
 const res=await fetch(owner+"invites",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name:"Телефон QA",role:"phone"})})
 const {code}=await res.json()
 device=(await(await fetch(owner+"invites")).json()).find(x=>x.name==="Телефон QA").id
 await p.goto(portal+"/#join="+code)
 await expect(p.getByLabel("Поиск")).toBeVisible()
 assert.equal((await phone.request.get(api+"spaces/shared/items")).status(),403)
 assert.equal((await phone.request.get(api+"invites")).status(),403)
 assert.equal((await phone.request.get(api+"spaces/personal/items")).status(),200)
 assert(!p.url().includes(code))
 const data=await phone.request.post(api+"spaces/personal/items",{headers:{"Idempotency-Key":crypto.randomUUID()},multipart:{file:{name:"Салат.mp4",mimeType:"video/mp4",buffer:fs.readFileSync(".runtime/spoken.mp4")}}})
 assert.equal(data.status(),201)
 item=(await data.json()).id
 await p.reload()
 await p.locator('.grid [data-card="'+item+'"]').click()
 await p.getByText("Добавить описание или субтитры").click()
 const start=Date.now()
 await p.getByRole("button",{name:"Распознать речь"}).click()
 await expect(p.getByLabel("Описание",{exact:true})).toHaveValue(/кукурузу.*огурцы.*зелень/i,{timeout:160000})
 console.log("speech ms",Date.now()-start)
 assert(!(await(await fetch(owner+"items/"+item)).json()).raw_text)
 await p.getByLabel("Описание",{exact:true}).scrollIntoViewIfNeeded()
 await p.screenshot({path:"docs/full/speech.png"})
 const post=p.waitForResponse(r=>r.url().endsWith("/source")&&r.ok())
 await p.getByRole("button",{name:"Добавить текст",exact:true}).click()
 await post
 assert.match((await(await fetch(owner+"items/"+item)).json()).raw_text,/салат/i)
 await fetch(owner+"invites/"+device,{method:"DELETE"})
 assert.equal((await phone.request.get(api+"items/"+item)).status(),403)
 await p.reload()
 await expect(p.getByText("Подключить устройство")).toBeVisible()
 console.log("PASS mobile pairing, limits, MP4, speech preview, confirmation, revocation")
}finally{
 if(device)await fetch(owner+"invites/"+device,{method:"DELETE"})
 if(item)await fetch(owner+"items/"+item,{method:"DELETE"})
 await b.close()
}