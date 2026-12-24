"""Два loopback-порта в одном процессе. Граница доступа определяется сокетом."""

import socket

import uvicorn

if __name__ == "__main__":
    sockets = [socket.create_server(("0.0.0.0", port)) for port in (8080, 8081)]
    config = uvicorn.Config(
        "main:app",
        access_log=False,
        proxy_headers=False,
        ws_max_size=4096,
        log_level="warning",
    )
    uvicorn.Server(config).run(sockets=sockets)
