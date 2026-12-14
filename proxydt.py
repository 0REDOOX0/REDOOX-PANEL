#!/usr/bin/env python3
import socket
import sys
import threading

def pump(src, dst, first=b""):
    try:
        if first:
            dst.sendall(first)
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except Exception:
        pass
    try:
        dst.shutdown(socket.SHUT_WR)
    except Exception:
        pass

def read_headers(sock):
    data = b""
    while b"\r\n\r\n" not in data and len(data) < 65536:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("closed")
        data += chunk
    head, _, rest = data.partition(b"\r\n\r\n")
    return head.decode("iso-8859-1", "ignore"), rest

def handle(client):
    remote = None
    try:
        head, rest = read_headers(client)
        first = head.split("\r\n")[0]
        parts = first.split(" ")
        if len(parts) < 2:
            return
        method = parts[0].upper()
        target = parts[1]
        if method == "CONNECT":
            host, _, port = target.rpartition(":")
            remote = socket.create_connection((host, int(port or 443)), timeout=15)
            client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            threading.Thread(target=pump, args=(remote, client), daemon=True).start()
            pump(client, remote, rest)
        elif target.startswith("http://"):
            rest_url = target[7:]
            hostport, _, path = rest_url.partition("/")
            host, _, port = hostport.rpartition(":")
            if not host:
                host = hostport
                port = "80"
            remote = socket.create_connection((host, int(port or 80)), timeout=15)
            lines = head.split("\r\n")
            lines[0] = method + " /" + path + " HTTP/1.1"
            remote.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("iso-8859-1") + rest)
            pump(remote, client)
        else:
            client.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
    except Exception:
        pass
    finally:
        for s in (client, remote):
            try:
                s.close()
            except Exception:
                pass

def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8081
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", port))
    srv.listen(256)
    while True:
        client, _ = srv.accept()
        threading.Thread(target=handle, args=(client,), daemon=True).start()

if __name__ == "__main__":
    main()
