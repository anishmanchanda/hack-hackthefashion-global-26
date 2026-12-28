"""Local servers share the allotted range but use distinct starting points."""
import socket


def ports(start):
    for i in range(10):
        yield 13320 + (start + i) % 10


def free_port(start=0):
    for port in ports(start):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No available local demo port")
