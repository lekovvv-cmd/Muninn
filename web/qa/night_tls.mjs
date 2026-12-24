import { once } from "node:events"
import fs from "node:fs"
import { spawn } from "node:child_process"
if(!process.argv.includes("--test") || process.env.GUEST_ORIGIN!=="https://127.0.0.1:8443") throw Error("QA only")
const {server}=await import("../guest-proxy.mjs")
try{
 if(!server.listening)await once(server,"listening")
 for(const name of (process.argv.includes("--secure-only")?["secure"]:["board","secure"])){
   const log=fs.openSync(".smoke/"+name+"3.log","w")
   const proc=spawn(process.execPath,["web/qa/"+name+".mjs"],{stdio:["ignore",log,log],windowsHide:true})
   const [status]=await once(proc,"exit")
   fs.closeSync(log)
   if(status!==0)throw Error(name+" failed")
   console.log(name,"OK")
 }
}finally{server.close();server.closeAllConnections()}