from __future__ import annotations

import logging
import socket
import struct
import threading

logger = logging.getLogger("audiobeam.mdns")

MDNS_ADDR = "224.0.0.251"
MDNS_PORT = 5353

TYPE_A = 1
TYPE_PTR = 12
TYPE_TXT = 16
TYPE_SRV = 33
CLASS_IN = 1
CLASS_FLUSH = 0x8000  # cache-flush bit, set on our (non-shared) records

DECK_NAME = socket.gethostname().split(".")[0]


def encode_name(name: str) -> bytes:
    """Encode a dotted DNS name into wire format labels (no compression)."""
    out = bytearray()
    for label in name.strip(".").split("."):
        encoded = label.encode("utf-8")
        if len(encoded) > 63:
            raise ValueError(f"DNS label too long: {label!r}")
        out.append(len(encoded))
        out.extend(encoded)
    out.append(0)
    return bytes(out)


def decode_name(data: bytes, offset: int) -> tuple[str, int]:
    """Decode a (possibly pointer-compressed) DNS name starting at offset.

    Returns (name, offset_after_name) where offset_after_name does not
    follow any pointer jumps (per RFC 1035 message compression rules).
    """
    labels: list[str] = []
    pos = offset
    end_offset: int | None = None
    seen_pointers = 0

    while True:
        if pos >= len(data):
            raise ValueError("truncated DNS name")
        length = data[pos]
        if length == 0:
            pos += 1
            if end_offset is None:
                end_offset = pos
            break
        if length & 0xC0 == 0xC0:
            if pos + 1 >= len(data):
                raise ValueError("truncated DNS name pointer")
            if end_offset is None:
                end_offset = pos + 2
            pointer = ((length & 0x3F) << 8) | data[pos + 1]
            seen_pointers += 1
            if seen_pointers > 32:
                raise ValueError("DNS name pointer loop")
            pos = pointer
            continue
        pos += 1
        labels.append(data[pos : pos + length].decode("utf-8", errors="replace"))
        pos += length

    return ".".join(labels) + ".", end_offset if end_offset is not None else pos


def parse_questions(data: bytes) -> list[tuple[str, int, int]]:
    """Parse the question section of a DNS/mDNS message. Returns [(name, qtype, qclass)]."""
    if len(data) < 12:
        return []
    qdcount = struct.unpack("!H", data[4:6])[0]
    offset = 12
    questions = []
    for _ in range(qdcount):
        try:
            name, offset = decode_name(data, offset)
            qtype, qclass = struct.unpack("!HH", data[offset : offset + 4])
            offset += 4
        except (struct.error, ValueError, IndexError):
            break
        questions.append((name.lower(), qtype, qclass & 0x7FFF))
    return questions


def _build_record(name: str, rtype: int, rdata: bytes, ttl: int, flush: bool = True) -> bytes:
    rclass = CLASS_IN | (CLASS_FLUSH if flush else 0)
    return (
        encode_name(name)
        + struct.pack("!HHI", rtype, rclass, ttl)
        + struct.pack("!H", len(rdata))
        + rdata
    )


def build_txt_rdata(entries: dict[str, str]) -> bytes:
    out = bytearray()
    if not entries:
        out.append(0)
        return bytes(out)
    for key, value in entries.items():
        chunk = f"{key}={value}".encode("utf-8")
        if len(chunk) > 255:
            raise ValueError(f"TXT entry too long: {key}")
        out.append(len(chunk))
        out.extend(chunk)
    return bytes(out)


def build_response(
    *,
    query_id: int,
    service_type: str,
    instance_name: str,
    host_name: str,
    ip_address: str,
    port: int,
    txt: dict[str, str],
    ttl: int = 120,
) -> bytes:
    """Build an mDNS response advertising PTR/SRV/TXT/A records for one instance."""
    ptr_rdata = encode_name(instance_name)
    srv_rdata = struct.pack("!HHH", 0, 0, port) + encode_name(host_name)
    txt_rdata = build_txt_rdata(txt)
    a_rdata = socket.inet_aton(ip_address)

    answers = [
        _build_record(service_type, TYPE_PTR, ptr_rdata, ttl, flush=False),
        _build_record(instance_name, TYPE_SRV, srv_rdata, ttl),
        _build_record(instance_name, TYPE_TXT, txt_rdata, ttl),
        _build_record(host_name, TYPE_A, a_rdata, ttl),
    ]

    header = struct.pack("!HHHHHH", query_id, 0x8400, 0, len(answers), 0, 0)
    return header + b"".join(answers)


def build_goodbye(service_type: str, instance_name: str) -> bytes:
    """A TTL=0 PTR record telling listeners the service is going away."""
    ptr_rdata = encode_name(instance_name)
    answer = _build_record(service_type, TYPE_PTR, ptr_rdata, ttl=0, flush=False)
    header = struct.pack("!HHHHHH", 0, 0x8400, 0, 1, 0, 0)
    return header + answer


def local_lan_ip() -> str:
    """Best-effort local LAN IP without sending any real traffic."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 80))  # TEST-NET-1, RFC 5737 - never actually sent
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


class MDNSResponder:
    """Minimal stdlib-only mDNS responder for one service instance.

    Answers PTR/SRV/TXT/A queries for a single `_service._tcp.local.` instance.
    Intentionally does not implement probing/conflict-detection or name
    compression on outgoing records - scoped to "just enough to be discovered
    by Bonjour/NWBrowser on a LAN", not a general-purpose mDNS stack.
    """

    def __init__(self, service_type: str, instance_label: str, port: int, txt: dict[str, str]):
        self.service_type = service_type if service_type.endswith(".") else service_type + "."
        self.instance_name = f"{instance_label}.{self.service_type}"
        self.host_name = f"{socket.gethostname().split('.')[0]}.local."
        self.port = port
        self.txt = txt

        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._running = False

    def start(self) -> None:
        if self._running:
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        sock.bind(("", MDNS_PORT))
        mreq = struct.pack("4sl", socket.inet_aton(MDNS_ADDR), socket.INADDR_ANY)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        sock.settimeout(1.0)

        self._sock = sock
        self._running = True
        self._thread = threading.Thread(target=self._serve_forever, daemon=True)
        self._thread.start()
        logger.info("mDNS responder advertising %s on port %s", self.instance_name, self.port)

    def stop(self) -> None:
        if not self._running or self._sock is None:
            return
        self._running = False
        try:
            self._sock.sendto(
                build_goodbye(self.service_type, self.instance_name), (MDNS_ADDR, MDNS_PORT)
            )
        except OSError:
            pass
        if self._thread:
            self._thread.join(timeout=2.0)
        self._sock.close()
        self._sock = None
        self._thread = None

    def _serve_forever(self) -> None:
        assert self._sock is not None
        while self._running:
            try:
                data, _addr = self._sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            self._handle_packet(data)

    def _handle_packet(self, data: bytes) -> None:
        try:
            questions = parse_questions(data)
            query_id = struct.unpack("!H", data[0:2])[0]
        except (struct.error, IndexError, ValueError):
            return

        wants_ptr = any(name == self.service_type for name, _t, _c in questions)
        wants_instance = any(name == self.instance_name for name, _t, _c in questions)
        if not (wants_ptr or wants_instance):
            return

        try:
            response = build_response(
                query_id=query_id,
                service_type=self.service_type,
                instance_name=self.instance_name,
                host_name=self.host_name,
                ip_address=local_lan_ip(),
                port=self.port,
                txt=self.txt,
            )
            assert self._sock is not None
            self._sock.sendto(response, (MDNS_ADDR, MDNS_PORT))
        except OSError as exc:
            logger.warning("failed to send mDNS response: %s", exc)
