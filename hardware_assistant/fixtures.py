"""Realistic Linux laptop hardware fixtures for offline tests and cross-platform demos."""

import json

from hardware_assistant.safety import CommandResult


_COMMON_FIXTURE = {
    'lscpu_json': json.dumps({
        'lscpu': [
            {'field': 'Architecture:', 'data': 'x86_64'},
            {'field': 'CPU(s):', 'data': '16'},
            {'field': 'Thread(s) per core:', 'data': '2'},
            {'field': 'Core(s) per socket:', 'data': '8'},
            {'field': 'Model name:', 'data': 'AMD Ryzen 7 7840U w/ Radeon 780M Graphics'},
            {'field': 'CPU max MHz:', 'data': '5132.0000'},
            {'field': 'Virtualization:', 'data': 'AMD-V'},
        ]
    }),
    'free_bytes': (
        '               total        used        free      shared  buff/cache   available\n'
        'Mem:     17179869184  6871947674  4294967296   536870912  6012954214 10307921510\n'
        'Swap:     4294967296           0  4294967296\n'
    ),
    'lsblk_json': json.dumps({
        'blockdevices': [
            {
                'name': 'nvme0n1',
                'size': 1024209543168,
                'type': 'disk',
                'tran': 'nvme',
                'model': 'Samsung SSD 980 PRO 1TB',
                'rota': False,
                'mountpoint': None,
                'children': [
                    {
                        'name': 'nvme0n1p1',
                        'size': 536870912,
                        'type': 'part',
                        'tran': None,
                        'model': None,
                        'rota': False,
                        'mountpoint': '/boot/efi',
                    },
                    {
                        'name': 'nvme0n1p2',
                        'size': 1023670000000,
                        'type': 'part',
                        'tran': None,
                        'model': None,
                        'rota': False,
                        'mountpoint': '/',
                    },
                ],
            }
        ]
    }),
    'lspci_mm': (
        '00:00.0 "Host bridge" "Advanced Micro Devices, Inc. [AMD]" "Phoenix Root Complex" "Lenovo" "ThinkPad T14 Gen 4"\n'
        '01:00.0 "Non-Volatile memory controller" "Samsung Electronics Co Ltd" "NVMe SSD Controller PM9A1/PM9A3/980PRO" "Samsung" "980 PRO"\n'
        'c2:00.0 "VGA compatible controller" "Advanced Micro Devices, Inc. [AMD]" "Phoenix1 Radeon 780M" "Lenovo" "Device 50c9"\n'
        '02:00.0 "Network controller" "Qualcomm Technologies, Inc" "QCNFA765 Wireless Network Adapter" "Lenovo" "Wi-Fi 6E"\n'
    ),
    '/proc/cpuinfo': (
        'processor\t: 0\n'
        'model name\t: AMD Ryzen 7 7840U w/ Radeon 780M Graphics\n'
        'cpu MHz\t\t: 3300.000\n'
        'cpu cores\t: 8\n'
    ),
    '/proc/meminfo': (
        'MemTotal:       16777216 kB\n'
        'MemFree:         4194304 kB\n'
        'MemAvailable:   10066329 kB\n'
    ),
    '/sys/class/dmi/id/board_vendor': 'LENOVO\n',
    '/sys/class/dmi/id/board_name': '21K3CTO1WW\n',
    '/sys/class/dmi/id/product_name': 'ThinkPad T14 Gen 4\n',
    '/sys/class/dmi/id/bios_version': 'R2FET58W (1.38)\n',
}

_DMIDECODE_OK = (
    '# dmidecode 3.5\n'
    'Handle 0x0010, DMI type 16, 23 bytes\n'
    'Physical Memory Array\n'
    '\tLocation: System Board Or Motherboard\n'
    '\tUse: System Memory\n'
    '\tMaximum Capacity: 64 GB\n'
    '\tNumber Of Devices: 2\n'
    '\n'
    'Handle 0x0011, DMI type 17, 92 bytes\n'
    'Memory Device\n'
    '\tTotal Width: 64 bits\n'
    '\tData Width: 64 bits\n'
    '\tSize: 16 GB\n'
    '\tLocator: DIMM 0\n'
    '\tType: DDR5\n'
    '\tSpeed: 5600 MT/s\n'
    '\tManufacturer: Crucial\n'
    '\tSerial Number: 1234ABCD\n'
    '\n'
    'Handle 0x0012, DMI type 17, 92 bytes\n'
    'Memory Device\n'
    '\tSize: No Module Installed\n'
    '\tLocator: DIMM 1\n'
    '\tType: Unknown\n'
)

FIXTURES: dict[str, dict[str, CommandResult | str]] = {
    'sample_laptop': {
        **_COMMON_FIXTURE,
        'dmidecode_memory': _DMIDECODE_OK,
    },
    'no_root_laptop': {
        **_COMMON_FIXTURE,
        'dmidecode_memory': CommandResult(
            command_key='dmidecode_memory',
            status='permission_denied',
            stdout='',
            stderr='/dev/mem: Permission denied',
            returncode=1,
        ),
        'dmidecode_memory_sudo_n': CommandResult(
            command_key='dmidecode_memory_sudo_n',
            status='permission_denied',
            stdout='',
            stderr='sudo: a password is required',
            returncode=1,
        ),
    },
}
