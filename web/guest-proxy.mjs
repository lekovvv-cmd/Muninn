// Loopback-only bridge. The upstream is always the restricted guest socket.
import https from "node:https"
import http from "node:http"
import fs from "node:fs"
import net from "node:net"

const qa=process.argv.includes("--test")
const port=qa?8186:8081
const max=64*1024*1024+65536
const tls={
 cert:fs.readFileSync(process.env.MUNINN_TLS_CERT),
 key:fs.readFileSync(process.env.MUNINN_TLS_KEY),
 minVersion:"TLSv1.2",
}
const local="127.0.0.1"
const address=new URL(process.env.GUEST_ORIGIN||"https://localhost:8443")
if(address.protocol!=="https:"||!["localhost",local].includes(address.hostname)||Number(address.port)<1024)throw Error("Loopback HTTPS only")
const server=https.createServer(tls,(req,res)=>{
 if(req.headers.host!==address.host||!req.url.startsWith("/")||req.headers["transfer-encoding"]){res.writeHead(400).end();return}
 if(Number(req.headers["content-length"]||0)>max){res.writeHead(413).end();return}
 const upstream=http.request({hostname:local,port,path:req.url,method:req.method,headers:{...req.headers,host:address.host,connection:"close"},timeout:175000},r=>{
   res.writeHead(r.statusCode,r.headers)
   r.pipe(res)
 })
 upstream.on("timeout",()=>upstream.destroy())
 req.on("aborted",()=>upstream.destroy())
 upstream.on("error",()=>{if(!res.headersSent)res.writeHead(502);res.end()})
 req.pipe(upstream)
})
server.on("upgrade",(req,socket,head)=>{
 if(req.headers.host!==address.host||req.headers.origin!==address.origin||req.url!=="/api/v1/live"||req.headers.upgrade?.toLowerCase()!=="websocket"){socket.destroy();return}
 const to=net.createConnection(port,local,()=>{
   const headers=["host","origin","cookie","sec-websocket-key","sec-websocket-version","sec-websocket-protocol","sec-websocket-extensions"]
     .filter(k=>req.headers[k]).map(k=>k+": "+req.headers[k])
   to.write(["GET /api/v1/live HTTP/1.1","Connection: Upgrade","Upgrade: websocket",...headers,"",""].join("\r\n"))
   if(head.length)to.write(head)
   socket.pipe(to).pipe(socket)
 })
 for(const [a,b] of [[socket,to],[to,socket]]){
   a.on("error",()=>b.destroy())
   a.on("close",()=>b.destroy())
 }
})
server.listen(+address.port,local,()=>console.log("Guest HTTPS loopback ready"))

if(qa)setTimeout(()=>process.exit(0),450000).unref()
export {server}
