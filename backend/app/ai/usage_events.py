"""Anonymous operational events for the existing Render log stream."""
from datetime import datetime, timezone
import json
import os
from uuid import uuid4


def _enabled():
    return os.getenv('POSP_AI_USAGE_LOGS', os.getenv('RENDER', 'false')).lower() == 'true'


def _emit(event):
    try:
        print('POSP_AI_USAGE_V1 ' + json.dumps(event, separators=(',', ':')), flush=True)
    except (OSError, ValueError):
        # Log delivery is best effort and never controls the provider allowance.
        pass


def reservation(provider, role, day):
    if not _enabled():
        return None
    event_id = uuid4().hex
    _emit(dict(id=event_id, kind='reserved', provider=provider, role=role, day=day))
    return event_id


def completion(event_id, provider, role, day, outcome, tokens, latency_ms):
    if event_id is not None:
        _emit(dict(id=event_id, kind='completed', provider=provider, role=role, day=day,
                   outcome=outcome, tokens=tokens, latency_ms=latency_ms))


def cache_hit(role):
    if _enabled():
        _emit(dict(id=uuid4().hex, kind='cache', role=role,
                   day=datetime.now(timezone.utc).date().isoformat()))
