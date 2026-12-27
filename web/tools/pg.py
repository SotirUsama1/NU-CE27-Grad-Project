"""Just enough of a Postgres client to read one value: protocol 3, password / MD5 / SCRAM-SHA-256 login, read-only."""

import base64
import hashlib
import hmac
import os
import re
import socket
import struct
from urllib.parse import unquote, urlsplit


class PostgresError(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


class Postgres:
    def __init__(self, url, timeout=4):
        parts = urlsplit(re.sub(r"^postgres(ql)?(\+\w+)?://", "postgresql://", url))
        self.user, self.password = unquote(parts.username or "postgres"), unquote(parts.password or "")
        self.socket = socket.create_connection((parts.hostname or "127.0.0.1", parts.port or 5432), timeout)
        self.file = self.socket.makefile("rb")
        name = unquote(parts.path.lstrip("/")) or self.user
        fields = ["user", self.user, "database", name, "options", "-c default_transaction_read_only=on -c statement_timeout=3000", "client_encoding", "UTF8", ""]
        start = struct.pack("!i", 196608) + "\0".join(fields).encode() + b"\0"
        self.socket.sendall(struct.pack("!i", len(start) + 4) + start)
        try:
            self.login()
        except BaseException:
            self.close()
            raise

    def close(self):
        self.file.close()
        self.socket.close()

    def send(self, kind, data):
        self.socket.sendall(kind + struct.pack("!i", len(data) + 4) + data)

    def read(self):
        head = self.file.read(5)
        if len(head) < 5:
            raise EOFError("the database closed the connection")
        kind, size = head[:1], struct.unpack("!i", head[1:])[0] - 4
        data = self.file.read(size)
        if kind == b"E":
            told = {f[:1]: f[1:].decode("utf-8", "replace") for f in data.split(b"\0") if f}
            raise PostgresError(told.get(b"C", ""), told.get(b"M", "database error"))
        return kind, data

    def login(self):
        while True:
            kind, data = self.read()
            if kind == b"Z":
                return
            if kind != b"R":
                continue
            how = struct.unpack("!i", data[:4])[0]
            if how == 3:
                self.send(b"p", self.password.encode() + b"\0")
            elif how == 5:
                inner = hashlib.md5((self.password + self.user).encode()).hexdigest()
                self.send(b"p", b"md5" + hashlib.md5(inner.encode() + data[4:8]).hexdigest().encode() + b"\0")
            elif how == 10:
                self.scram()
            elif how != 0:
                raise PostgresError("28000", "this login method is not supported")

    def scram(self):
        nonce = base64.b64encode(os.urandom(18)).decode()
        bare = f"n=,r={nonce}"
        first = ("n,," + bare).encode()
        self.send(b"p", b"SCRAM-SHA-256\0" + struct.pack("!i", len(first)) + first)
        server = self.read()[1][4:].decode()
        told = dict(p.split("=", 1) for p in server.split(","))
        if not told["r"].startswith(nonce):
            raise PostgresError("28000", "wrong answer from the database")
        salted = hashlib.pbkdf2_hmac("sha256", self.password.encode(), base64.b64decode(told["s"]), int(told["i"]))

        def sign(key, text):
            return hmac.new(key, text, hashlib.sha256).digest()

        client = sign(salted, b"Client Key")
        last = f"c=biws,r={told['r']}"
        signed = f"{bare},{server},{last}".encode()
        proof = bytes(a ^ b for a, b in zip(client, sign(hashlib.sha256(client).digest(), signed), strict=True))
        self.send(b"p", f"{last},p={base64.b64encode(proof).decode()}".encode())
        final = self.read()[1][4:].decode()
        if final != "v=" + base64.b64encode(sign(sign(salted, b"Server Key"), signed)).decode():
            raise PostgresError("28000", "the database could not prove who it is")

    def value(self, sql):
        """The first column of the first row, as text."""
        self.send(b"Q", sql.encode() + b"\0")
        found = trouble = None
        while True:
            try:
                kind, data = self.read()
            except PostgresError as error:
                trouble = error
                continue
            if kind == b"D" and found is None:
                size = struct.unpack("!i", data[2:6])[0]
                found = data[6:6 + size].decode() if size >= 0 else None
            if kind == b"Z":
                if trouble:
                    raise trouble
                return found
