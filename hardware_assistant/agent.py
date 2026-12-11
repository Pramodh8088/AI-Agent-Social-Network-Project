"""
Grounded Tool-Calling Hardware Q&A Agent.

Key design guarantees:
1. Tool-calling only uses registered tool names in TOOL_REGISTRY (no arbitrary shell execution).
2. Privacy-first: defaults to local execution (Ollama if available, otherwise local deterministic
   planner + grounded synthesizer) so hardware details never leave the laptop unless configured.
3. Anti-hallucination: never guesses missing specs; explicitly says "I don't know" when root
   permissions or hardware sensors/tools are unavailable.
4. Multi-turn follow-up support: maintains conversation history, active topic, and cached tool facts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
import re
from typing import Any

import requests

from hardware_assistant.safety import SafeSystemExecutor, redact_sensitive_fields
from hardware_assistant.tools import TOOL_REGISTRY


SYSTEM_PROMPT = (
    'You are a local Linux Hardware Q&A Assistant. '
    'Answer strictly using the structured facts returned by the read-only hardware tools. '
    'Never guess or invent hardware specifications. '
    'If a required field is null, missing, or blocked due to missing root permissions (e.g., dmidecode), '
    'clearly state "I don\'t know" for that part and explain what tool/permission is missing. '
    'Keep answers concise, accurate, and plain-language.'
)


def _format_gb(val: float | None) -> str:
    if val is None:
        return 'unknown'
    if float(val).is_integer():
        return f'{int(val)} GB'
    return f'{val:.2f} GB'


@dataclass
class AssistantReply:
    answer: str
    tools_called: list[str] = field(default_factory=list)
    tool_results: list[dict[str, Any]] = field(default_factory=list)
    provider_used: str = 'local-grounded'
    left_machine: bool = False


class HardwareAssistantAgent:
    """Multi-turn tool-calling chatbot for Linux hardware Q&A."""

    def __init__(
        self,
        executor: SafeSystemExecutor | None = None,
        provider: str = 'auto',
        redact_for_cloud: bool = True,
    ):
        self.executor = executor or SafeSystemExecutor()
        self.provider = provider.lower()
        self.redact_for_cloud = redact_for_cloud
        self.history: list[dict[str, str]] = []
        self.last_topic: str | None = None
        self.cached_tools: dict[str, dict[str, Any]] = {}

    def _plan_tools_for_question(self, question: str) -> tuple[list[str], str | None]:
        """Select the exact read-only tools required for a question + follow-up context."""
        q = question.lower()
        tools: list[str] = []
        topic = self.last_topic

        # Reject/flag physical attributes not exposed by Linux hardware CLI tools
        unsupported_attrs = (
            'color', 'colour', 'weight', 'battery', 'wattage', 'charger',
            'touchscreen', 'webcam', 'keyboard', 'price', 'warranty',
        )
        if any(attr in q for attr in unsupported_attrs):
            return [], None

        if any(w in q for w in ('ram', 'memory', 'dimm', 'slot', 'ddr', 'upgrade', 'add more')):
            topic = 'memory'
            if any(w in q for w in ('add', 'more', 'slot', 'upgrade', 'max', 'support', 'ddr', 'speed', 'stick')):
                tools.extend(['get_memory_upgrade_info', 'get_memory_summary'])
            else:
                tools.append('get_memory_summary')
                if any(w in q for w in ('type', 'ddr', 'speed', 'slot')):
                    tools.append('get_memory_upgrade_info')

        if any(w in q for w in ('ssd', 'nvme', 'disk', 'drive', 'storage', 'hdd', 'partition', 'mount')):
            topic = 'storage'
            tools.append('get_storage_devices')

        if any(w in q for w in ('gpu', 'graphics', 'vga', 'radeon', 'nvidia', 'intel arc', 'video')):
            topic = 'gpu'
            tools.append('get_pci_and_gpu_info')

        if any(w in q for w in ('cpu', 'processor', 'core', 'cores', 'thread', 'threads', 'ryzen', 'architecture', 'ghz', 'mhz')):
            topic = 'cpu'
            tools.append('get_cpu_info')

        if any(w in q for w in ('wifi', 'wi-fi', 'network', 'ethernet', 'pci')):
            topic = 'network'
            tools.append('get_pci_and_gpu_info')

        if any(w in q for w in ('what laptop', 'laptop model', 'motherboard', 'board', 'bios', 'vendor', 'system model')):
            topic = 'board'
            tools.append('get_system_board_info')

        # Follow-up resolution (e.g., "how fast is it?", "what about slots?", "and the brand?")
        if not tools and self.last_topic:
            if self.last_topic == 'memory' and any(w in q for w in ('speed', 'fast', 'slot', 'type', 'ddr', 'more', 'add')):
                tools.extend(['get_memory_upgrade_info', 'get_memory_summary'])
            elif self.last_topic == 'gpu':
                tools.append('get_pci_and_gpu_info')
            elif self.last_topic == 'storage':
                tools.append('get_storage_devices')
            elif self.last_topic == 'cpu':
                tools.append('get_cpu_info')
            elif self.last_topic == 'board':
                tools.append('get_system_board_info')

        # Deduplicate preserving order
        seen: set[str] = set()
        ordered = []
        for t in tools:
            if t not in seen and t in TOOL_REGISTRY:
                seen.add(t)
                ordered.append(t)
        return ordered, topic

    def _run_tools(self, tool_names: list[str]) -> list[dict[str, Any]]:
        results = []
        for name in tool_names:
            spec = TOOL_REGISTRY[name]
            res = spec.handler(self.executor)
            self.cached_tools[name] = res
            results.append(res)
        return results

    def _synthesize_grounded_answer(
        self,
        question: str,
        tool_results: list[dict[str, Any]],
        topic: str | None,
    ) -> str:
        """Produce a concise, accurate, non-hallucinating answer directly from tool outputs."""
        q = question.lower()
        by_tool = {r['tool']: r for r in tool_results}

        if not tool_results:
            return (
                "I don't know based on the available hardware inspection tools. "
                'I can inspect CPU, RAM/slots, storage (SSD/NVMe), GPU/PCI devices, and motherboard/BIOS info.'
            )

        parts: list[str] = []

        if 'get_memory_upgrade_info' in by_tool or 'get_memory_summary' in by_tool:
            up = by_tool.get('get_memory_upgrade_info')
            summary = by_tool.get('get_memory_summary')
            up_facts = up['facts'] if up else {}
            sum_facts = summary['facts'] if summary else {}

            installed_gb = up_facts.get('installed_total_gb') or sum_facts.get('total_gb')
            slots_used = up_facts.get('slots_used')
            total_slots = up_facts.get('total_slots')
            slots_free = up_facts.get('slots_free')
            max_cap = up_facts.get('max_capacity_gb')
            max_per_slot = up_facts.get('max_per_slot_gb')

            if up and up['status'] == 'ok' and total_slots is not None and max_cap is not None:
                installed_modules = [m for m in up_facts.get('modules', []) if m.get('installed')]
                speed_note = ''
                if installed_modules and installed_modules[0].get('type'):
                    m0 = installed_modules[0]
                    speed_note = f" ({m0['type']}" + (f" @ {m0['speed']}" if m0.get('speed') else '') + ')'

                msg = (
                    f'You have {_format_gb(installed_gb)} in {slots_used} of {total_slots} slots{speed_note}. '
                    f'The board supports up to {_format_gb(max_cap)}'
                )
                if slots_free and slots_free > 0 and max_per_slot is not None:
                    msg += f', so you can add a stick of up to {_format_gb(max_per_slot)}.'
                elif slots_free == 0:
                    msg += ', and all slots are currently occupied (you would need to replace existing sticks).'
                else:
                    msg += '.'
                parts.append(msg)
            elif installed_gb is not None:
                if any(w in q for w in ('add', 'more', 'slot', 'upgrade', 'max', 'support')):
                    parts.append(
                        f'You currently have {_format_gb(installed_gb)} of installed RAM '
                        f'(available: {_format_gb(sum_facts.get("available_gb"))}). '
                        "However, I don't know how many RAM slots are free or the maximum capacity your board supports "
                        'because `dmidecode` requires root privileges (try running with `sudo`).'
                    )
                else:
                    parts.append(
                        f'You have {_format_gb(installed_gb)} of RAM '
                        f'({_format_gb(sum_facts.get("used_gb"))} used, '
                        f'{_format_gb(sum_facts.get("available_gb"))} available).'
                    )
            else:
                parts.append("I don't know how much RAM is installed because memory tools failed or are unavailable.")

        if 'get_storage_devices' in by_tool:
            st = by_tool['get_storage_devices']
            disks = st['facts'].get('disks', [])
            if disks:
                descs = []
                for d in disks:
                    kind = 'NVMe SSD' if d.get('is_nvme') else ('SSD' if d.get('is_ssd') else 'HDD')
                    model = d.get('model') or d.get('name')
                    descs.append(f"{model} (`/dev/{d['name']}`, {_format_gb(d.get('size_gb'))}, {kind})")
                if 'nvme' in q:
                    any_nvme = any(d.get('is_nvme') for d in disks)
                    prefix = 'Yes, your drive is NVMe: ' if any_nvme else 'No, no NVMe drive was detected: '
                    parts.append(prefix + '; '.join(descs) + '.')
                else:
                    parts.append('Detected storage: ' + '; '.join(descs) + '.')
            elif st['facts'].get('nvme_controllers'):
                ctrls = ', '.join(c['device'] for c in st['facts']['nvme_controllers'])
                parts.append(f'`lsblk` was unavailable, but PCIe shows an NVMe controller: {ctrls}.')
            else:
                parts.append("I don't know what storage drives are installed because `lsblk` and fallback probes returned no drives.")

        if 'get_pci_and_gpu_info' in by_tool:
            pci = by_tool['get_pci_and_gpu_info']
            if pci['status'] == 'unavailable':
                parts.append("I don't know the GPU/PCI hardware details because `lspci` is unavailable.")
            else:
                if topic == 'network' or any(w in q for w in ('wifi', 'wi-fi', 'network', 'ethernet')):
                    nets = pci['facts'].get('network_adapters', [])
                    if nets:
                        parts.append('Network adapter(s): ' + '; '.join(f"{n['vendor']} {n['device']}" for n in nets) + '.')
                    else:
                        parts.append('No network/Wi-Fi adapter found in `lspci` output.')
                else:
                    gpus = pci['facts'].get('gpus', [])
                    if gpus:
                        parts.append('GPU(s): ' + '; '.join(f"{g['vendor']} {g['device']}" for g in gpus) + '.')
                    else:
                        parts.append('No GPU controller was found in `lspci` output.')

        if 'get_cpu_info' in by_tool:
            cpu = by_tool['get_cpu_info']
            f = cpu['facts']
            if f.get('model_name') or f.get('logical_cpus'):
                segs = []
                if f.get('model_name'):
                    segs.append(f['model_name'])
                if f.get('physical_cores') and f.get('logical_cpus'):
                    segs.append(f"{f['physical_cores']} cores / {f['logical_cpus']} threads")
                elif f.get('logical_cpus'):
                    segs.append(f"{f['logical_cpus']} logical CPUs")
                if f.get('architecture'):
                    segs.append(f['architecture'])
                if f.get('max_mhz'):
                    segs.append(f"up to {round(f['max_mhz'] / 1000, 2)} GHz")
                parts.append('CPU: ' + ', '.join(segs) + '.')
            else:
                parts.append("I don't know the CPU details because `lscpu` and `/proc/cpuinfo` were unavailable.")

        if 'get_system_board_info' in by_tool:
            bd = by_tool['get_system_board_info']
            f = bd['facts']
            if bd['status'] == 'ok':
                parts.append(
                    f"System: {f.get('board_vendor') or 'Unknown vendor'} "
                    f"{f.get('product_name') or f.get('board_name') or ''} "
                    f"(BIOS {f.get('bios_version') or 'unknown'}).".strip()
                )
            else:
                parts.append("I don't know the motherboard/model info because `/sys/class/dmi/id` is unavailable.")

        return ' '.join(parts)

    def _try_ollama_chat(self, question: str, tool_results: list[dict[str, Any]]) -> str | None:
        """Optional local Ollama synthesis preserving 100% on-device privacy."""
        base_url = os.environ.get('OLLAMA_BASE_URL', 'http://127.0.0.1:11434').rstrip('/')
        model = os.environ.get('OLLAMA_MODEL', 'llama3.2')
        facts_json = json.dumps(tool_results, indent=2)
        try:
            resp = requests.post(
                f'{base_url}/api/chat',
                json={
                    'model': model,
                    'messages': [
                        {'role': 'system', 'content': SYSTEM_PROMPT},
                        *self.history[-6:],
                        {
                            'role': 'user',
                            'content': f'Question: {question}\n\nVerified Tool Outputs:\n{facts_json}',
                        },
                    ],
                    'stream': False,
                },
                timeout=12,
            )
            resp.raise_for_status()
            text = resp.json().get('message', {}).get('content', '').strip()
            return text or None
        except Exception:
            return None

    def _try_cloud_chat(self, question: str, tool_results: list[dict[str, Any]]) -> tuple[str | None, str]:
        """Optional OpenAI/Gemini synthesis with serial/UUID redaction."""
        facts_json = json.dumps(tool_results, indent=2)
        if self.redact_for_cloud:
            facts_json = redact_sensitive_fields(facts_json)

        if self.provider == 'openai' and os.environ.get('OPENAI_API_KEY'):
            model = os.environ.get('OPENAI_MODEL', 'gpt-4o-mini')
            try:
                resp = requests.post(
                    'https://api.openai.com/v1/chat/completions',
                    headers={
                        'Authorization': f"Bearer {os.environ['OPENAI_API_KEY']}",
                        'Content-Type': 'application/json',
                    },
                    json={
                        'model': model,
                        'messages': [
                            {'role': 'system', 'content': SYSTEM_PROMPT},
                            *self.history[-6:],
                            {'role': 'user', 'content': f'Question: {question}\n\nTool Outputs:\n{facts_json}'},
                        ],
                        'temperature': 0.1,
                    },
                    timeout=15,
                )
                resp.raise_for_status()
                return resp.json()['choices'][0]['message']['content'].strip(), f'openai:{model}'
            except Exception:
                return None, 'local-grounded'

        if self.provider == 'gemini' and os.environ.get('GEMINI_API_KEY'):
            model = os.environ.get('GEMINI_MODEL', 'gemini-2.0-flash')
            url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={os.environ["GEMINI_API_KEY"]}'
            try:
                resp = requests.post(
                    url,
                    json={
                        'contents': [
                            {
                                'parts': [
                                    {
                                        'text': f'{SYSTEM_PROMPT}\n\nHistory: {self.history[-4:]}\n\nQuestion: {question}\n\nTool Outputs:\n{facts_json}'
                                    }
                                ]
                            }
                        ],
                        'generationConfig': {'temperature': 0.1},
                    },
                    timeout=15,
                )
                resp.raise_for_status()
                return resp.json()['candidates'][0]['content']['parts'][0]['text'].strip(), f'gemini:{model}'
            except Exception:
                return None, 'local-grounded'

        return None, 'local-grounded'

    def ask(self, question: str) -> AssistantReply:
        """Process a user question using tool calling, grounded synthesis, and follow-up memory."""
        tool_names, new_topic = self._plan_tools_for_question(question)
        if new_topic:
            self.last_topic = new_topic

        tool_results = self._run_tools(tool_names)

        answer = None
        provider_used = 'local-grounded'
        left_machine = False

        if self.provider == 'ollama':
            answer = self._try_ollama_chat(question, tool_results)
            if answer:
                provider_used = f"ollama:{os.environ.get('OLLAMA_MODEL', 'llama3.2')}"
        elif self.provider in ('openai', 'gemini'):
            answer, used = self._try_cloud_chat(question, tool_results)
            if answer:
                provider_used = used
                left_machine = True

        if not answer:
            answer = self._synthesize_grounded_answer(question, tool_results, new_topic)

        self.history.append({'role': 'user', 'content': question})
        self.history.append({'role': 'assistant', 'content': answer})

        return AssistantReply(
            answer=answer,
            tools_called=tool_names,
            tool_results=tool_results,
            provider_used=provider_used,
            left_machine=left_machine,
        )
