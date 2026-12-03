"""Route public, fixed FAQ prompts only. Customer and admin input stays on POSP."""
from contextlib import contextmanager
from collections import Counter, deque
from datetime import datetime, timezone
from threading import Lock
from time import monotonic
from unicodedata import normalize

from . import routing_state, usage_events
from .free_transport import FreeTransport, KEYS
from .providers.errors import ProviderError

_lock = Lock()
_cache = {}
_inflight = set()
_cooldown = {}
_counts = Counter()
_events = deque(maxlen=32)
_day = None
_DAILY_LIMIT = 25
_ORDER = routing_state.PROVIDERS
_TOPICS = {
    'help': 'Explain that POSP helps with applications and that users can contact the service team.',
    'privacy': 'Explain that users should never share passwords, OTPs or card numbers in support chat.',
}
_QUESTIONS = {
    'what is posp': ('help', 'English'), 'posp क्या है': ('help', 'Hindi'),
    'posp అంటే ఏమిటి': ('help', 'Telugu'),
    'मुझे चैट में क्या साझा नहीं करना चाहिए': ('privacy', 'Hindi'),
    'చాట్‌లో ఏమి పంచుకోకూడదు': ('privacy', 'Telugu'),
    'पीओएसपी क्या है': ('help', 'Hindi'), 'पीओएसपी क्या करता है': ('help', 'Hindi'),
    'పీఓఎస్పీ అంటే ఏమిటి': ('help', 'Telugu'), 'posp అంటే ఏంటి': ('help', 'Telugu'),
    'चैट में क्या साझा नहीं करना चाहिए': ('privacy', 'Hindi'),
    'చాట్ లో ఏమి పంచుకోకూడదు': ('privacy', 'Telugu'),
    'what should i avoid sharing': ('privacy', 'English'),
}
_LOCAL = {
    ('help', 'English'): 'POSP helps you apply for services. The service team can help with your request.',
    ('help', 'Hindi'): 'POSP सेवाओं के लिए आवेदन करने में सहायता करता है। सेवा टीम आपकी मदद कर सकती है।',
    ('help', 'Telugu'): 'సేవలకు దరఖాస్తు చేసుకోవడానికి POSP సహాయం చేస్తుంది. సేవా బృందాన్ని సంప్రదించవచ్చు.',
    ('privacy', 'Hindi'): 'चैट में पासवर्ड, ओटीपी या कार्ड नंबर साझा न करें।',
    ('privacy', 'Telugu'): 'చాట్‌లో పాస్‌వర్డ్‌లు, ఓటీపీలు లేదా కార్డు నంబర్లు పంచుకోకండి.',
    ('privacy', 'English'): 'Keep passwords, OTPs, and card numbers out of support chat.',
}


def _roll_day():
    global _day
    today = datetime.now(timezone.utc).date()
    if _day != today:
        _counts.clear()
        _day = today


@contextmanager
def _reserved_attempt(name, role):
    adapter = FreeTransport(name)
    if not adapter.eligible():
        raise ProviderError('disabled', 'Free-tier account is unverified.')
    with _lock:
        _roll_day()
        if _cooldown.get(name, 0) > monotonic() or _counts[name] >= _DAILY_LIMIT:
            raise ProviderError('rate_limited', 'Free-provider request budget or cooldown is active.')
        adapter.reserved_model, shared_day = routing_state.reserve(name, role, _DAILY_LIMIT)
        _counts[name] += 1
        reserved_day = _day
    event_id = usage_events.reservation(name, role, shared_day)
    start = monotonic()
    failed = False
    latency_ms = None
    try:
        yield adapter
        latency_ms = round((monotonic() - start) * 1000)
    except Exception as exc:
        failed = True
        with _lock:
            _counts[name + '_failures'] += 1
            _cooldown[name] = monotonic() + 120
            _events.append({'provider': name, 'result': 'fallback'})
        if isinstance(exc, ProviderError):
            raise
        raise ProviderError('unavailable', 'Free provider is unavailable.') from None
    finally:
        outcome = 'failed' if failed else ('interrupted' if latency_ms is None else 'ok')
        usage_events.completion(event_id, name, role, shared_day, outcome, adapter.reported_tokens, latency_ms)
        try:
            routing_state.record_outcome(name, shared_day, adapter.reported_tokens, failed, latency_ms)
        except ProviderError:
            # The reservation remains spent even when telemetry cannot be saved.
            pass
        with _lock:
            _roll_day()
            if _day == reserved_day:
                if adapter.reported_tokens is None:
                    _counts[name + '_missing_usage'] += 1
                else:
                    _counts[name + '_tokens'] += adapter.reported_tokens
    with _lock:
        _events.append({'provider': name, 'result': 'ok', 'latency_ms': latency_ms})


def _request(name, role, prompt):
    with _reserved_attempt(name, role) as adapter:
        result = adapter.synthetic_reply(role, prompt)
        if not isinstance(result, str) or not result.strip():
            raise ValueError('Empty provider response')
        return result


def stream_benchmark(role, language):
    if role not in ('client', 'admin') or language not in ('English', 'Hindi', 'Telugu'):
        raise ProviderError('disabled', 'Unknown evaluation configuration.')
    with _reserved_attempt('groq', role) as adapter:
        yield from adapter.stream_fixture(role, language)


def benchmark_result(name, role, language):
    if name not in KEYS or role not in ('client', 'admin') or language not in ('English', 'Hindi', 'Telugu'):
        raise ProviderError('disabled', 'Unknown evaluation configuration.')
    prompt = f'Explain in {language} that the fixture assistance fee is 73 INR.'
    with _reserved_attempt(name, role) as adapter:
        answer = adapter.synthetic_reply(role, prompt)
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError('Empty provider response')
        return answer, adapter.reserved_model


def benchmark_reply(name, role, language):
    return benchmark_result(name, role, language)[0]


def faq_topic(question):
    normalized = normalize('NFC', question).casefold().rstrip().rstrip('?.।!？').strip()
    return _QUESTIONS.get(' '.join(normalized.split()))


def _faq_events(key, role, streaming):
    local = _LOCAL[key]
    eligible = {name for name in _ORDER if FreeTransport(name).eligible()}
    if not eligible:
        yield {'answer': local}
        return
    try:
        config = routing_state.snapshot()
        order = [name for name in config['orders'][role] if name in eligible]
        models = tuple(config['models'][role][name] for name in order)
    except ProviderError:
        order, models = [], ()
    cache_key = (role, tuple(order), models, *key)
    with _lock:
        _roll_day()
        cached = _cache.get(cache_key)
        cache_hit = bool(cached and cached[0] > monotonic())
        if cache_hit:
            _counts['cache_hits'] += 1
            immediate = cached[1]
        elif not order or cache_key in _inflight:
            immediate = local
        else:
            immediate = None
            _inflight.add(cache_key)
    if immediate is not None:
        if cache_hit:
            usage_events.cache_hit(role)
            try:
                routing_state.record_cache_hit()
            except ProviderError:
                pass
        yield {'answer': immediate}
        return
    try:
        with routing_state.claim_faq(role, *key) as claimed:
            if claimed:
                yield from _provider_faq_events(key, role, streaming, order, cache_key)
            else:
                yield {'answer': local}
    finally:
        with _lock:
            _inflight.discard(cache_key)


def _has_faq_script(text, language):
    if language == 'Hindi':
        return any('\u0900' <= char <= '\u097f' and char.isalpha() for char in text)
    if language == 'Telugu':
        return any('\u0c00' <= char <= '\u0c7f' and char.isalpha() for char in text)
    return True


def _provider_faq_events(key, role, streaming, order, cache_key):
    prompt = f'{_TOPICS[key[0]]} Reply in {key[1]}, in one sentence.'
    for name in order:
        displayed = False
        try:
            if streaming and name == 'groq':
                pieces = []
                with _reserved_attempt(name, role) as adapter:
                    for piece in adapter.stream_prompt(role, prompt):
                        pieces.append(piece)
                        if displayed:
                            yield {'text': piece}
                        elif _has_faq_script(piece, key[1]):
                            displayed = True
                            yield {'text': ''.join(pieces)}
                    result = ''.join(pieces)
                    if not result.strip():
                        raise ValueError('Empty provider response')
            else:
                result = _request(name, role, prompt)
            if not _has_faq_script(result, key[1]):
                continue
        except ProviderError:
            if displayed:
                yield {'reset': True}
            continue
        with _lock:
            _cache[cache_key] = (monotonic() + 300, result)
        yield {'answer': result}
        return
    yield {'answer': _LOCAL[key]}


def public_faq(question, role):
    key = faq_topic(question)
    if key is None or role not in ('client', 'admin'):
        return None
    for event in _faq_events(key, role, False):
        if 'answer' in event:
            return event['answer']
    return None


def stream_client_faq(key):
    yield from _faq_events(key, 'client', True)


def routing_status():
    try:
        shared = routing_state.snapshot()
    except ProviderError:
        shared = None
    with _lock:
        _roll_day()
        counts = dict(_counts)
        if shared:
            counts['cache_hits'] = shared['cache_hits']
        return {'shared': shared, 'scope': 'current process, UTC day', 'counts': counts,
                'events': shared['events'] if shared else list(_events),
                'providers': {name: {'eligible': FreeTransport(name).eligible(),
                                     'remaining_requests': max(0, _DAILY_LIMIT - shared['attempts'].get(name, 0)) if shared else 0,
                                     'failures': shared['failures'].get(name, 0) if shared else _counts[name + '_failures'],
                                     'reported_tokens': shared['tokens'].get(name, 0) if shared else _counts[name + '_tokens'],
                                     'attempts_without_usage': (shared['attempts'].get(name, 0) - shared['reported'].get(name, 0)
                                                                if shared else _counts[name + '_missing_usage']),
                                     'cooling_down': (_cooldown.get(name, 0) > monotonic() or
                                                      bool(shared and shared['cooling_down'].get(name)))} for name in _ORDER}}
