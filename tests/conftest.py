"""Keep tests offline, allowing explicitly marked local socket integration only."""

import ipaddress
import socket

import pytest


@pytest.fixture(autouse=True)
def prohibit_external_network(monkeypatch, request):
    allow_loopback = request.node.get_closest_marker("loopback") is not None
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_bind = socket.socket.bind
    real_sendto = socket.socket.sendto
    real_sendmsg = getattr(socket.socket, "sendmsg", None)
    real_getaddrinfo = socket.getaddrinfo

    def permitted(address):
        if not allow_loopback or not isinstance(address, tuple) or not address:
            return False
        try:
            return ipaddress.ip_address(address[0]).is_loopback
        except ValueError:
            return False

    def connect(sock, address):
        if not permitted(address):
            raise RuntimeError("Network access prohibited in tests")
        return real_connect(sock, address)

    def connect_ex(sock, address):
        if not permitted(address):
            raise RuntimeError("Network access prohibited in tests")
        return real_connect_ex(sock, address)

    def bind(sock, address):
        if not permitted(address):
            raise RuntimeError("Network access prohibited in tests")
        return real_bind(sock, address)

    def getaddrinfo(host, *args, **kwargs):
        if not permitted((host, 0)):
            raise RuntimeError("Network access prohibited in tests")
        return real_getaddrinfo(host, *args, **kwargs)

    def sendto(sock, data, *args):
        if not args or not permitted(args[-1]):
            raise RuntimeError("Network access prohibited in tests")
        return real_sendto(sock, data, *args)

    def sendmsg(sock, buffers, ancdata=(), flags=0, address=None):
        if not permitted(address):
            raise RuntimeError("Network access prohibited in tests")
        assert real_sendmsg is not None
        return real_sendmsg(sock, buffers, ancdata, flags, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket.socket, "bind", bind)
    monkeypatch.setattr(socket.socket, "sendto", sendto)
    if real_sendmsg is not None:
        monkeypatch.setattr(socket.socket, "sendmsg", sendmsg)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
