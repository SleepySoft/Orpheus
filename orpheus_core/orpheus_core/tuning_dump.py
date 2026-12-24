"""Read ORPHDUMP v1 numeric snapshots using a trusted compiled host plan."""
import json
import math
import struct
import zlib
from .tuning_import import TuningImportError
from .tuning_package import parse_package

HEADER = struct.Struct('<8sHHII')
RECORD = struct.Struct('<IBBHIII')
CAP = 64 * 1024 * 1024


def decode_runtime_dump(data, host_plan):
    if len(data) < HEADER.size:
        raise TuningImportError('truncated dump header')
    magic, version, flags, size, crc = HEADER.unpack_from(data)
    if magic != b'ORPHDUMP' or version != 1 or flags or size > CAP or len(data) != HEADER.size + size:
        raise TuningImportError('invalid dump header or length')
    payload = memoryview(data)[HEADER.size:]
    if zlib.crc32(payload) != crc:
        raise TuningImportError('dump CRC mismatch')
    binding = host_plan.get('tuning_binding') or {}
    compatibility = binding.get('compatibility') or {}
    if len(payload) < 96 or any(compatibility.get(k) != bytes(payload[i*32:(i+1)*32]).hex()
                               for i, k in enumerate(('graph_sha256','plan_sha256','id_map_sha256'))):
        raise TuningImportError('dump/model fingerprint mismatch')
    pos = 96
    def u32():
        nonlocal pos
        if pos+4 > len(payload):
            raise TuningImportError('truncated dump field')
        value = struct.unpack_from('<I',payload,pos)[0]; pos += 4
        return value
    def string():
        nonlocal pos
        n = u32()
        if n > 1024*1024 or pos+n > len(payload):
            raise TuningImportError('invalid dump string length')
        try:
            value = bytes(payload[pos:pos+n]).decode('utf-8','strict')
        except UnicodeDecodeError as exc:
            raise TuningImportError('invalid dump UTF-8') from exc
        pos += n
        return value
    def pairs(items):
        obj = {}
        for key, value in items:
            if key in obj:
                raise TuningImportError('duplicate dump metadata key')
            obj[key] = value
        return obj
    group_id, name = string(), string()
    metadata = json.loads(string(), object_pairs_hook=pairs)
    if not isinstance(metadata,dict):
        raise TuningImportError('dump metadata must be an object')
    rows, arena_size = u32(), u32()
    if not 0 < rows <= 65536 or arena_size > CAP or pos+rows*RECORD.size+arena_size != len(payload):
        raise TuningImportError('invalid dump directory or arena size')
    directory = payload[pos:pos+rows*RECORD.size]; arena = payload[pos+rows*RECORD.size:]
    slots = binding.get('slots') or []
    catalog = {s['data_id']:s for s in slots}
    if len(catalog) != len(slots):
        raise TuningImportError('ambiguous host Data IDs')
    seen = set(); entries = []; end = 0; flat_layouts = []
    for nid, dtype, rank, reserved, count, offset, length in RECORD.iter_unpack(directory):
        slot = catalog.get(nid)
        if nid in seen or slot is None or not slot.get('host_candidate'):
            raise TuningImportError('duplicate or unknown snapshot Data ID')
        seen.add(nid)
        kind = {1:('f32','f',4),2:('i32','i',4),7:('bool','B',1)}.get(dtype)
        if kind is None or rank not in (0,1) or reserved or not 0 < count <= 1048576 or (not rank and count != 1):
            raise TuningImportError('invalid snapshot descriptor')
        typ, fmt, width = kind
        shape = [count] if rank else []
        expected_offset = (end+width-1)//width*width
        if typ != slot['dtype'] or shape != slot['shape'] or count != slot['count'] or length != count*width or offset != expected_offset or offset+length > len(arena) or any(arena[end:offset]):
            raise TuningImportError('dump slot shape/type/alignment mismatch')
        values = list(struct.unpack_from('<'+fmt*count,arena,offset)); end = offset+length
        if typ == 'bool':
            if any(v not in (0,1) for v in values):
                raise TuningImportError('invalid boolean dump value')
            values = [bool(v) for v in values]
        if any(type(v) is float and not math.isfinite(v) for v in values):
            raise TuningImportError('nonfinite dump value')
        # Readback is evidence of actual values, not a guarantee of replay
        # admission; ordinary binder validates range before applying a package.
        entries.append(dict(instance_path=slot['instance_path'],slot=slot['slot'],dtype=typ,shape=shape,value=values if rank else values[0]))
        # v1 stores a single contiguous vector. Preserve the original catalog
        # axes as trusted optional group metadata, not a new directory rank.
        if slot.get('catalog_shape'):
            flat_layouts.append(dict(instance_path=slot['instance_path'],slot=slot['slot'],
                catalog_shape=slot['catalog_shape'],shape=slot['shape'],storage_order=slot['storage_order']))
    if end != len(arena):
        raise TuningImportError('trailing dump arena bytes')
    if flat_layouts:metadata['array_layouts']=flat_layouts
    return parse_package(dict(version=1,compatibility=compatibility,groups=[dict(id=group_id,name=name,metadata=metadata,entries=entries)]))


def encode_runtime_dump(package, host_plan):
    """Re-encode a category subset of an actual decoded snapshot, never raw memory."""
    binding = host_plan.get('tuning_binding') or {}
    compatibility = binding.get('compatibility') or {}
    if package.compatibility != compatibility or len(package.groups) != 1:
        raise TuningImportError('snapshot/model mismatch')
    group = package.to_dict()['groups'][0]
    if group['id'] != 'runtime-dump' or group['name'] != 'Runtime numeric snapshot':
        raise TuningImportError('not a runtime snapshot group')
    rows = binding.get('slots') or []
    catalog = {(tuple(s['instance_path']), s['slot']): s for s in rows}
    if len(catalog) != len(rows):
        raise TuningImportError('ambiguous snapshot catalog')
    arena, directory = bytearray(), bytearray()
    seen = set()
    for entry in group['entries']:
        row = catalog.get((tuple(entry['instance_path']),entry['slot']))
        if not row or not row.get('host_candidate') or row['data_id'] in seen:
            raise TuningImportError('unknown or duplicate snapshot slot')
        seen.add(row['data_id'])
        kind = {'f32':(1,'f',4),'i32':(2,'i',4),'bool':(7,'?',1)}.get(entry['dtype'])
        if kind is None or entry['dtype'] != row['dtype'] or entry['shape'] != row['shape']:
            raise TuningImportError('snapshot type/shape mismatch')
        code,fmt,width = kind
        rank=int(bool(entry['shape'])); values=entry['value'] if rank else [entry['value']]
        if len(values)!=row['count']:
            raise TuningImportError('snapshot count mismatch')
        raw=struct.pack('<'+fmt*len(values),*values)
        offset=(len(arena)+width-1)//width*width
        if offset+len(raw)>CAP: raise TuningImportError('snapshot arena exceeds limit')
        arena.extend(bytes(offset-len(arena))); arena.extend(raw)
        directory.extend(RECORD.pack(row['data_id'],code,rank,0,len(values),offset,len(raw)))
    if not seen: raise TuningImportError('snapshot category contains no registered slots')
    def text(value):
        data=value.encode('utf-8'); return struct.pack('<I',len(data))+data
    metadata=json.dumps(group['metadata'],ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
    payload=b''.join(bytes.fromhex(compatibility[k]) for k in ('graph_sha256','plan_sha256','id_map_sha256'))
    payload+=text(group['id'])+text(group['name'])+text(metadata)+struct.pack('<II',len(seen),len(arena))+directory+arena
    if len(payload)>CAP: raise TuningImportError('snapshot exceeds limit')
    return HEADER.pack(b'ORPHDUMP',1,0,len(payload),zlib.crc32(payload))+payload
