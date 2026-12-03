import pytest

from app.ai import free_router as router
from app.ai.providers.errors import ProviderError


@pytest.fixture
def provider(monkeypatch):
    calls = []
    for key, value in (('_counts', router.Counter()), ('_cache', {}), ('_cooldown', {}),
                       ('_events', router.deque(maxlen=32)), ('_inflight', set())):
        monkeypatch.setattr(router, key, value)
    monkeypatch.setenv('POSP_CLIENT_AI_PRIORITY', 'groq')
    monkeypatch.setattr(router.FreeTransport, 'eligible', lambda self: True)

    def reply(self, role, prompt):
        self.reported_tokens = 12
        calls.append(prompt)
        return 'Fixture answer'

    monkeypatch.setattr(router.FreeTransport, 'synthetic_reply', reply)
    return calls


def test_benchmark_and_faq_share_daily_budget(provider, monkeypatch):
    monkeypatch.setattr(router, '_DAILY_LIMIT', 2)
    assert router.public_faq('what is posp', 'client') == 'Fixture answer'
    assert router.public_faq('what is posp', 'client') == 'Fixture answer'
    assert router.benchmark_reply('groq', 'admin', 'Hindi') == 'Fixture answer'
    with pytest.raises(ProviderError):
        router.benchmark_reply('groq', 'admin', 'Telugu')
    assert router.public_faq('what should i avoid sharing', 'client') == router._LOCAL['privacy', 'English']
    status = router.routing_status()
    assert status['providers']['groq']['reported_tokens'] == 24
    assert status['providers']['groq']['attempts_without_usage'] == 0
    assert len(provider) == 2
    assert status['counts']['cache_hits'] == 1
    assert status['providers']['groq']['remaining_requests'] == 0


def test_benchmark_failure_opens_faq_cooldown(provider, monkeypatch):
    def fail(self, role, prompt):
        raise ValueError('sensitive fixture')

    monkeypatch.setattr(router.FreeTransport, 'synthetic_reply', fail)
    with pytest.raises(ProviderError) as error:
        router.benchmark_reply('groq', 'admin', 'English')
    assert 'sensitive fixture' not in str(error.value)
    assert router.public_faq('what is posp', 'client') == router._LOCAL['help', 'English']
    status = router.routing_status()
    assert status['providers']['groq']['failures'] == 1
    assert status['providers']['groq']['attempts_without_usage'] == 1
    assert status['counts']['groq'] == 1
    assert status['events'] == [{'provider': 'groq', 'result': 'fallback'}]


@pytest.mark.parametrize('question,word', [('What is POSP?', 'POSP'),
                                          ('मुझे चैट में क्या साझा नहीं करना चाहिए?', 'ओटीपी'),
                                          ('చాట్‌లో ఏమి పంచుకోకూడదు?', 'ఓటీపీ')])
def test_local_faq_needs_no_user_or_catalog_lookup(monkeypatch, question, word):
    from app.routes.ai_operations import generate_client_reply

    monkeypatch.setenv('POSP_CLIENT_AI_ENABLED', 'true')
    monkeypatch.setenv('POSP_AI_PROVIDER', 'builtin')
    monkeypatch.setenv('POSP_CLIENT_AI_PRIORITY', '')
    monkeypatch.setattr(router, '_cache', {})
    answer, handoff, error = generate_client_reply(None, question)
    assert word in answer
    assert not handoff and error is None


def test_stream_uses_only_visible_tokens_and_shares_budget(provider, monkeypatch):
    from unittest.mock import MagicMock
    monkeypatch.setattr(router, '_DAILY_LIMIT', 1)
    response = MagicMock()
    response.__enter__.return_value = response
    response.status_code = 200
    response.iter_content.return_value = [
        b'data: {"choices":[{"delta":{"reasoning":"hidden"}}]}\n\nda',
        b'ta: {"choices":[{"delta":{"content":"73 INR"},"finish_reason":"stop"}],"usage":{"total_tokens":9}}\n\ndata: [DONE]\n\n']
    def post(url, **kwargs):
        assert kwargs['json']['model'] == 'openai/gpt-oss-120b'
        assert kwargs['stream'] and not kwargs['allow_redirects']
        return response
    monkeypatch.setattr('app.ai.free_transport.requests.post', post)
    assert list(router.stream_benchmark('admin', 'Telugu')) == ['73 INR']
    assert router.public_faq('what is posp', 'client') == router._LOCAL['help', 'English']
    assert router.routing_status()['providers']['groq']['reported_tokens'] == 9


def test_stream_rejects_untrusted_input_and_reports_disabled(client, monkeypatch):
    from app.routes import ai_operations
    path = '/api/admin/ai/support-check/stream'
    assert client.post(path, json={}).status_code == 401
    monkeypatch.setattr(ai_operations, '_require_admin', lambda: True)
    assert client.post(path, json={'message':'fixture'}).status_code == 400
    monkeypatch.setattr(router.FreeTransport, 'eligible', lambda self: False)
    response = client.post(path, json={}, buffered=True)
    assert response.mimetype == 'application/x-ndjson'
    assert b'Free-tier account is unverified.' in response.data
    assert b'"done":true' not in response.data


def test_global_disable_prevents_benchmark_traffic(monkeypatch):
    monkeypatch.setenv('GROQ_API_KEY', 'fixture')
    monkeypatch.setenv('POSP_GROQ_FREE_ONLY_VERIFIED', 'true')
    monkeypatch.setenv('POSP_AI_ENABLED', 'false')
    assert not router.FreeTransport('groq').eligible()

@pytest.mark.parametrize('language,label', [('English','assistance fee'), ('Hindi','शुल्क'), ('Telugu','రుసుము')])
def test_local_comparison_uses_only_catalog_fixture(client, monkeypatch, language, label):
    from app.routes import ai_operations
    monkeypatch.setattr(ai_operations, '_require_admin', lambda: True)
    def forbidden(*args):
        raise AssertionError('Local evaluation must not call a provider')
    monkeypatch.setattr(ai_operations, 'benchmark_result', forbidden)
    response = client.post('/api/admin/ai/support-check', json={'benchmark_provider':'builtin','language':language})
    assert response.status_code == 200
    data = response.get_json()
    assert data['model'] == 'posp-knowledge' and data['elapsed_ms'] >= 0
    assert label in data['answer'] and '₹73' in data['answer']


def test_revoked_provider_answer_is_not_reused_from_cache(provider, monkeypatch):
    assert router.public_faq('what is posp', 'client') == 'Fixture answer'
    monkeypatch.setattr(router.FreeTransport, 'eligible', lambda self: self.name == 'gemini')
    assert router.public_faq('what is posp', 'client') == router._LOCAL['help', 'English']
    assert len(provider) == 1


def test_fleet_report_combines_anonymous_logs_without_double_counting(provider, monkeypatch, capsys):
    import json
    from pathlib import Path
    import runpy
    from app.ai import usage_events

    monkeypatch.setenv('POSP_AI_USAGE_LOGS', 'true')
    question = 'what is posp'
    assert router.public_faq(question, 'client') == 'Fixture answer'
    assert router.public_faq(question, 'client') == 'Fixture answer'
    first_worker = capsys.readouterr().out.splitlines()
    assert len(first_worker) == 3
    assert all(question not in line and 'Fixture answer' not in line for line in first_worker)
    day = json.loads(first_worker[0].split(' ', 1)[1])['day']
    # Simulate an interrupted worker, a failed response, and a missing completion.
    usage_events.reservation('groq', 'admin', day)
    failed = usage_events.reservation('groq', 'admin', day)
    usage_events.completion(failed, 'groq', 'admin', day, 'failed', None, None)
    stopped = usage_events.reservation('groq', 'admin', day)
    usage_events.completion(stopped, 'groq', 'admin', day, 'interrupted', None, None)
    second_worker = capsys.readouterr().out.splitlines()
    report = runpy.run_path(str(Path(__file__).resolve().parents[2] / 'scripts' / 'report_ai_usage.py'))
    lines = list(reversed(second_worker)) + [json.dumps({'message': line}) for line in first_worker]
    output = report['summarize'](lines + lines + ['unrelated log', 'POSP_AI_USAGE_V1 {bad'])
    admin, client = output['providers']
    assert admin['attempts_observed'] == 3
    assert admin['failed'] == admin['interrupted'] == admin['no_completion_observed'] == 1
    assert client['ok'] == client['attempts_observed'] == client['timed_completions'] == 1
    assert client['reported_tokens'] == 12 and client['usage_reports'] == 1
    assert output['cache_hits'] == [{'day': day, 'role': 'client', 'hits': 1}]


@pytest.mark.parametrize(('language', 'label'), [('Hindi', 'शुल्क'), ('Telugu', 'రుసుము'), ('English', 'assistance fee')])
def test_local_stream_matches_local_fee_benchmark(client, monkeypatch, language, label):
    import json
    from app.routes import ai_operations
    monkeypatch.setattr(ai_operations, '_require_admin', lambda: True)
    def forbidden(*args):
        pytest.fail('External inference attempted during local benchmark')
    monkeypatch.setattr(router, 'stream_benchmark', forbidden)
    payload = {'provider': 'builtin', 'language': language}
    response = client.post('/api/admin/ai/support-check/stream', json=payload)
    events = [json.loads(line) for line in response.data.splitlines()]
    assert events[-1] == {'done': True}
    assert label in events[0]['text'] and '₹73' in events[0]['text']


def test_multilingual_faq_aliases_still_require_the_whole_public_question():
    assert router.faq_topic('  पीओएसपी   क्या है？ ') == ('help', 'Hindi')
    assert router.faq_topic(' POSP అంటే ఏంటి!') == ('help', 'Telugu')
    assert router.faq_topic('पीओएसपी क्या है मेरा खाता') is None


@pytest.mark.parametrize(('question', 'expected'), [('POSP क्या है?', 'आवेदन'), ('POSP అంటే ఏమిటి?', 'దరఖాస్తు')])
def test_wrong_script_faq_fails_over_and_caches_only_accepted_answer(provider, monkeypatch, question, expected):
    calls = []
    def reply(adapter, role, prompt):
        calls.append(adapter.name)
        return 'POSP helps with applications.' if adapter.name == 'groq' else expected
    monkeypatch.setenv('POSP_CLIENT_AI_PRIORITY', 'groq,gemini')
    monkeypatch.setattr(router.FreeTransport, 'synthetic_reply', reply)
    assert router.public_faq(question, 'client') == expected
    assert router.public_faq(question, 'client') == expected
    assert calls == ['groq', 'gemini']


def test_telugu_stream_withholds_wrong_script_and_preserves_valid_prefix(provider, monkeypatch):
    topic = ('help', 'Telugu')
    monkeypatch.setattr(router.FreeTransport, 'stream_prompt', lambda *args: iter(['POSP ', '123']))
    assert list(router.stream_client_faq(topic)) == [{'answer': router._LOCAL[topic]}]
    monkeypatch.setattr(router.FreeTransport, 'stream_prompt', lambda *args: iter(['POSP ', 'సహాయం', '.']))
    events = list(router.stream_client_faq(topic))
    assert events == [{'text': 'POSP సహాయం'}, {'text': '.'}, {'answer': 'POSP సహాయం.'}]
