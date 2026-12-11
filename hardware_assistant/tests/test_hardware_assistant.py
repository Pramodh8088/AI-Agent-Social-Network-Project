import unittest
from unittest.mock import patch

from hardware_assistant.agent import HardwareAssistantAgent
from hardware_assistant.fixtures import FIXTURES
from hardware_assistant.safety import (
    SafeSystemExecutor,
    SecurityViolationError,
    redact_sensitive_fields,
    validate_sys_proc_path,
)


class SafetyTests(unittest.TestCase):
    def test_rejects_unlisted_commands(self):
        executor = SafeSystemExecutor()
        with self.assertRaises(SecurityViolationError):
            executor.run_command('rm -rf /')
        with self.assertRaises(SecurityViolationError):
            executor.run_command('bash')

    def test_rejects_disallowed_or_traversal_paths(self):
        with self.assertRaises(SecurityViolationError):
            validate_sys_proc_path('/etc/passwd')
        with self.assertRaises(SecurityViolationError):
            validate_sys_proc_path('/proc/1/environ')
        with self.assertRaises(SecurityViolationError):
            validate_sys_proc_path('/proc/../etc/shadow')

        # Valid read-only paths pass
        self.assertEqual(validate_sys_proc_path('/proc/meminfo'), '/proc/meminfo')
        self.assertEqual(
            validate_sys_proc_path('/sys/class/dmi/id/product_name'),
            '/sys/class/dmi/id/product_name',
        )

    def test_subprocess_always_uses_shell_false(self):
        executor = SafeSystemExecutor()
        with patch('hardware_assistant.safety.subprocess.run') as mock_run:
            mock_run.return_value.returncode = 0
            mock_run.return_value.stdout = 'Mem: 1000 500 500 0 0 500'
            mock_run.return_value.stderr = ''
            executor.run_command('free_bytes')
            mock_run.assert_called_once()
            _, kwargs = mock_run.call_args
            self.assertIs(kwargs.get('shell'), False)

    def test_redacts_serial_numbers_and_uuids(self):
        raw = 'Serial Number: SN-998877\nUUID: 123e4567-e89b-12d3-a456-426614174000'
        redacted = redact_sensitive_fields(raw)
        self.assertNotIn('SN-998877', redacted)
        self.assertNotIn('123e4567-e89b-12d3-a456-426614174000', redacted)
        self.assertIn('[REDACTED]', redacted)


class HardwareAssistantAgentTests(unittest.TestCase):
    def test_ram_upgrade_example_from_pdf(self):
        agent = HardwareAssistantAgent(executor=SafeSystemExecutor(FIXTURES['sample_laptop']))
        reply = agent.ask('Can I add more RAM, and how much?')
        self.assertIn('16 GB', reply.answer)
        self.assertIn('1 of 2 slots', reply.answer)
        self.assertIn('64 GB', reply.answer)
        self.assertIn('32 GB', reply.answer)
        self.assertFalse(reply.left_machine)

    def test_nvme_ssd_check(self):
        agent = HardwareAssistantAgent(executor=SafeSystemExecutor(FIXTURES['sample_laptop']))
        reply = agent.ask('Is my SSD NVMe?')
        self.assertIn('NVMe', reply.answer)
        self.assertIn('Samsung SSD 980 PRO 1TB', reply.answer)
        self.assertIn('get_storage_devices', reply.tools_called)

    def test_permission_denied_avoids_hallucination(self):
        agent = HardwareAssistantAgent(executor=SafeSystemExecutor(FIXTURES['no_root_laptop']))
        reply = agent.ask('Can I add more RAM, and how much?')
        self.assertIn('16 GB', reply.answer)
        self.assertIn("don't know", reply.answer.lower())
        self.assertIn('dmidecode', reply.answer.lower())
        self.assertNotIn('64 GB', reply.answer)

    def test_unknown_question_says_i_dont_know(self):
        agent = HardwareAssistantAgent(executor=SafeSystemExecutor(FIXTURES['sample_laptop']))
        reply = agent.ask('What color is my laptop chassis?')
        self.assertIn("don't know", reply.answer.lower())
        self.assertEqual(reply.tools_called, [])

    def test_multi_turn_followups(self):
        agent = HardwareAssistantAgent(executor=SafeSystemExecutor(FIXTURES['sample_laptop']))
        r1 = agent.ask('How much RAM do I have?')
        self.assertIn('16 GB', r1.answer)

        # Follow-up relying on memory topic context
        r2 = agent.ask('How fast is it and can I add more?')
        self.assertIn('5600 MT/s', r2.answer)
        self.assertIn('32 GB', r2.answer)

        # Follow-up switching to GPU
        r3 = agent.ask('and what about the GPU?')
        self.assertIn('Radeon 780M', r3.answer)
        self.assertIn('get_pci_and_gpu_info', r3.tools_called)

    def test_portability_fallbacks_when_lscpu_and_free_missing(self):
        minimal_fixture = {
            '/proc/cpuinfo': FIXTURES['sample_laptop']['/proc/cpuinfo'],
            '/proc/meminfo': FIXTURES['sample_laptop']['/proc/meminfo'],
        }
        agent = HardwareAssistantAgent(executor=SafeSystemExecutor(minimal_fixture))
        cpu_reply = agent.ask('What CPU do I have?')
        self.assertIn('Ryzen 7 7840U', cpu_reply.answer)
        self.assertEqual(cpu_reply.tool_results[0]['source'], '/proc/cpuinfo')

        mem_reply = agent.ask('How much RAM do I have?')
        self.assertIn('16 GB', mem_reply.answer)
        self.assertEqual(mem_reply.tool_results[0]['source'], '/proc/meminfo')


if __name__ == '__main__':
    unittest.main()
