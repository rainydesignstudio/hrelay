"""Per-call identity from a trusted host over a separate, inherited socket pair."""
import hashlib
import json
import os
import re
import secrets
import socket
import threading
import time
from dataclasses import dataclass
from relay_core import require, valid_for, receive, wire

LABEL = re.compile(r'[a-zA-Z0-9_.-]{1,96}')


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                     allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def label(value):
    require(isinstance(value, str) and LABEL.fullmatch(value), 'invalid scope label')
    return value


def address(value):
    require(isinstance(value, str), 'invalid address')
    host, _, uid = value.partition(':')
    require(valid_for(host, uid), 'invalid address')
    return host, uid


@dataclass(frozen=True)
class Context:
    workspace: str
    sender: str
    instance: str
    peers: dict

    def scope(self, peer):
        require(peer in self.peers, 'peer unavailable')
        # Same for both directions. No instance name or workspace stored in the DB.
        return digest([self.workspace, sorted([[self.sender, self.instance],
                                               [peer, self.peers[peer]]])])


class HostCall:
    """Trusted launcher side. Create before forwarding a call, never from a challenge."""
    def __init__(self, rid, name, args, context, expires, *, create_grant=None):
        self.expected = dict(id=rid, name=name, digest=digest([rid, name, args]),
                             workspace=context.workspace)
        self.ctx = Context(context.workspace, context.sender, context.instance, dict(context.peers))
        self.expires = int(expires)
        self.writes = name in ('send', 'reply') and not args.get('dry_run')
        self.message_id = args.get('id') if self.writes else None
        self.create = name == 'create_session'
        if self.create:
            require(create_grant == digest(args), 'separate creation grant required')
            self.writes = args.get('dry_run', True) is False
        self.phase = 'bind'

    def answer(self, request, current):
        """Serialize on the host channel. Supply None when authorization was revoked."""
        phase, self.phase = self.phase, None
        if (not phase or current != self.ctx or time.time() >= self.expires
                or request.get('phase') != phase
                or any(request.get(k) != v for k, v in self.expected.items())):
            return {}
        if phase == 'bind':
            self.phase = ('create' if self.create else 'deliver') if self.writes else 'return'
        if phase == 'deliver' and request.get('target') not in self.ctx.peers:
            return {}
        return dict(request=request, sender=current.sender, instance=current.instance,
                    peers=current.peers, expires=self.expires)


class Authority:
    """One host-managed stream. MCP request fields never supply a sender."""
    def __init__(self, fd, workspace, action_fd=None):
        self.native = action_fd is not None
        if self.native:
            require(action_fd >= 3 and action_fd != fd,'separate action channel required')
            os.set_inheritable(action_fd,False)
            self.actions=socket.socket(fileno=action_fd)
            require(self.actions.family==socket.AF_UNIX and self.actions.type==socket.SOCK_STREAM,
                    'local action channel required')
            self.actions.getpeername()
            self.actions.settimeout(45)
            self.dispatch_lock=threading.Lock()
        self.workspace = label(workspace)
        require(fd >= 3, 'private host descriptor required')
        os.set_inheritable(fd, False)
        self.sock = socket.socket(fileno=fd)
        require(self.sock.family == socket.AF_UNIX and self.sock.type == socket.SOCK_STREAM,
                'local host channel required')
        self.sock.getpeername()
        self.sock.settimeout(3)
        self.lock = threading.Lock()

    def invoke(self, request, **fields):
        """Run only the already bound host operation. Never accept executable commands."""
        require(self.native, 'native adapter unavailable')
        rid, name, signature = request
        packet = dict(id=rid, name=name, digest=signature, phase='invoke',
                      workspace=self.workspace, nonce=secrets.token_hex(16), **fields)
        # A destination may need a fresh identity proof while handling a delivery.
        with self.dispatch_lock:
            try:
                self.actions.sendall(wire(packet))
                reply = receive(self.actions, 16384)
            except (OSError, ValueError, RelayError):
                self.actions.close()
                raise
        require(reply.get('nonce') == packet['nonce'] and isinstance(reply.get('result'),dict),
                'unconfirmed host action')
        return reply['result']

    def check(self, request, phase='bind', target=None):
        rid, name, signature = request
        challenge = dict(id=rid, name=name, digest=signature, phase=phase, nonce=secrets.token_hex(16),
                         workspace=self.workspace, target=target)
        # Serialize only the proof exchange. Delivery must not block other callers.
        with self.lock:
            try:
                self.sock.sendall(wire(challenge))
                proof = receive(self.sock, 32768)
            except (OSError, ValueError, RuntimeError):
                self.sock.close()
                raise
        require(proof.get('request') == challenge, 'unconfirmed context')
        if self.native and phase=='deliver':
            require(proof.get('link_protocol')==1,'incompatible Link adapter')
        expires = proof.get('expires')
        require(type(expires) is int and time.time() < expires, 'invalid validity period')
        sender = proof.get('sender')
        host, _ = address(sender)
        peers = proof.get('peers')
        require(isinstance(peers, dict), 'missing scope')
        for peer, instance in peers.items():
            require(address(peer)[0] != host, 'invalid peer')
            label(instance)
        return Context(self.workspace, sender, label(proof.get('instance')), peers)
