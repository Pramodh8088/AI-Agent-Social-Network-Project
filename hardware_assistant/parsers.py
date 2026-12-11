"""Structured parsers and normalizers for Linux hardware inspection outputs."""

from __future__ import annotations

import json
import re
import shlex
from typing import Any


def _to_gb(value_bytes: float) -> float:
    return round(value_bytes / (1024 ** 3), 2)


def _parse_size_to_gb(size_str: str) -> float | None:
    """Parse sizes like '16 GB', '16384 MB', '512 GiB', or integer bytes into GB."""
    s = size_str.strip()
    m = re.match(r'^(\d+(?:\.\d+)?)\s*(GB|GiB|MB|MiB|TB|TiB)?$', s, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or '').lower()
    if unit in ('tb', 'tib'):
        return round(val * 1024, 2)
    if unit in ('gb', 'gib'):
        return round(val, 2)
    if unit in ('mb', 'mib'):
        return round(val / 1024, 2)
    return _to_gb(val)


def parse_lscpu_json(raw_json: str) -> dict[str, Any]:
    data = json.loads(raw_json)
    rows = data.get('lscpu', [])
    kv: dict[str, str] = {}
    for row in rows:
        field = str(row.get('field', '')).rstrip(':').strip().lower()
        val = str(row.get('data', '')).strip()
        if field:
            kv[field] = val

    def _int(key: str) -> int | None:
        raw = kv.get(key)
        if raw and raw.isdigit():
            return int(raw)
        return None

    cores_per_socket = _int('core(s) per socket')
    sockets = _int('socket(s)') or 1
    physical_cores = cores_per_socket * sockets if cores_per_socket else None

    max_mhz = None
    if 'cpu max mhz' in kv:
        try:
            max_mhz = round(float(kv['cpu max mhz']), 1)
        except ValueError:
            pass

    return {
        'architecture': kv.get('architecture'),
        'model_name': kv.get('model name'),
        'logical_cpus': _int('cpu(s)'),
        'physical_cores': physical_cores,
        'threads_per_core': _int('thread(s) per core'),
        'max_mhz': max_mhz,
        'virtualization': kv.get('virtualization'),
    }


def parse_lscpu_text(raw_text: str) -> dict[str, Any]:
    kv: dict[str, str] = {}
    for line in raw_text.splitlines():
        if ':' not in line:
            continue
        k, _, v = line.partition(':')
        kv[k.strip().lower()] = v.strip()

    def _int(key: str) -> int | None:
        raw = kv.get(key, '')
        return int(raw) if raw.isdigit() else None

    cores = _int('core(s) per socket')
    sockets = _int('socket(s)') or 1
    return {
        'architecture': kv.get('architecture'),
        'model_name': kv.get('model name'),
        'logical_cpus': _int('cpu(s)'),
        'physical_cores': (cores * sockets) if cores else None,
        'threads_per_core': _int('thread(s) per core'),
        'max_mhz': None,
        'virtualization': kv.get('virtualization'),
    }


def parse_proc_cpuinfo(raw_text: str) -> dict[str, Any]:
    processors = 0
    model_name = None
    cpu_cores = None
    for line in raw_text.splitlines():
        if line.startswith('processor'):
            processors += 1
        elif line.lower().startswith('model name') and ':' in line and not model_name:
            model_name = line.partition(':')[2].strip()
        elif line.lower().startswith('cpu cores') and ':' in line and cpu_cores is None:
            val = line.partition(':')[2].strip()
            if val.isdigit():
                cpu_cores = int(val)
    return {
        'architecture': None,
        'model_name': model_name,
        'logical_cpus': processors or None,
        'physical_cores': cpu_cores,
        'threads_per_core': None,
        'max_mhz': None,
        'virtualization': None,
    }


def parse_free_bytes(raw_text: str) -> dict[str, Any]:
    for line in raw_text.splitlines():
        if line.lower().startswith('mem:'):
            parts = line.split()
            if len(parts) >= 4:
                total_b = int(parts[1])
                used_b = int(parts[2])
                avail_b = int(parts[6]) if len(parts) >= 7 else int(parts[3])
                return {
                    'total_gb': _to_gb(total_b),
                    'used_gb': _to_gb(used_b),
                    'available_gb': _to_gb(avail_b),
                }
    return {'total_gb': None, 'used_gb': None, 'available_gb': None}


def parse_proc_meminfo(raw_text: str) -> dict[str, Any]:
    kv_kb: dict[str, int] = {}
    for line in raw_text.splitlines():
        m = re.match(r'^(\w+):\s+(\d+)\s+kB', line)
        if m:
            kv_kb[m.group(1)] = int(m.group(2))
    total_kb = kv_kb.get('MemTotal')
    avail_kb = kv_kb.get('MemAvailable') or kv_kb.get('MemFree')
    total_gb = round(total_kb / (1024 * 1024), 2) if total_kb is not None else None
    avail_gb = round(avail_kb / (1024 * 1024), 2) if avail_kb is not None else None
    used_gb = round(total_gb - avail_gb, 2) if (total_gb is not None and avail_gb is not None) else None
    return {
        'total_gb': total_gb,
        'used_gb': used_gb,
        'available_gb': avail_gb,
    }


def parse_dmidecode_memory(raw_text: str) -> dict[str, Any]:
    """Parse `dmidecode -t memory` into board max capacity, slot counts, and installed DIMMs."""
    max_capacity_gb = None
    total_slots = None
    modules: list[dict[str, Any]] = []

    blocks = re.split(r'\nHandle\s+0x[0-9a-fA-F]+', raw_text)
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        is_array = any('Physical Memory Array' in ln for ln in lines)
        is_device = any(ln == 'Memory Device' for ln in lines)

        kv: dict[str, str] = {}
        for ln in lines:
            if ':' in ln:
                k, _, v = ln.partition(':')
                kv[k.strip().lower()] = v.strip()

        if is_array:
            if 'maximum capacity' in kv:
                max_capacity_gb = _parse_size_to_gb(kv['maximum capacity'])
            if 'number of devices' in kv and kv['number of devices'].isdigit():
                total_slots = int(kv['number of devices'])

        if is_device:
            size_raw = kv.get('size', '')
            installed = bool(size_raw) and 'no module' not in size_raw.lower() and 'unknown' not in size_raw.lower()
            size_gb = _parse_size_to_gb(size_raw) if installed else 0.0
            modules.append({
                'locator': kv.get('locator', 'Unknown'),
                'installed': installed,
                'size_gb': size_gb,
                'type': kv.get('type') if installed else None,
                'speed': kv.get('speed') if installed else None,
                'manufacturer': kv.get('manufacturer') if installed else None,
            })

    if total_slots is None and modules:
        total_slots = len(modules)

    installed_modules = [m for m in modules if m['installed']]
    slots_used = len(installed_modules) if modules else None
    slots_free = (total_slots - slots_used) if (total_slots is not None and slots_used is not None) else None
    installed_total_gb = round(sum(m['size_gb'] or 0.0 for m in installed_modules), 2) if modules else None

    max_per_slot_gb = None
    if max_capacity_gb is not None and total_slots and total_slots > 0:
        max_per_slot_gb = round(max_capacity_gb / total_slots, 2)

    can_add_more = None
    if slots_free is not None and max_capacity_gb is not None and installed_total_gb is not None:
        can_add_more = slots_free > 0 and installed_total_gb < max_capacity_gb

    return {
        'max_capacity_gb': max_capacity_gb,
        'total_slots': total_slots,
        'slots_used': slots_used,
        'slots_free': slots_free,
        'installed_total_gb': installed_total_gb,
        'max_per_slot_gb': max_per_slot_gb,
        'can_add_more': can_add_more,
        'modules': modules,
    }


def parse_lsblk_json(raw_json: str) -> list[dict[str, Any]]:
    data = json.loads(raw_json)
    devices: list[dict[str, Any]] = []
    for dev in data.get('blockdevices', []):
        if dev.get('type') != 'disk':
            continue
        raw_size = dev.get('size')
        size_gb = None
        if isinstance(raw_size, (int, float)):
            size_gb = _to_gb(float(raw_size))
        elif isinstance(raw_size, str) and raw_size.isdigit():
            size_gb = _to_gb(float(raw_size))

        tran = (dev.get('tran') or '').lower() or None
        rota = dev.get('rota')
        is_rotational = bool(int(rota)) if isinstance(rota, str) and rota.isdigit() else bool(rota)
        name = dev.get('name', '')
        is_nvme = (tran == 'nvme') or name.startswith('nvme')
        is_ssd = (not is_rotational) or is_nvme

        partitions = []
        for child in dev.get('children') or []:
            c_size = child.get('size')
            partitions.append({
                'name': child.get('name'),
                'size_gb': _to_gb(float(c_size)) if isinstance(c_size, (int, float)) else None,
                'mountpoint': child.get('mountpoint'),
            })

        devices.append({
            'name': name,
            'size_gb': size_gb,
            'transport': 'nvme' if is_nvme else (tran or 'unknown'),
            'is_nvme': is_nvme,
            'is_ssd': is_ssd,
            'model': (dev.get('model') or '').strip() or None,
            'partitions': partitions,
        })
    return devices


def parse_lspci_mm(raw_text: str) -> dict[str, list[dict[str, str]]]:
    gpus: list[dict[str, str]] = []
    nvme_controllers: list[dict[str, str]] = []
    network_adapters: list[dict[str, str]] = []

    for line in raw_text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            tokens = shlex.split(line)
        except ValueError:
            continue
        if len(tokens) < 4:
            continue

        slot, dev_class, vendor, device = tokens[0], tokens[1], tokens[2], tokens[3]
        entry = {'slot': slot, 'class': dev_class, 'vendor': vendor, 'device': device}
        cls_lower = dev_class.lower()

        if any(k in cls_lower for k in ('vga', '3d controller', 'display controller')):
            gpus.append(entry)
        elif 'non-volatile memory' in cls_lower or 'nvme' in cls_lower:
            nvme_controllers.append(entry)
        elif 'network controller' in cls_lower or 'ethernet controller' in cls_lower:
            network_adapters.append(entry)

    return {
        'gpus': gpus,
        'nvme_controllers': nvme_controllers,
        'network_adapters': network_adapters,
    }
