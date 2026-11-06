import struct

_ASSEMBLY_REF = 0x23

_HAS_CUSTOM_ATTRIBUTE = (6, 4, 1, 2, 8, 9, 0x0A, 0, 0x0E, 0x17, 0x14, 0x11, 0x1A, 0x1B, 0x20, 0x23,
                         0x26, 0x27, 0x28, 0x2A, 0x2C, 0x2B)


_READ_ERRORS = (OSError, struct.error, ValueError, KeyError, IndexError, TypeError, UnicodeDecodeError)

_CLI_DATA_DIRECTORY = 14


def assembly_references(dll_path: str) -> dict[str, str]:
    try:
        with open(dll_path, 'rb') as f:
            data = f.read()
        return _read_references(data)
    except _READ_ERRORS:
        return {}


def has_cli_header(dll_path: str) -> bool:
    """True for a PE that declares managed code, whether or not the rest of it is readable."""
    try:
        with open(dll_path, 'rb') as f:
            return _cli_rva(f.read()) != 0
    except _READ_ERRORS:
        return False


def _cli_rva(d: bytes) -> int:
    pe = struct.unpack_from('<I', d, 0x3C)[0]
    if d[pe:pe + 4] != b'PE\0\0':
        raise ValueError('not a PE file')
    optional_size = struct.unpack_from('<H', d, pe + 20)[0]
    optional = pe + 24
    directories = 96 if struct.unpack_from('<H', d, optional)[0] == 0x10B else 112
    if optional_size < directories + (_CLI_DATA_DIRECTORY + 1) * 8:
        return 0
    return struct.unpack_from('<I', d, optional + directories + _CLI_DATA_DIRECTORY * 8)[0]


def _read_references(d: bytes) -> dict[str, str]:
    u16 = lambda o: struct.unpack_from('<H', d, o)[0]
    u32 = lambda o: struct.unpack_from('<I', d, o)[0]

    cli_rva = _cli_rva(d)
    pe = u32(0x3C)
    section_count = u16(pe + 6)
    optional_size = u16(pe + 20)
    optional = pe + 24
    sections = [struct.unpack_from('<8sIIII', d, optional + optional_size + i * 40) for i in range(section_count)]

    def offset(rva: int) -> int:
        for _, virtual_size, virtual_address, raw_size, raw_offset in sections:
            if virtual_address <= rva < virtual_address + max(virtual_size, raw_size):
                return rva - virtual_address + raw_offset
        raise ValueError(f'RVA {rva:#x} is in no section')

    if not cli_rva:
        raise ValueError('no CLI header')
    metadata = offset(u32(offset(cli_rva) + 8))
    p = metadata + 16 + u32(metadata + 12) + 2
    stream_count = u16(p)
    p += 2
    streams = {}
    for _ in range(stream_count):
        stream_offset = u32(p)
        end = d.index(b'\0', p + 8)
        streams[d[p + 8:end].decode('ascii')] = metadata + stream_offset
        p = (end + 4) & ~3

    tables = streams.get('#~', streams.get('#-'))
    heap_sizes = d[tables + 6]
    valid = struct.unpack_from('<Q', d, tables + 8)[0]
    rows = {}
    p = tables + 24
    for table in range(64):
        if valid >> table & 1:
            rows[table] = u32(p)
            p += 4

    string_idx = 4 if heap_sizes & 1 else 2
    guid_idx = 4 if heap_sizes & 2 else 2
    blob_idx = 4 if heap_sizes & 4 else 2

    def simple(table: int) -> int:
        return 4 if rows.get(table, 0) > 0xFFFF else 2

    def coded(tag_bits: int, targets) -> int:
        return 4 if max(rows.get(t, 0) for t in targets) >= 1 << (16 - tag_bits) else 2

    type_def_or_ref = coded(2, (2, 1, 0x1B))
    row_size = {
        0x00: 2 + string_idx + 3 * guid_idx,
        0x01: coded(2, (0, 0x1A, 0x23, 1)) + 2 * string_idx,
        0x02: 4 + 2 * string_idx + type_def_or_ref + simple(4) + simple(6),
        0x03: simple(4),
        0x04: 2 + string_idx + blob_idx,
        0x05: simple(6),
        0x06: 8 + string_idx + blob_idx + simple(8),
        0x07: simple(8),
        0x08: 4 + string_idx,
        0x09: simple(2) + type_def_or_ref,
        0x0A: coded(3, (2, 1, 0x1A, 6, 0x1B)) + string_idx + blob_idx,
        0x0B: 2 + coded(2, (4, 8, 0x17)) + blob_idx,
        0x0C: coded(5, _HAS_CUSTOM_ATTRIBUTE) + coded(3, (6, 0x0A)) + blob_idx,
        0x0D: coded(1, (4, 8)) + blob_idx,
        0x0E: 2 + coded(2, (2, 6, 0x20)) + blob_idx,
        0x0F: 6 + simple(2),
        0x10: 4 + simple(4),
        0x11: blob_idx,
        0x12: simple(2) + simple(0x14),
        0x13: simple(0x14),
        0x14: 2 + string_idx + type_def_or_ref,
        0x15: simple(2) + simple(0x17),
        0x16: simple(0x17),
        0x17: 2 + string_idx + blob_idx,
        0x18: 2 + simple(6) + coded(1, (0x14, 0x17)),
        0x19: simple(2) + 2 * coded(1, (6, 0x0A)),
        0x1A: string_idx,
        0x1B: blob_idx,
        0x1C: 2 + coded(1, (4, 6)) + string_idx + simple(0x1A),
        0x1D: 4 + simple(4),
        0x1E: 8,
        0x1F: 4,
        0x20: 16 + blob_idx + 2 * string_idx,
        0x21: 4,
        0x22: 12,
    }
    for table in range(_ASSEMBLY_REF):
        p += rows.get(table, 0) * row_size[table]

    strings = streams['#Strings']
    unpack_string_idx = '<I' if string_idx == 4 else '<H'
    references = {}
    for _ in range(rows.get(_ASSEMBLY_REF, 0)):
        version = struct.unpack_from('<4H', d, p)
        name_at = strings + struct.unpack_from(unpack_string_idx, d, p + 12 + blob_idx)[0]
        name = d[name_at:d.index(b'\0', name_at)].decode('utf-8')
        references[name] = '.'.join(str(part) for part in version)
        p += 12 + 2 * blob_idx + 2 * string_idx
    return references
