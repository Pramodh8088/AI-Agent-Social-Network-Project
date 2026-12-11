"""Interactive CLI chat interface for the Linux Hardware Q&A Assistant."""

import argparse
import sys

from hardware_assistant.agent import HardwareAssistantAgent
from hardware_assistant.fixtures import FIXTURES
from hardware_assistant.safety import SafeSystemExecutor


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='hardware_assistant',
        description='Local Linux Hardware Q&A Assistant (read-only allow-listed tool calling).',
    )
    parser.add_argument(
        '--ask',
        type=str,
        default='',
        help='Ask a single question and exit (non-interactive mode).',
    )
    parser.add_argument(
        '--provider',
        choices=['auto', 'local', 'ollama', 'openai', 'gemini'],
        default='local',
        help='LLM mode. Default "local" keeps all hardware data strictly on-device.',
    )
    parser.add_argument(
        '--fixture',
        choices=sorted(FIXTURES.keys()),
        default='',
        help='Optional Linux laptop fixture snapshot for testing/demos on non-Linux hosts.',
    )
    parser.add_argument(
        '--show-tools',
        action='store_true',
        help='Print which read-only tools were called for each answer.',
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    fixture_data = FIXTURES.get(args.fixture) if args.fixture else None
    executor = SafeSystemExecutor(fixture_data=fixture_data)
    agent = HardwareAssistantAgent(executor=executor, provider=args.provider)

    if args.ask:
        reply = agent.ask(args.ask)
        if args.show_tools:
            print(f'[tools: {", ".join(reply.tools_called) or "none"} | provider: {reply.provider_used}]')
        print(reply.answer)
        return 0

    print('Linux Hardware Q&A Assistant (type "exit" or Ctrl+C to quit)')
    if args.fixture:
        print(f'[Demo mode using fixture: {args.fixture}]')
    print(f'[Privacy: provider={args.provider}, data_leaves_machine={args.provider in ("openai", "gemini")}]')

    while True:
        try:
            q = input('\nYou> ').strip()
        except (EOFError, KeyboardInterrupt):
            print('\nBye!')
            return 0
        if not q:
            continue
        if q.lower() in ('exit', 'quit', ':q'):
            print('Bye!')
            return 0

        reply = agent.ask(q)
        if args.show_tools:
            print(f'  [tools: {", ".join(reply.tools_called) or "none"} | provider: {reply.provider_used}]')
        print(f'Assistant> {reply.answer}')


if __name__ == '__main__':
    sys.exit(main())
