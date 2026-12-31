"""A feeder that speaks protocol 3.3 on a local port."""

import binascii
import json
import socket
import struct
import threading

from tinytuya.core.crypto_helper import AESCipher

KEY = "0123456789abcdef"
DEVICE_ID = "test-device-0000000001"
CONTROL, STATUS, HEARTBEAT, QUERY, QUERY_NEW = 7, 8, 9, 10, 13


class FakeFeeder:
    def __init__(self, key=KEY, drop_on_control=False):
        self.cipher = AESCipher(key.encode())
        self.drop_on_control = drop_on_control
        self.writes = []
        self.asked = []
        self.connections = 0
        self.conn = None
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        self.threads = []
        self._thread(self._accept)

    def _thread(self, target, *args):
        thread = threading.Thread(target=target, args=args, daemon=True)
        self.threads.append(thread)
        thread.start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            self.connections += 1
            self.conn = conn
            self._thread(self._serve, conn)

    def _serve(self, conn):
        buffer = b""
        try:
            while data := conn.recv(4096):
                buffer += data
                while len(buffer) >= 16:
                    _, seq, cmd, length = struct.unpack(">4I", buffer[:16])
                    if len(buffer) < 16 + length:
                        break
                    payload, buffer = buffer[16 : 16 + length - 8], buffer[16 + length :]
                    self._handle(conn, seq, cmd, payload)
        except OSError:
            return

    def _handle(self, conn, seq, cmd, payload):
        if cmd == CONTROL:
            body = self.cipher.decrypt(payload[15:], use_base64=False)
            self.writes.append(json.loads(body)["dps"])
            if self.drop_on_control:
                conn.close()
                return
            self._send(conn, seq, CONTROL, b"")
        elif cmd == 18:
            self.asked.append(json.loads(self.cipher.decrypt(payload, use_base64=False))["dpId"])
        elif cmd == HEARTBEAT:
            self._send(conn, seq, HEARTBEAT, b"")
        elif cmd == QUERY:
            self._send(conn, seq, QUERY, self._encrypt(b"json obj data unvalid"))
        elif cmd == QUERY_NEW:
            self._send(conn, seq, QUERY_NEW, self._encrypt(b'{"dps":{}}'))

    def _encrypt(self, data):
        return self.cipher.encrypt(data, use_base64=False)

    def _send(self, conn, seq, cmd, payload):
        body = struct.pack(">5I", 0x55AA, seq, cmd, len(payload) + 12, 0) + payload
        conn.sendall(body + struct.pack(">2I", binascii.crc32(body), 0xAA55))

    def push(self, dps, **extra):
        data = json.dumps({"devId": DEVICE_ID, "dps": dps} | extra).encode()
        self._send(self.conn, 0, STATUS, b"3.3" + bytes(12) + self._encrypt(data))

    def close(self):
        for sock in (self.server, self.conn):
            if sock:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                sock.close()
        for thread in self.threads:
            thread.join(3)
