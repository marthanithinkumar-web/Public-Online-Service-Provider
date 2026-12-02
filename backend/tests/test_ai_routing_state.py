from concurrent.futures import ProcessPoolExecutor
import json
import os

import pytest

from app.ai import routing_state as state
from app.ai.providers.errors import ProviderError


def _try_reservation(directory):
    os.environ['POSP_AI_STATE_DIR'] = directory
    try:
        state.reserve('groq', 'client', 4)
        return True
    except ProviderError:
        return False


def test_workers_share_one_daily_cap(tmp_path, monkeypatch):
    directory = str(tmp_path / 'quota')
    monkeypatch.setenv('POSP_AI_STATE_DIR', directory)
    with ProcessPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(_try_reservation, [directory] * 16)) == 4
    assert state.snapshot()['attempts'] == {'groq': 4}


def test_settings_apply_to_benchmarks_and_faqs(monkeypatch):
    from app.ai import free_router as router
    monkeypatch.setattr(router.FreeTransport, 'eligible', lambda self: True)
    state.set_order('client', [])
    assert router.public_faq('what is posp', 'client') == router._LOCAL['help', 'English']
    with pytest.raises(ProviderError):
        router.benchmark_reply('groq', 'client', 'English')
    state.set_order('admin', [])
    with pytest.raises(ProviderError):
        list(router.stream_benchmark('admin', 'English'))
    assert state.snapshot()['attempts'] == {}


def test_corrupt_state_falls_back_without_inference(monkeypatch):
    from app.ai import free_router as router
    monkeypatch.setattr(router.FreeTransport, 'eligible', lambda self: True)
    (state._directory() / 'routing.json').write_text('{')
    assert router.public_faq('what is posp', 'client') == router._LOCAL['help', 'English']
    assert router.routing_status()['shared'] is None


def test_role_controls_require_admin_and_reject_invalid_input(client, monkeypatch):
    from app.routes import ai_operations
    path = '/api/admin/ai/routing/admin'
    assert client.put(path, json={'order': []}).status_code == 401
    monkeypatch.setattr(ai_operations, '_require_admin', lambda: True)
    for order in (['groq', 'groq'], ['paid'], 'groq', [None]):
        assert client.put(path, json={'order': order}).status_code == 400
    assert client.put(path, json={'order': ['gemini', 'groq']}).status_code == 200
    assert state.snapshot()['orders']['admin'] == ['gemini', 'groq']

def test_model_selection_rejects_unlisted_and_uses_reserved_model(monkeypatch):
    from app.ai import free_router as router
    state.set_order('client', ['groq'], {'groq':'openai/gpt-oss-120b'})
    with pytest.raises(ValueError):
        state.set_order('client', ['groq'], {'groq':'paid-model'})
    assert state.snapshot()['models']['client']['groq'] == 'openai/gpt-oss-120b'
    monkeypatch.setattr(router.FreeTransport, 'eligible', lambda self: True)
    monkeypatch.setattr(router.FreeTransport, 'synthetic_reply', lambda self, role, prompt: self.reserved_model)
    assert router.benchmark_reply('groq', 'client', 'English') == 'openai/gpt-oss-120b'

def _record_worker_failure(directory):
    os.environ['POSP_AI_STATE_DIR'] = directory
    _, day = state.reserve('groq', 'admin', 25)
    state.record_outcome('groq', day, 11, True)


def test_worker_failure_shares_usage_and_blocks_next_worker(tmp_path, monkeypatch):
    directory = str(tmp_path / 'metrics')
    monkeypatch.setenv('POSP_AI_STATE_DIR', directory)
    with ProcessPoolExecutor(max_workers=1) as pool:
        pool.submit(_record_worker_failure, directory).result()
    with pytest.raises(ProviderError):
        state.reserve('groq', 'client', 25)
    snapshot = state.snapshot()
    assert snapshot['attempts']['groq'] == snapshot['failures']['groq'] == snapshot['reported']['groq'] == 1
    assert snapshot['tokens']['groq'] == 11
    assert snapshot['cooling_down']['groq']
    monkeypatch.setattr(state, 'time', lambda: 9999999999)
    state.reserve('groq', 'client', 25)


def test_previous_day_outcome_cannot_inflate_today_totals():
    state.record_outcome('groq', '2001-01-01', 99, True)
    snapshot = state.snapshot()
    assert snapshot['cooling_down']['groq']
    assert snapshot['tokens'] == snapshot['failures'] == snapshot['reported'] == {}


def _record_worker_activity(directory):
    os.environ['POSP_AI_STATE_DIR'] = directory
    _, day = state.reserve('groq', 'client', 25)
    state.record_outcome('groq', day, 8, False, latency_ms=17)
    state.record_cache_hit()


def test_admin_sees_another_workers_cache_hits_and_recent_attempts(tmp_path, monkeypatch):
    from app.ai import free_router as router
    directory = str(tmp_path / 'activity')
    monkeypatch.setenv('POSP_AI_STATE_DIR', directory)
    with ProcessPoolExecutor(max_workers=1) as pool:
        pool.submit(_record_worker_activity, directory).result()
    status = router.routing_status()
    assert status['counts']['cache_hits'] == 1
    assert status['events'] == [{'provider': 'groq', 'result': 'ok', 'latency_ms': 17}]


def test_history_keeps_latest_32_outcomes():
    for elapsed in range(34):
        state.record_outcome('groq', '2001-01-01', None, False, latency_ms=elapsed)
    assert [event['latency_ms'] for event in state.snapshot()['events']] == list(range(2, 34))


def _request_fixture_faq(directory, question):
    from unittest.mock import patch
    from app.ai import free_router as router
    os.environ['POSP_AI_STATE_DIR'] = directory
    with patch.object(router.FreeTransport, 'eligible', return_value=True), \
            patch.object(router.FreeTransport, 'synthetic_reply', return_value='provider fixture'):
        return router.public_faq(question, 'client')


def test_inflight_faq_claim_prevents_duplicate_requests_across_workers(tmp_path, monkeypatch):
    from app.ai import free_router as router
    directory = str(tmp_path / 'claims')
    monkeypatch.setenv('POSP_AI_STATE_DIR', directory)
    monkeypatch.setenv('POSP_CLIENT_AI_PRIORITY', 'groq')
    with ProcessPoolExecutor(max_workers=1) as pool:
        with state.claim_faq('client', 'help', 'English') as claimed:
            assert claimed
            duplicate = pool.submit(_request_fixture_faq, directory, 'what is posp').result()
            assert duplicate == router._LOCAL['help', 'English']
            assert state.snapshot()['attempts'] == {}
            assert pool.submit(_request_fixture_faq, directory, 'what should i avoid sharing').result() == 'provider fixture'
        assert pool.submit(_request_fixture_faq, directory, 'what is posp').result() == 'provider fixture'
    assert state.snapshot()['attempts'] == {'groq': 2}


def test_retired_cloudflare_pin_disables_only_that_role_until_reenabled():
    state.set_order('client', ['cloudflare', 'groq'])
    path = state._directory() / 'routing.json'
    previous = json.loads(path.read_text())
    previous['models'] = {'client': {'cloudflare': '@cf/meta/llama-3.1-8b-instruct'}}
    path.write_text(json.dumps(previous))
    assert state.snapshot()['orders']['client'] == ['groq']
    with pytest.raises(ProviderError):
        state.reserve('cloudflare', 'client', 25)
    state.set_order('client', ['cloudflare'], {'cloudflare': '@cf/meta/llama-3.1-8b-instruct-fp8'})
    assert state.reserve('cloudflare', 'client', 25)[0] == '@cf/meta/llama-3.1-8b-instruct-fp8'
