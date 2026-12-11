"""
Safety & sandboxing layer for Linux hardware inspection.

Design principles (addressing the Interviewer Note):
1. No arbitrary shell execution: `subprocess.run(..., shell=False)` ONLY.
2. Strict static allow-list: the LLM can NEVER pass raw shell commands, arbitrary flags,
   or arbitrary file paths. It can only invoke registered tool IDs mapped to immutable argv tuples.
3. Read-only `/proc` and `/sys` access: paths are canonicalized and verified against an explicit
   regex/prefix allow-list before opening.
4. Graceful privilege & missing-tool handling: never escalates privileges unexpectedly; reports
   `permission_denied` or `tool_missing` cleanly so fallback tools can run without hallucinating.
5. Output boundedness & privacy redaction: caps stdout bytes and redacts serials/UUIDs when desired.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
from typing import Mapping


MAX_OUTPUT_BYTES = 128 * 1024  # 128 KB cap per command
DEFAULT_TIMEOUT_SEC = 4.0

# Immutable mapping: logical command key -> exact argv tuple (never interpolated with user/LLM input)
ALLOWED_COMMANDS: dict[str, tuple[str, ...]] = {
    'lscpu_json': ('lscpu', '--json'),
    'lscpu_text': ('lscpu',),
    'free_bytes': ('free', '-b'),
    'lsblk_json': ('lsblk', '-J', '-b', '-o', 'NAME,SIZE,TYPE,TRAN,MODEL,ROTA,MOUNTPOINT'),
    'lspci_mm': ('lspci', '-mm'),
    'lspci_nn': ('lspci', '-nn'),
    'dmidecode_memory': ('dmidecode', '-t', 'memory'),
    'dmidecode_memory_sudo_n': ('sudo', '-n', 'dmidecode', '-t', 'memory'),
}

# Explicit allow-list of safe, read-only procfs / sysfs paths (no /proc/<pid>/environ, no /etc, no /dev)
ALLOWED_SYS_PROC_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r'^/proc/cpuinfo$'),
    re.compile(r'^/proc/meminfo$'),
    re.compile(r'^/sys/class/dmi/id/(board_vendor|board_name|product_name|bios_version|sys_vendor)$'),
    re.compile(r'^/sys/block/[a-zA-Z0-9_-]+/(size|removable|queue/rotational|device/model)$'),
)

REDACT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r'(Serial Number:\s*)(\S+)', re.IGNORECASE), r'\1[REDACTED]'),
    (re.compile(r'(Asset Tag:\s*)(\S+)', re.IGNORECASE), r'\1[REDACTED]'),
    (re.compile(r'(UUID:\s*)([0-9a-fA-F-]+)', re.IGNORECASE), r'\1[REDACTED]'),
)


class SecurityViolationError(ValueError):
    """Raised when an unknown command key or disallowed file path is requested."""


@dataclass(frozen=True)
class CommandResult:
    command_key: str
    status: str  # 'ok' | 'permission_denied' | 'tool_missing' | 'error'
    stdout: str
    stderr: str
    returncode: int | None = None


def validate_sys_proc_path(path: str) -> str:
    """Verify a path resolves strictly to an allow-listed read-only /proc or /sys file."""
    if '\x00' in path or '..' in path.split('/'):
        raise SecurityViolationError(f'Path traversal or null byte rejected: {path!r}')
    posix_normalized = Path(path).as_posix()
    for pattern in ALLOWED_SYS_PROC_PATTERNS:
        if pattern.match(posix_normalized):
            return posix_normalized
    raise SecurityViolationError(f'Path {path!r} is not in the read-only /proc & /sys allow-list.')


def redact_sensitive_fields(text: str) -> str:
    """Strip hardware serial numbers, asset tags, and UUIDs before external transmission."""
    out = text
    for pattern, repl in REDACT_PATTERNS:
        out = pattern.sub(repl, out)
    return out


class SafeSystemExecutor:
    """Executes allow-listed read-only commands and reads allow-listed procfs/sysfs files."""

    def __init__(self, fixture_data: Mapping[str, CommandResult | str] | None = None):
        # Optional fixture snapshot enables deterministic testing and cross-platform demos.
        self._fixture = fixture_data

    def run_command(self, command_key: str) -> CommandResult:
        if command_key not in ALLOWED_COMMANDS:
            raise SecurityViolationError(
                f'Command key {command_key!r} is not in ALLOWED_COMMANDS.'
            )

        if self._fixture is not None:
            item = self._fixture.get(command_key)
            if isinstance(item, CommandResult):
                return item
            if isinstance(item, str):
                return CommandResult(command_key=command_key, status='ok', stdout=item, stderr='', returncode=0)
            return CommandResult(
                command_key=command_key,
                status='tool_missing',
                stdout='',
                stderr=f'{command_key} unavailable in fixture',
                returncode=127,
            )

        argv = ALLOWED_COMMANDS[command_key]
        try:
            proc = subprocess.run(
                list(argv),
                shell=False,
                capture_output=True,
                text=True,
                timeout=DEFAULT_TIMEOUT_SEC,
                check=False,
            )
        except FileNotFoundError:
            return CommandResult(
                command_key=command_key,
                status='tool_missing',
                stdout='',
                stderr=f'Binary {argv[0]!r} not installed on this system.',
                returncode=127,
            )
        except PermissionError as exc:
            return CommandResult(
                command_key=command_key,
                status='permission_denied',
                stdout='',
                stderr=str(exc),
                returncode=13,
            )
        except subprocess.TimeoutExpired:
            return CommandResult(
                command_key=command_key,
                status='error',
                stdout='',
                stderr=f'Command {argv[0]!r} timed out after {DEFAULT_TIMEOUT_SEC}s.',
                returncode=124,
            )

        stdout = (proc.stdout or '')[:MAX_OUTPUT_BYTES]
        stderr = (proc.stderr or '')[:4096]
        lower_err = stderr.lower()

        if proc.returncode != 0:
            if (
                'permission denied' in lower_err
                or 'must be run as root' in lower_err
                or '/dev/mem' in lower_err
                or 'a password is required' in lower_err
            ):
                return CommandResult(
                    command_key=command_key,
                    status='permission_denied',
                    stdout=stdout,
                    stderr=stderr.strip(),
                    returncode=proc.returncode,
                )
            return CommandResult(
                command_key=command_key,
                status='error',
                stdout=stdout,
                stderr=stderr.strip(),
                returncode=proc.returncode,
            )

        return CommandResult(
            command_key=command_key,
            status='ok',
            stdout=stdout,
            stderr=stderr.strip(),
            returncode=0,
        )

    def read_sys_proc_file(self, path: str) -> tuple[bool, str]:
        """Read an allow-listed /proc or /sys file safely without shell invocation."""
        canonical = validate_sys_proc_path(path)

        if self._fixture is not None:
            val = self._fixture.get(canonical)
            if isinstance(val, str):
                return True, val
            return False, f'{canonical} not found in fixture'

        try:
            with open(canonical, 'r', encoding='utf-8', errors='replace') as fh:
                return True, fh.read(MAX_OUTPUT_BYTES)
        except PermissionError:
            return False, f'Permission denied reading {canonical}'
        except FileNotFoundError:
            return False, f'{canonical} does not exist on this system'
        except OSError as exc:
            return False, str(exc)
