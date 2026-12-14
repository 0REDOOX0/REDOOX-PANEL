#!/usr/bin/env python3
import base64
import hashlib
import socket
import struct
import sys
import threading

SSH_HOST = "127.0.0.1"
SSH_PORT = 22
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
PROXY_SIG = b"\r\n\r\n\x00\r\nQUIT\n"

def recv_exact(sock, n):
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("closed")
        data += chunk
    return data

def read_headers(sock):
    data = b""
    while b"\r\n\r\n" not in data and len(data) < 65536:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("closed")
        data += chunk
    head, _, rest = data.partition(b"\r\n\r\n")
    return head.decode("iso-8859-1", "ignore"), rest

def ws_frame(payload, opcode=2):
    ln = len(payload)
    if ln < 126:
        header = struct.pack("!BB", 0x80 | opcode, ln)
    elif ln < 65536:
        header = struct.pack("!BBH", 0x80 | opcode, 126, ln)
    else:
        header = struct.pack("!BBQ", 0x80 | opcode, 127, ln)
    return header + payload

def read_ws_frame(sock, buf):
    while len(buf) < 2:
        chunk = sock.recv(65536)
        if not chunk:
            raise ConnectionError("closed")
        buf += chunk
    b1, b2 = buf[0], buf[1]
    buf = buf[2:]
    opcode = b1 & 0x0F
    masked = b2 & 0x80
    ln = b2 & 0x7F
    if ln == 126:
        while len(buf) < 2:
            buf += sock.recv(65536)
        ln = struct.unpack("!H", buf[:2])[0]
        buf = buf[2:]
    elif ln == 127:
        while len(buf) < 8:
            buf += sock.recv(65536)
        ln = struct.unpack("!Q", buf[:8])[0]
        buf = buf[8:]
    mask = b""
    if masked:
        while len(buf) < 4:
            buf += sock.recv(65536)
        mask = buf[:4]
        buf = buf[4:]
    while len(buf) < ln:
        chunk = sock.recv(65536)
        if not chunk:
            raise ConnectionError("closed")
        buf += chunk
    payload = buf[:ln]
    buf = buf[ln:]
    if masked:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return opcode, payload, buf

def pump_ws_to_ssh(client, ssh, rest):
    buf = rest
    try:
        while True:
            opcode, payload, buf = read_ws_frame(client, buf)
            if opcode == 8:
                break
            if opcode == 9:
                client.sendall(ws_frame(payload, 10))
                continue
            if opcode in (1, 2, 0) and payload:
                ssh.sendall(payload)
    except Exception:
        pass
    try:
        ssh.shutdown(socket.SHUT_WR)
    except Exception:
        pass

def pump_ssh_to_ws(ssh, client):
    try:
        while True:
            data = ssh.recv(65536)
            if not data:
                break
            client.sendall(ws_frame(data))
    except Exception:
        pass
    try:
        client.shutdown(socket.SHUT_WR)
    except Exception:
        pass

def pump_raw(src, dst, first=b""):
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

def handle(client, proxy_v2):
    ssh = None
    try:
        if proxy_v2:
            sig = recv_exact(client, 12)
            if sig != PROXY_SIG:
                return
            hdr = recv_exact(client, 4)
            ln = struct.unpack("!H", hdr[2:4])[0]
            if ln:
                recv_exact(client, ln)
        head, rest = read_headers(client)
        ssh = socket.create_connection((SSH_HOST, SSH_PORT), timeout=10)
        key = ""
        for line in head.split("\r\n"):
            if line.lower().startswith("sec-websocket-key:"):
                key = line.split(":", 1)[1].strip()
        if key:
            accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
            client.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + accept + "\r\n\r\n").encode())
            t = threading.Thread(target=pump_ssh_to_ws, args=(ssh, client), daemon=True)
            t.start()
            pump_ws_to_ssh(client, ssh, rest)
        else:
            client.sendall(b"HTTP/1.1 101 Switching Protocols\r\n\r\n")
            t = threading.Thread(target=pump_raw, args=(ssh, client), daemon=True)
            t.start()
            pump_raw(client, ssh, rest)
    except Exception:
        pass
    finally:
        for s in (client, ssh):
            try:
                s.close()
            except Exception:
                pass

def serve(port, proxy_v2):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", port))
    srv.listen(256)
    while True:
        client, _ = srv.accept()
        threading.Thread(target=handle, args=(client, proxy_v2), daemon=True).start()

def main():
    plain_port = int(sys.argv[1]) if len(sys.argv) > 1 else 10015
    proxy_port = int(sys.argv[2]) if len(sys.argv) > 2 else 18083
    threading.Thread(target=serve, args=(proxy_port, True), daemon=True).start()
    serve(plain_port, False)

if __name__ == "__main__":
    main()
