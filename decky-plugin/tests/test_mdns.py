import socket
import struct

from backend.mdns import (
    CLASS_IN,
    TYPE_A,
    TYPE_PTR,
    TYPE_SRV,
    TYPE_TXT,
    build_response,
    build_txt_rdata,
    decode_name,
    encode_name,
    parse_questions,
)


def test_encode_decode_name_round_trip():
    name = "_audiobeam._tcp.local."
    encoded = encode_name(name)
    decoded, offset = decode_name(encoded, 0)
    assert decoded == name
    assert offset == len(encoded)


def test_decode_name_follows_compression_pointer():
    # First name at offset 0, second name is just a pointer back to offset 0.
    first = encode_name("steamdeck.local.")
    pointer = struct.pack("!H", 0xC000 | 0)
    buf = first + pointer
    decoded, offset = decode_name(buf, len(first))
    assert decoded == "steamdeck.local."
    assert offset == len(first) + 2  # pointer itself is 2 bytes, doesn't follow the jump


def test_parse_questions_extracts_name_type_class():
    qname = encode_name("_audiobeam._tcp.local.")
    header = struct.pack("!HHHHHH", 0x1234, 0, 1, 0, 0, 0)
    question = qname + struct.pack("!HH", TYPE_PTR, CLASS_IN)
    packet = header + question

    questions = parse_questions(packet)

    assert questions == [("_audiobeam._tcp.local.", TYPE_PTR, CLASS_IN)]


def test_parse_questions_handles_truncated_packet_gracefully():
    assert parse_questions(b"\x00" * 4) == []  # shorter than a DNS header
    assert parse_questions(struct.pack("!HHHHHH", 0, 0, 1, 0, 0, 0)) == []  # no question body


def test_build_txt_rdata_empty_and_nonempty():
    assert build_txt_rdata({}) == b"\x00"
    rdata = build_txt_rdata({"v": "1"})
    assert rdata == bytes([len(b"v=1")]) + b"v=1"


def test_build_response_contains_four_answers_with_correct_ip_and_port():
    response = build_response(
        query_id=0xABCD,
        service_type="_audiobeam._tcp.local.",
        instance_name="AudioBeam-steamdeck._audiobeam._tcp.local.",
        host_name="steamdeck.local.",
        ip_address="192.168.1.42",
        port=5899,
        txt={"v": "1"},
    )

    query_id, flags, qdcount, ancount, nscount, arcount = struct.unpack("!HHHHHH", response[:12])
    assert query_id == 0xABCD
    assert flags == 0x8400  # response + authoritative
    assert ancount == 4

    offset = 12
    seen_types = []
    for _ in range(ancount):
        name, offset = decode_name(response, offset)
        rtype, rclass, ttl, rdlength = struct.unpack("!HHIH", response[offset : offset + 10])
        offset += 10
        rdata = response[offset : offset + rdlength]
        offset += rdlength
        seen_types.append(rtype)

        if rtype == TYPE_A:
            assert socket.inet_ntoa(rdata) == "192.168.1.42"
        if rtype == TYPE_SRV:
            _priority, _weight, srv_port = struct.unpack("!HHH", rdata[:6])
            assert srv_port == 5899

    assert seen_types == [TYPE_PTR, TYPE_SRV, TYPE_TXT, TYPE_A]
