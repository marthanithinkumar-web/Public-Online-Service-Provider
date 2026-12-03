"""Summarize anonymous POSP AI events from a Render log export or stdin."""
import argparse
from collections import Counter
from datetime import date
import json
import re
import sys

PREFIX = 'POSP_AI_USAGE_V1 '
PROVIDERS = {'groq', 'gemini', 'cloudflare', 'openrouter'}


def parse_event(line):
    line = line.strip()
    if line.startswith('{'):
        try:
            envelope = json.loads(line)
        except ValueError:
            return None
        line = envelope.get('message')
    if not isinstance(line, str) or not line.startswith(PREFIX):
        return None
    try:
        event = json.loads(line[len(PREFIX):])
        if not isinstance(event, dict) or not re.fullmatch('[0-9a-f]{32}', str(event.get('id'))):
            return None
        if event['role'] not in ('admin', 'client') or date.fromisoformat(event['day']).isoformat() != event['day']:
            return None
        if event['kind'] == 'cache':
            return event if 'provider' not in event else None
        if event.get('provider') not in PROVIDERS:
            return None
        if event['kind'] == 'reserved':
            return event
        if event['kind'] != 'completed' or event['outcome'] not in ('ok', 'failed', 'interrupted'):
            return None
        for field in ('tokens', 'latency_ms'):
            value = event[field]
            if value is not None and (type(value) is not int or value < 0):
                return None
        return event
    except (KeyError, ValueError, TypeError):
        return None


def summarize(lines):
    seen = set()
    attempts = set()
    completed = set()
    groups = {}
    cache_hits = Counter()
    for line in lines:
        event = parse_event(line)
        if event is None:
            continue
        day, role, kind = event['day'], event['role'], event['kind']
        key = (day, role, event.get('provider'), event['id'])
        if (key, kind) in seen:
            continue
        seen.add((key, kind))
        if kind == 'cache':
            cache_hits[day, role] += 1
            continue
        group = groups.setdefault(key[:3], Counter())
        if key not in attempts:
            attempts.add(key)
            group['attempts_observed'] += 1
        if kind == 'completed':
            completed.add(key)
            group[event['outcome']] += 1
            if event['tokens'] is not None:
                group['reported_tokens'] += event['tokens']
                group['usage_reports'] += 1
            if event['latency_ms'] is not None:
                group['timed_completions'] += 1
                group['elapsed_ms_sum'] += event['latency_ms']
    for key in attempts - completed:
        groups[key[:3]]['no_completion_observed'] += 1
    return {'providers': [dict(day=day, role=role, provider=name, **counts)
                          for (day, role, name), counts in sorted(groups.items())],
            'cache_hits': [dict(day=day, role=role, hits=count)
                           for (day, role), count in sorted(cache_hits.items())]}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', nargs='?', type=argparse.FileType('r', encoding='utf-8'), default=sys.stdin)
    print(json.dumps(summarize(parser.parse_args().log), indent=2))
