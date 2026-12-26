import {chromium,expect} from "@playwright/test"
import assert from "node:assert/strict"
import fs from "node:fs"
fs.mkdirSync("docs/full",{recursive:true})
const host="http://127.0.0.1:8185", portal=process.env.MUNINN_TEST_TLS?"https://127.0.0.1:8443":"http://127.0.0.1:8186"
const b=await chromium.launch({args:["--enable-unsafe-swiftshader"]})
const owner=await b.newContext({viewport:{width:1440,height:900}})
const visitor=await b.newContext({ignoreHTTPSErrors:!!process.env.MUNINN_TEST_TLS,viewport:{width:1280,height:780}})
const a=await owner.newPage(),v=await visitor.newPage()
const btn=(p,name)=>p.getByRole("button",{name,exact:true})
const root=host+"/api/v1/",g=portal+"/api/v1/"
const created=[]
let device
for(const p of [a,v]){
 p.setDefaultTimeout(22000)
 p.on("pageerror",e=>console.error(e.message.slice(0,100)))
}
try{
 await a.goto(host)
 await a.getByLabel("Пространство").selectOption("shared")
 await expect(a.getByText("В сети")).toBeVisible({timeout:20000})
 console.log("owner websocket")
 const personal=await(await owner.request.post(root+"spaces/personal/items?provider=manual&duplicate=true",{headers:{"Idempotency-Key":crypto.randomUUID()},multipart:{file:{name:"private.png",mimeType:"image/png",buffer:fs.readFileSync(".runtime/20.png")}}})).json()
 created.push(personal.id)
 const file=(await(await owner.request.get(root+"items/"+personal.id)).json()).assets[0].id
 assert.equal((await visitor.request.get(g+"spaces/shared/items")).status(),403)
 await a.getByLabel("Устройства и доступ").click()
 await a.getByPlaceholder("Например, планшет").fill("Лена")
 await a.locator(".overlay select").selectOption("editor")
 await btn(a,"Создать приглашение").click()
 const invitation=await a.getByLabel("Одноразовая ссылка").inputValue()
 device=(await(await owner.request.get(root+"invites")).json()).find(x=>x.name==="Лена").id
 await btn(a,"Закрыть").click()
 assert.equal(new URL(invitation).origin,portal)
 await v.goto(invitation)
 await expect(v.getByText("В сети")).toBeVisible({timeout:20000})
 console.log("editor websocket")
 for(const path of ["items/"+personal.id,"assets/"+file,"assets/"+file+"?size=160","spaces/personal/items?q=Сатурн","spaces/personal/map","invites"]){
 assert.equal((await visitor.request.get(g+path)).status(),403,path)}
 assert.equal((await visitor.request.post(g+"join",{data:{code:invitation.split("=")[1]}})).status(),403)
 const save=v.waitForResponse(r=>r.request().method()==="POST"&&r.url().includes("spaces/shared/items"))
 await v.getByPlaceholder("Вставь ссылку или текст").fill("Маршрут на выходные\nМаяк и тропа над берегом")
 await btn(v,"Сохранить на общей доске").click()
 const item=await(await save).json()
 assert(item.id);created.push(item.id);assert.equal(item.provider,"manual")
 assert.equal((await visitor.request.post(g+"items/"+item.id+"/retry?provider=local_codex")).status(),422)
 await expect(a.locator(".grid .tile")).toHaveCount(1,{timeout:15000})
 await btn(a,"Карта").click()
 await btn(v,"Карта").click()
 await a.locator(".node").first().waitFor()
 await v.locator(".node").first().waitFor()
 const cam=await a.locator("[data-camera]").getAttribute("data-camera")
 await v.mouse.move(710,396,{steps:10})
 await v.mouse.wheel(0,-95)
 assert.equal(await a.locator("[data-camera]").getAttribute("data-camera"),cam)
 await expect(a.locator(".peer")).toContainText("Лена",{timeout:12000})
 await a.screenshot({path:"docs/m4/presence.png"})
 const i="items/"+item.id
 const pos=(await(await owner.request.get(root+i)).json()).placements[0]
 const placed=await Promise.all([owner.request.patch(root+i+"/placement",{data:{version:pos.version,x:210,y:18}}),visitor.request.patch(g+i+"/placement",{data:{version:pos.version,x:-110,y:6}})])
 assert.deepEqual(placed.map(r=>r.status()).sort(),[200,409])
 await expect(v.locator(".node svg.lucide-pin")).toHaveCount(1,{timeout:12000})
 await visitor.setOffline(true)
 await a.locator(".node").first().click()
 await btn(a,"Открыть").click()
 await a.getByText("Исправить").click()
 await a.getByLabel("Название").fill("Тропа к маяку")
 await btn(a,"Сохранить").click()
 await expect(a.locator("aside h2")).toHaveText("Тропа к маяку")
 await visitor.setOffline(false)
 await v.reload()
 await expect(v.locator(".node")).toContainText("Тропа к маяку",{timeout:20000})
 await owner.request.delete(root+"invites/"+device)
 await expect(v.getByText("Подключить устройство")).toBeVisible({timeout:20000})
 assert.equal((await visitor.request.get(g+i)).status(),403)
 console.log("PASS roles, isolation, live updates, cursor, conflict, reconnect and revocation")
}finally{
 if(device)await owner.request.delete(root+"invites/"+device)
 for(const id of created)if(id)await owner.request.delete(root+"items/"+id)
 await b.close()
}