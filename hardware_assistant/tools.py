"""
Typed hardware inspection tools exposed to the LLM / planner.

Each tool returns a structured envelope `{tool, status, source, facts, warnings}` so:
- The LLM never invents specs when a tool fails or lacks root privileges.
- Portable fallbacks run automatically when a Linux utility is missing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from hardware_assistant.parsers import (
    parse_dmidecode_memory,
    parse_free_bytes,
    parse_lsblk_json,
    parse_lscpu_json,
    parse_lscpu_text,
    parse_lspci_mm,
    parse_proc_cpuinfo,
    parse_proc_meminfo,
)
from hardware_assistant.safety import SafeSystemExecutor


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    handler: Callable[[SafeSystemExecutor], dict[str, Any]]


def get_cpu_info(executor: SafeSystemExecutor) -> dict[str, Any]:
    """Inspect CPU architecture, model, core/thread counts, and frequency with fallbacks."""
    warnings: list[str] = []
    res = executor.run_command('lscpu_json')
    if res.status == 'ok':
        try:
            return {
                'tool': 'get_cpu_info',
                'status': 'ok',
                'source': 'lscpu --json',
                'facts': parse_lscpu_json(res.stdout),
                'warnings': warnings,
            }
        except Exception as exc:
            warnings.append(f'Failed to parse lscpu JSON ({exc}); falling back.')
    else:
        warnings.append(f'lscpu --json unavailable ({res.status}): {res.stderr}')

    res_txt = executor.run_command('lscpu_text')
    if res_txt.status == 'ok':
        return {
            'tool': 'get_cpu_info',
            'status': 'ok',
            'source': 'lscpu',
            'facts': parse_lscpu_text(res_txt.stdout),
            'warnings': warnings,
        }

    ok, content = executor.read_sys_proc_file('/proc/cpuinfo')
    if ok:
        return {
            'tool': 'get_cpu_info',
            'status': 'partial',
            'source': '/proc/cpuinfo',
            'facts': parse_proc_cpuinfo(content),
            'warnings': warnings,
        }

    return {
        'tool': 'get_cpu_info',
        'status': 'unavailable',
        'source': None,
        'facts': {},
        'warnings': warnings + [content],
    }


def get_memory_summary(executor: SafeSystemExecutor) -> dict[str, Any]:
    """Inspect installed, used, and available RAM without requiring root privileges."""
    warnings: list[str] = []
    res = executor.run_command('free_bytes')
    if res.status == 'ok':
        facts = parse_free_bytes(res.stdout)
        if facts.get('total_gb') is not None:
            return {
                'tool': 'get_memory_summary',
                'status': 'ok',
                'source': 'free -b',
                'facts': facts,
                'warnings': warnings,
            }
    else:
        warnings.append(f'free -b unavailable ({res.status}): {res.stderr}')

    ok, content = executor.read_sys_proc_file('/proc/meminfo')
    if ok:
        return {
            'tool': 'get_memory_summary',
            'status': 'ok',
            'source': '/proc/meminfo',
            'facts': parse_proc_meminfo(content),
            'warnings': warnings,
        }

    return {
        'tool': 'get_memory_summary',
        'status': 'unavailable',
        'source': None,
        'facts': {},
        'warnings': warnings + [content],
    }


def get_memory_upgrade_info(executor: SafeSystemExecutor) -> dict[str, Any]:
    """
    Inspect DIMM slots, installed modules, and motherboard max RAM capacity.
    Gracefully handles non-root permissions: tries `dmidecode`, then passwordless `sudo -n dmidecode`,
    then falls back to `get_memory_summary` with explicit unknown fields so the assistant never guesses.
    """
    warnings: list[str] = []
    res = executor.run_command('dmidecode_memory')
    if res.status == 'permission_denied':
        warnings.append('Direct dmidecode denied (requires root); trying non-interactive sudo -n.')
        res = executor.run_command('dmidecode_memory_sudo_n')

    if res.status == 'ok':
        facts = parse_dmidecode_memory(res.stdout)
        return {
            'tool': 'get_memory_upgrade_info',
            'status': 'ok',
            'source': 'dmidecode -t memory',
            'facts': facts,
            'warnings': warnings,
        }

    warnings.append(f'dmidecode unavailable ({res.status}): {res.stderr}')
    mem_summary = get_memory_summary(executor)
    total_gb = mem_summary.get('facts', {}).get('total_gb')
    return {
        'tool': 'get_memory_upgrade_info',
        'status': 'partial_permission_denied' if res.status == 'permission_denied' else 'partial',
        'source': mem_summary.get('source'),
        'facts': {
            'installed_total_gb': total_gb,
            'max_capacity_gb': None,
            'total_slots': None,
            'slots_used': None,
            'slots_free': None,
            'max_per_slot_gb': None,
            'can_add_more': None,
            'modules': [],
        },
        'warnings': warnings
        + [
            'Root privileges (e.g., running with sudo) are required to inspect physical RAM slots and motherboard max capacity via dmidecode.'
        ],
    }


def get_storage_devices(executor: SafeSystemExecutor) -> dict[str, Any]:
    """Inspect disks, SSD/NVMe transport, models, capacities, and mountpoints."""
    warnings: list[str] = []
    res = executor.run_command('lsblk_json')
    if res.status == 'ok':
        try:
            disks = parse_lsblk_json(res.stdout)
            return {
                'tool': 'get_storage_devices',
                'status': 'ok',
                'source': 'lsblk -J',
                'facts': {'disks': disks},
                'warnings': warnings,
            }
        except Exception as exc:
            warnings.append(f'lsblk JSON parse error ({exc}).')
    else:
        warnings.append(f'lsblk unavailable ({res.status}): {res.stderr}')

    # Fallback: check PCIe NVMe controllers via lspci
    pci = executor.run_command('lspci_mm')
    if pci.status == 'ok':
        parsed = parse_lspci_mm(pci.stdout)
        return {
            'tool': 'get_storage_devices',
            'status': 'partial',
            'source': 'lspci -mm (fallback)',
            'facts': {'disks': [], 'nvme_controllers': parsed['nvme_controllers']},
            'warnings': warnings,
        }

    return {
        'tool': 'get_storage_devices',
        'status': 'unavailable',
        'source': None,
        'facts': {'disks': []},
        'warnings': warnings,
    }


def get_pci_and_gpu_info(executor: SafeSystemExecutor) -> dict[str, Any]:
    """Inspect GPU(s), NVMe controllers, and Wi-Fi/network adapters via lspci."""
    warnings: list[str] = []
    res = executor.run_command('lspci_mm')
    if res.status == 'ok':
        return {
            'tool': 'get_pci_and_gpu_info',
            'status': 'ok',
            'source': 'lspci -mm',
            'facts': parse_lspci_mm(res.stdout),
            'warnings': warnings,
        }
    warnings.append(f'lspci -mm unavailable ({res.status}): {res.stderr}')
    return {
        'tool': 'get_pci_and_gpu_info',
        'status': 'unavailable',
        'source': None,
        'facts': {'gpus': [], 'nvme_controllers': [], 'network_adapters': []},
        'warnings': warnings,
    }


def get_system_board_info(executor: SafeSystemExecutor) -> dict[str, Any]:
    """Read unprivileged DMI board/product/BIOS identifiers from /sys/class/dmi/id/*."""
    fields = ('board_vendor', 'board_name', 'product_name', 'bios_version')
    facts: dict[str, str | None] = {}
    warnings: list[str] = []
    any_ok = False
    for name in fields:
        ok, content = executor.read_sys_proc_file(f'/sys/class/dmi/id/{name}')
        if ok:
            facts[name] = content.strip()
            any_ok = True
        else:
            facts[name] = None
            warnings.append(content)
    return {
        'tool': 'get_system_board_info',
        'status': 'ok' if any_ok else 'unavailable',
        'source': '/sys/class/dmi/id/*',
        'facts': facts,
        'warnings': warnings if not any_ok else [],
    }


TOOL_REGISTRY: dict[str, ToolSpec] = {
    'get_cpu_info': ToolSpec(
        name='get_cpu_info',
        description='Inspect CPU architecture, model, physical cores, logical threads, and max frequency.',
        handler=get_cpu_info,
    ),
    'get_memory_summary': ToolSpec(
        name='get_memory_summary',
        description='Inspect total, used, and available RAM without root privileges.',
        handler=get_memory_summary,
    ),
    'get_memory_upgrade_info': ToolSpec(
        name='get_memory_upgrade_info',
        description='Inspect RAM slots used/free, installed DIMMs, and maximum supported board memory.',
        handler=get_memory_upgrade_info,
    ),
    'get_storage_devices': ToolSpec(
        name='get_storage_devices',
        description='Inspect storage drives, NVMe vs SATA transport, SSD vs HDD, capacities, and mountpoints.',
        handler=get_storage_devices,
    ),
    'get_pci_and_gpu_info': ToolSpec(
        name='get_pci_and_gpu_info',
        description='Inspect GPU(s), NVMe PCIe controllers, and Wi-Fi/Ethernet adapters.',
        handler=get_pci_and_gpu_info,
    ),
    'get_system_board_info': ToolSpec(
        name='get_system_board_info',
        description='Inspect laptop model, motherboard vendor/name, and BIOS version from /sys/class/dmi/id.',
        handler=get_system_board_info,
    ),
}
