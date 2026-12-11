import json
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from app.jobs.sources import (
    SOURCE_BY_KEY,
    JobItem,
    SourceDefinition,
    parse_employment_news,
    parse_india_post_gds,
    parse_india_post_vacancies,
    parse_isro_opportunities,
    parse_mha_ib,
    parse_rrb,
    parse_ssc,
    parse_tgprb,
    parse_upsc,
    india_today,
)
from app.jobs.snapshot import build_snapshot
from app.jobs.rules import target_status
from app.jobs.sync import fetch_official_page, sync_is_due, sync_source, trigger_background_sync, upsert_item
from app.models.job import JobNotification, JobSource
from app.models.user import User
from app.routes import jobs as jobs_route
from app.utils.database import db
from app.utils.jwt_handler import create_token
from app.utils.password import hash_password




def _mark_source_verified(source):
    checked = datetime.now(timezone.utc).replace(tzinfo=None)
    source.last_sync_status = 'success'
    source.last_sync_completed_at = checked
    source.last_successful_sync_at = checked
    source.consecutive_failures = 0
    db.session.commit()

def _admin_headers(client):
    with client.application.app_context():
        admin = User(name='Jobs Admin', email='jobs-admin@example.com', phone='9000000000', password_hash=hash_password('adminpass'), is_admin=True)
        db.session.add(admin)
        db.session.commit()
        token = create_token({'user_id': admin.id, 'is_admin': True, 'token_version': admin.token_version})
    return {'Authorization': f'Bearer {token}'}


def _item(**changes):
    values = dict(
        external_id='notice-1', title='Assistant Officer', organization='Official Recruitment Board',
        official_notice_url='https://employmentnews.gov.in/notice/1', deadline=date.today() + timedelta(days=20),
        application_url='https://employmentnews.gov.in/apply/1', qualification='Any graduate', confidence=0.92,
    )
    values.update(changes)
    return JobItem(**values)


def _public_snapshot_item(slug, title, organization='Official Recruitment Board', deadline=None, status='published'):
    checked = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')
    today = datetime.now(ZoneInfo('Asia/Kolkata')).date()
    return {
        'id': len(slug),
        'slug': slug,
        'title': title,
        'organization': organization,
        'job_type': 'government',
        'location': 'India',
        'qualification': 'Any graduate',
        'deadline': (deadline or today + timedelta(days=20)).isoformat() if deadline is not None else (today + timedelta(days=20)).isoformat(),
        'deadline_cutoff_time': None,
        'deadline_timezone': 'Asia/Kolkata',
        'application_status': 'open',
        'can_apply': True,
        'status_label': 'Verified open',
        'official_notice_url': 'https://employmentnews.gov.in/notices/' + slug + '.pdf',
        'application_url': 'https://employmentnews.gov.in/apply/' + slug,
        'verification_status': 'official_source_checked',
        'status': status,
        'source_checked_at': checked,
        'last_seen_at': checked,
        'published_at': checked,
        'source': {
            'key': 'employment_news',
            'name': 'Employment News',
            'last_sync_status': 'success',
            'last_successful_sync_at': checked,
        },
    }


def _write_public_job_snapshot(monkeypatch, tmp_path, items):
    path = tmp_path / 'jobs.json'
    path.write_text(json.dumps({'items': items, 'sources': []}), encoding='utf-8')
    monkeypatch.setattr(jobs_route, '_SNAPSHOT_PATH', path)


def test_employment_news_parser_extracts_only_present_details():
    html = '''<table><tr><th>Advertisement No.</th><th>Organization</th><th>Post</th><th>Mode</th><th>Last Date</th></tr>
    <tr><td>EN-42</td><td>National Test Board</td><td>Assistant Posts</td><td>Online</td><td>30 September 2099</td></tr></table>'''
    items = parse_employment_news(html, 'https://employmentnews.gov.in/NewEmp/AllJobs.aspx?k=All')
    assert len(items) == 1
    assert items[0].organization == 'National Test Board'
    assert items[0].title == 'Assistant Posts'
    assert items[0].deadline == date(2099, 9, 30)
    assert items[0].qualification is None
    assert items[0].age_limit is None
    assert items[0].application_fee is None


def test_upsc_parser_marks_current_official_advertisement_as_confident():
    html = '''<ul><li>Advertisement No.52 - 2026 (Special)
    <a href="/sites/default/files/advt-52-2026.pdf">(1.49 MB)</a></li></ul>'''
    items = parse_upsc(html, 'https://www.upsc.gov.in/recruitment/recruitment-advertisement')
    assert len(items) == 1
    assert items[0].organization.startswith('Union Public Service Commission')
    assert items[0].official_notice_url == 'https://www.upsc.gov.in/sites/default/files/advt-52-2026.pdf'
    assert items[0].deadline is None
    assert items[0].confidence >= 0.8


def test_ssc_parser_keeps_new_exam_notice_and_excludes_results():
    html = '''{"data":[
      {"id":42,"headline":"Notice of Combined Graduate Level Examination, 2099","createdAt":"2099-08-01T10:00:00Z","attachment":{"path":"/api/attachment/uploads/masterData/NoticeBoards/cgl-2099.pdf"}},
      {"id":43,"headline":"Combined Graduate Level Examination, 2098: Declaration of Final Result","createdAt":"2099-08-02T10:00:00Z","attachment":{"path":"/api/attachment/uploads/masterData/NoticeBoards/result.pdf"}}
    ]}'''
    items = parse_ssc(html, SOURCE_BY_KEY['ssc'].listing_url)
    assert len(items) == 1
    assert items[0].organization == 'Staff Selection Commission (SSC)'
    assert items[0].issue_date == date(2099, 8, 1)
    assert items[0].official_notice_url.endswith('/cgl-2099.pdf')
    assert items[0].deadline is None
    assert items[0].confidence >= 0.8


def test_rrb_parser_keeps_centralised_employment_notice_not_exam_updates():
    html = '''<table><tr><th>Date</th><th>Latest notices</th></tr>
    <tr><td>14-05-2099</td><td>CEN 01/2099 - Employment Notice: Detailed Centralised Employment Notice for Assistant Loco Pilot. Application Link (15-05-2099 to 14-06-2099) <a href="/2099-01-alp.php">Notice</a></td></tr>
    <tr><td>20-06-2099</td><td>CEN 01/2099 - CBT exam schedule <a href="/schedule.pdf">Schedule</a></td></tr></table>'''
    items = parse_rrb(html, 'https://www.rrbcdg.gov.in/')
    assert len(items) == 1
    assert items[0].deadline == date(2099, 6, 14)
    assert items[0].organization == 'Railway Recruitment Board (RRB)'


def test_mha_parser_keeps_only_intelligence_bureau_vacancy():
    html = '''<table><tr><th>SR-No</th><th>Keyword</th><th>Download/Link</th></tr>
    <tr><td>1</td><td>Intelligence Bureau recruitment notification, last date 30 September 2099</td><td><a href="/sites/default/files/ib.pdf">Download</a></td></tr>
    <tr><td>2</td><td>Other Ministry vacancy</td><td><a href="/sites/default/files/other.pdf">Download</a></td></tr></table>'''
    items = parse_mha_ib(html, 'https://www.mha.gov.in/en/notifications/vacancies')
    assert len(items) == 1
    assert items[0].deadline == date(2099, 9, 30)
    assert 'Intelligence Bureau' in items[0].organization


def test_tgprb_parser_uses_active_notification_heading():
    html = '''<h2>Police Recruitment — 2099</h2><h3>SCT SI Civil and Equivalent</h3>
    <a href="https://doc.tgprb.in/si-notification.pdf">Notification</a>
    <a href="https://doc.tgprb.in/si-supplement.pdf">Supplementary Notification</a>'''
    items = parse_tgprb(html, 'https://www.tgprb.in/')
    assert len(items) == 1
    assert items[0].title == 'SCT SI Civil and Equivalent Recruitment'
    assert items[0].location == 'Telangana'
    assert items[0].official_notice_url == 'https://doc.tgprb.in/si-notification.pdf'


def test_india_post_vacancy_parser_keeps_recruitment_not_results():
    html = '''<table><tr><th>S.No.</th><th>Title</th><th>Published Date</th><th>Action</th></tr>
    <tr><td>1</td><td>Direct Recruitment for the post of Postal Assistant</td><td>31-08-2099</td><td><a href="/vacancies/postal-assistant.pdf">View English Version</a></td></tr>
    <tr><td>2</td><td>Declaration of pending results</td><td>31-08-2099</td><td><a href="/vacancies/results.pdf">View</a></td></tr></table>'''
    items = parse_india_post_vacancies(html, 'https://www.indiapost.gov.in/vacancies')
    assert len(items) == 1
    assert items[0].organization == 'Department of Posts (India Post)'
    assert items[0].issue_date == date(2099, 8, 31)
    assert items[0].official_notice_url == 'https://www.indiapost.gov.in/vacancies/postal-assistant.pdf'


def test_india_post_gds_parser_extracts_active_application_window():
    html = '''<h1>Gramin Dak Sevak (GDS) Online Engagement Schedule-II July-2099</h1>
    <h2>Important Dates</h2><h3>Application Submission</h3>
    <p>Start Date: 02-09-2099</p><p>End Date: 21-09-2099 17:00 HRS</p>
    <h3>Edit/Correction Window</h3><a href="/gdsonlineengagement/pdf/descriptive-notification.pdf">Notification-English</a>
    <a href="/gdsonlineengagement/register">Click Here to Register</a>'''
    items = parse_india_post_gds(html, 'https://www.indiapost.gov.in/gdsonlineengagement')
    assert len(items) == 1
    assert items[0].deadline == date(2099, 9, 21)
    assert items[0].application_start_date == date(2099, 9, 2)
    assert items[0].official_notice_url.endswith('/pdf/descriptive-notification.pdf')


def test_isro_parser_keeps_only_current_opportunities():
    html = '''<table><tr><th>Location</th><th>Post</th><th>Advertisement Number</th><th>Opening Date</th><th>Last Date of Submission</th><th>More Details</th></tr>
    <tr><td>Centralised Recruitment (ICRB)</td><td>Scientist/Engineer SC</td><td>ISRO:ICRB:03:2099</td><td>27 August 2099</td><td>16 September 2099</td><td><a href="/ICRB2099.html">More details</a></td></tr>
    <tr><td>ISRO HQ</td><td>Expired Assistant Recruitment</td><td>OLD:01:2020</td><td>1 January 2020</td><td>2 February 2020</td><td><a href="/old.html">More details</a></td></tr></table>'''
    items = parse_isro_opportunities(html, 'https://www.isro.gov.in/ViewAllOpportunities.html')
    assert len(items) == 1
    assert items[0].external_id == 'ISRO:ICRB:03:2099'
    assert items[0].location == 'Centralised Recruitment (ICRB)'
    assert items[0].deadline == date(2099, 9, 16)
    assert items[0].official_notice_url == 'https://www.isro.gov.in/ICRB2099.html'


def test_sync_publishes_complete_notice_and_queues_uncertain_notice(client, monkeypatch):
    complete = _item()
    uncertain = _item(external_id='notice-2', title='Second Post', deadline=None, confidence=0.65)
    definition = SourceDefinition('employment_news', 'Employment News', 'https://employmentnews.gov.in/jobs', lambda *_: [complete, uncertain])
    monkeypatch.setitem(__import__('app.jobs.sync', fromlist=['SOURCE_BY_KEY']).SOURCE_BY_KEY, 'employment_news', definition)
    monkeypatch.setattr('app.jobs.sync.fetch_official_page', lambda *_args, **_kwargs: '<html/>')
    with client.application.app_context():
        source = JobSource.query.filter_by(key='employment_news').one()
        result = sync_source(source)
        assert result['status'] == 'success'
        assert JobNotification.query.filter_by(external_id='notice-1').one().status == 'published'
        assert JobNotification.query.filter_by(external_id='notice-2').one().status == 'needs_review'


def test_active_official_source_keeps_undated_notice_in_review(client, monkeypatch):
    current = _item(external_id='active-undated', deadline=None, confidence=0.84)
    definition = SourceDefinition(
        'employment_news', 'Active Official Board', 'https://employmentnews.gov.in/jobs',
        lambda *_: [current], allow_missing_deadline=True,
    )
    monkeypatch.setitem(__import__('app.jobs.sync', fromlist=['SOURCE_BY_KEY']).SOURCE_BY_KEY, 'employment_news', definition)
    monkeypatch.setattr('app.jobs.sync.fetch_official_page', lambda *_args, **_kwargs: '<html/>')
    with client.application.app_context():
        source = JobSource.query.filter_by(key='employment_news').one()
        assert sync_source(source)['status'] == 'success'
        assert JobNotification.query.filter_by(external_id='active-undated').one().status == 'needs_review'


def test_public_job_feed_excludes_review_hidden_and_expired(client, monkeypatch, tmp_path):
    today = datetime.now(ZoneInfo('Asia/Kolkata')).date()
    visible = _public_snapshot_item('visible-job', 'Visible Post')
    review = _public_snapshot_item('review-job', 'Review Post', status='needs_review')
    expired = _public_snapshot_item('expired-job', 'Expired Post', deadline=today - timedelta(days=1))
    hidden = _public_snapshot_item('hidden-job', 'Hidden Post', status='hidden')
    _write_public_job_snapshot(monkeypatch, tmp_path, [visible, review, expired, hidden])

    response = client.get('/api/jobs/')
    assert response.status_code == 200
    assert [item['slug'] for item in response.get_json()['items']] == ['visible-job']
    assert client.get('/api/jobs/visible-job').status_code == 200
    assert client.get('/api/jobs/review-job').status_code == 404


def test_public_job_search_matches_all_words(client, monkeypatch, tmp_path):
    match = _public_snapshot_item('ssc-cgl', 'Combined Graduate Level', 'Staff Selection Commission')
    other = _public_snapshot_item('railway', 'Assistant Loco Pilot', 'Railway Recruitment Board')
    _write_public_job_snapshot(monkeypatch, tmp_path, [match, other])

    response = client.get('/api/jobs/?q=staff+graduate')
    assert response.status_code == 200
    assert [item['slug'] for item in response.get_json()['items']] == ['ssc-cgl']

def test_admin_can_review_and_feature_but_cannot_publish_expired(client):
    headers = _admin_headers(client)
    with client.application.app_context():
        source = JobSource.query.filter_by(key='employment_news').one()
        review, *_ = upsert_item(source, _item(deadline=None, confidence=0.4))
        expired, *_ = upsert_item(source, _item(external_id='past', title='Past Post', deadline=date.today() - timedelta(days=2)))
        db.session.commit()
        review_id, expired_id = review.id, expired.id
    assert client.get('/api/admin/jobs').status_code == 401
    listing = client.get('/api/admin/jobs', headers=headers)
    assert listing.status_code == 200
    updated = client.patch(f'/api/admin/jobs/{review_id}', json={'status': 'published', 'is_featured': True}, headers=headers)
    assert updated.status_code == 200
    assert updated.get_json()['job']['is_featured'] is True
    assert client.patch(f'/api/admin/jobs/{expired_id}', json={'status': 'published'}, headers=headers).status_code == 409


def test_fetch_rejects_redirect_away_from_official_hosts():
    class Response:
        url = 'https://malicious.example/jobs'
        encoding = 'utf-8'
        headers = {'Content-Type': 'text/html'}
        def raise_for_status(self): pass
        def iter_content(self, chunk_size): yield b'<html></html>'
    class Session:
        def get(self, *_args, **_kwargs): return Response()
    try:
        fetch_official_page('https://employmentnews.gov.in/jobs', session=Session())
        assert False, 'redirect must be rejected'
    except ValueError as exc:
        assert 'allowlist' in str(exc)


def test_cross_source_duplicate_is_blocked(client):
    with client.application.app_context():
        first = JobSource.query.filter_by(key='employment_news').one()
        second = JobSource.query.filter_by(key='upsc').one()
        original, *_ = upsert_item(first, _item())
        duplicate, is_new, blocked = upsert_item(second, _item(external_id='different-source-id'))
        db.session.commit()
        assert duplicate.id == original.id
        assert is_new is False
        assert blocked is True
        assert JobNotification.query.count() == 1


def test_refresh_is_due_only_without_a_recent_success(client):
    with client.application.app_context():
        assert sync_is_due() is True
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        for source in JobSource.query.all():
            source.last_sync_status = 'success'
            source.last_sync_completed_at = now
        db.session.commit()
        assert sync_is_due() is False


def test_background_refresh_is_disabled_during_tests(client):
    with client.application.app_context():
        assert trigger_background_sync(client.application) is False


def test_public_snapshot_publishes_only_complete_official_notices(monkeypatch):
    monkeypatch.setattr(
        'app.jobs.snapshot.SOURCE_DEFINITIONS',
        (SOURCE_BY_KEY['employment_news'], SOURCE_BY_KEY['upsc'], SOURCE_BY_KEY['ncs']),
    )
    pages = {
        'employmentnews.gov.in': '''<table><tr><th>Advertisement No.</th><th>Organization</th><th>Post</th><th>Last Date</th></tr>
        <tr><td>EN-99</td><td>National Test Board</td><td>Assistant Posts</td><td>30 September 2099</td></tr></table>''',
        'upsc.gov.in': '''<ul><li>Advertisement No.52 - 2099, closing date 29 September 2099
        <a href="/sites/default/files/advt-52-2099.pdf">Official recruitment advertisement</a></li></ul>''',
        'ncs.gov.in': '''<html><body><script type="application/ld+json">
        {"jobs": [{"jobId": "ncs-99", "jobTitle": "NCS Assistant",
        "organizationName": "National Career Service", "jobUrl": "/jobs/ncs-99",
        "lastDate": "2099-09-30", "sector": "government"}]}
        </script></body></html>''',
    }

    class Response:
        encoding = 'utf-8'
        headers = {'Content-Type': 'text/html; charset=utf-8'}
        def __init__(self, url, body): self.url, self.body = url, body
        def raise_for_status(self): pass
        def iter_content(self, chunk_size): yield self.body.encode()

    class Session:
        def get(self, url, **_kwargs):
            host = next(key for key in pages if key in url)
            return Response(url, pages[host])

    now = datetime(2099, 8, 1, tzinfo=timezone.utc)
    snapshot = build_snapshot(session=Session(), now=now)
    assert snapshot['successful_sources'] == 3
    assert snapshot['count'] == 3
    assert snapshot['review_count'] == 0
    assert all(job['status'] == 'published' for job in snapshot['items'])
    assert all(job['deadline'] for job in snapshot['items'])
    assert all(job['official_notice_url'].startswith('https://') for job in snapshot['items'])


def test_public_snapshot_keeps_verified_open_jobs_during_temporary_source_failure():
    html = '''<table><tr><th>Advertisement No.</th><th>Organization</th><th>Post</th><th>Last Date</th></tr>
    <tr><td>notice-1</td><td>Official Recruitment Board</td><td>Assistant Officer</td><td>30 September 2099</td></tr></table>'''

    class Response:
        url = 'https://employmentnews.gov.in/NewEmp/AllJobs.aspx?k=All'
        encoding = 'utf-8'
        headers = {'Content-Type': 'text/html'}
        def raise_for_status(self): pass
        def iter_content(self, chunk_size): yield html.encode()

    class FirstSession:
        def get(self, url, **_kwargs):
            if 'employmentnews.gov.in' in url: return Response()
            raise RuntimeError('temporary source failure')

    first = build_snapshot(session=FirstSession(), now=datetime(2099, 8, 1, tzinfo=timezone.utc))
    assert first['count'] == 1

    class FailedSession:
        def get(self, *_args, **_kwargs): raise RuntimeError('temporary source failure')

    second = build_snapshot(first, session=FailedSession(), now=datetime(2099, 8, 2, tzinfo=timezone.utc))
    assert second['successful_sources'] == 0
    assert second['count'] == 0
    assert second['review_count'] == 1


def test_public_snapshot_preserves_open_jobs_when_source_returns_empty_parse(monkeypatch):
    from dataclasses import replace

    source = SOURCE_BY_KEY['sbi']
    item = _item(
        external_id='sbi-empty-parse',
        official_notice_url='https://sbi.bank.in/web/careers/current-openings/notice-1.pdf',
        application_url='https://sbi.bank.in/web/careers/current-openings/apply-1',
        deadline=date(2099, 9, 30),
    )
    populated = replace(source, parser=lambda *_args: [item])
    monkeypatch.setattr('app.jobs.snapshot.SOURCE_DEFINITIONS', (populated,))
    monkeypatch.setattr('app.jobs.snapshot.fetch_official_page', lambda *_args, **_kwargs: '<html/>')
    first = build_snapshot(now=datetime(2099, 8, 1, tzinfo=timezone.utc))
    assert first['count'] == 1

    empty = replace(populated, parser=lambda *_args: [])
    monkeypatch.setattr('app.jobs.snapshot.SOURCE_DEFINITIONS', (empty,))
    second = build_snapshot(first, now=datetime(2099, 8, 2, tzinfo=timezone.utc))
    assert second['count'] == 0
    assert second['review_count'] == 1
    assert second['successful_sources'] == 0
    assert second['sources'][0]['last_sync_status'] == 'degraded'


def test_snapshot_enriches_official_pdf_deadline_before_publication_filter(monkeypatch):
    deadline = date.today() + timedelta(days=20)
    item = _item(deadline=None, official_notice_url='https://employmentnews.gov.in/notice/active-notice.pdf')
    definition = SourceDefinition('employment_news', 'Employment News', 'https://employmentnews.gov.in/NewEmp/AllJobs.aspx?k=All', lambda *_: [item])
    monkeypatch.setattr('app.jobs.snapshot.SOURCE_DEFINITIONS', (definition,))
    monkeypatch.setattr('app.jobs.snapshot.fetch_official_page', lambda *_args, **_kwargs: '<html/>')

    def enrich(candidate, session=None):
        candidate.deadline = deadline
        return candidate

    monkeypatch.setattr('app.jobs.snapshot.enrich_job_item', enrich)
    snapshot = build_snapshot(existing={'items': [], 'sources': []})
    assert snapshot['count'] == 1
    assert snapshot['items'][0]['deadline'] == deadline.isoformat()


def test_database_sync_enriches_official_pdf_deadline_before_upsert(client, monkeypatch):
    deadline = date.today() + timedelta(days=20)
    item = _item(deadline=None, official_notice_url='https://employmentnews.gov.in/notice/active-notice.pdf')
    definition = SourceDefinition('employment_news', 'Employment News', 'https://employmentnews.gov.in/NewEmp/AllJobs.aspx?k=All', lambda *_: [item])
    monkeypatch.setitem(__import__('app.jobs.sync', fromlist=['SOURCE_BY_KEY']).SOURCE_BY_KEY, 'employment_news', definition)
    monkeypatch.setattr('app.jobs.sync.fetch_official_page', lambda *_args, **_kwargs: '<html/>')

    def enrich(candidate, session=None):
        candidate.deadline = deadline
        return candidate

    monkeypatch.setattr('app.jobs.sync.enrich_job_item', enrich)
    with client.application.app_context():
        source = JobSource.query.filter_by(key='employment_news').first()
        if source is None:
            source = JobSource(key='employment_news', name='Employment News', listing_url=definition.listing_url, enabled=True, last_sync_status='not_run', fetched_count=0, published_count=0)
            db.session.add(source); db.session.commit()
        result = sync_source(source)
        assert result['published'] == 1
        assert JobNotification.query.filter_by(status='published').count() == 1


def test_india_today_uses_ist_calendar_date_when_utc_is_previous_day():
    now = datetime(2026, 11, 13, 20, 11, tzinfo=timezone.utc)
    assert india_today(now) == date(2026, 11, 14)


def test_public_snapshot_excludes_job_after_india_midnight(monkeypatch):
    listing_url = 'https://employmentnews.gov.in/jobs'
    expired = _item(official_notice_url=listing_url, deadline=date(2026, 11, 13))
    definition = SourceDefinition('employment_news', 'Employment News', listing_url, lambda *_args: [expired])
    monkeypatch.setattr('app.jobs.snapshot.SOURCE_DEFINITIONS', (definition,))
    monkeypatch.setattr('app.jobs.snapshot.fetch_official_page', lambda *_args, **_kwargs: '<html/>')

    # 20:11 UTC on 13 November is already 01:41 on 14 November in India.
    snapshot = build_snapshot(now=datetime(2026, 11, 13, 20, 11, tzinfo=timezone.utc))

    assert snapshot['successful_sources'] == 1
    assert snapshot['count'] == 0


def test_public_snapshot_does_not_carry_forward_job_expired_at_india_midnight(monkeypatch):
    listing_url = 'https://employmentnews.gov.in/jobs'
    definition = SourceDefinition('employment_news', 'Employment News', listing_url, lambda *_args: [])
    old = {
        'slug': 'expired-after-india-midnight',
        'content_hash': 'a' * 64,
        'deadline': '2026-11-13',
        'source': {'key': 'employment_news'},
        'status': 'published',
        'title': 'Expired after India midnight',
    }
    monkeypatch.setattr('app.jobs.snapshot.SOURCE_DEFINITIONS', (definition,))
    monkeypatch.setattr('app.jobs.snapshot.fetch_official_page', lambda *_args, **_kwargs: '<html/>')

    snapshot = build_snapshot(
        {'items': [old], 'sources': []},
        now=datetime(2026, 11, 13, 20, 11, tzinfo=timezone.utc),
    )

    assert snapshot['count'] == 0
    assert snapshot['sources'][0]['last_sync_status'] == 'degraded'


def test_rbi_priority_parser_uses_india_local_date(monkeypatch):
    from app.jobs.priority_sources import parse_rbi

    monkeypatch.setattr('app.jobs.priority_sources.india_today', lambda: date(2026, 11, 14))
    html = '''<a href="/notice.pdf">Engagement of Part-Time Bank Medical Consultants — Last date to apply: 13 November 2026</a>'''

    assert parse_rbi(html, 'https://opportunities.rbi.org.in/Scripts/Vacancies.aspx') == []


def test_sbi_parser_discovers_official_manager_security_opening(monkeypatch):
    monkeypatch.setattr('app.jobs.priority_sources.india_today', lambda: date(2026, 11, 24))
    from app.jobs.priority_sources import parse_sbi

    html = '''
    <html><body>
      <p>RECRUITMENT OF SPECIALIST CADRE OFFICERS ON REGULAR BASIS FOR THE POST OF MANAGER (SECURITY)/DEPUTY MANAGER (Apply Online from 04.11.2026 TO 25.11.2026)</p>
      <p>ADVERTISEMENT NO: CRPD/SCO/2026-27/28</p>
      <ul>
        <li><a href="/documents/manager-security.pdf">DOWNLOAD ADVERTISEMENT</a></li>
        <li><a href="https://recruitment.sbi.bank.in/">APPLY ONLINE (04.11.2026 to 25.11.2026)</a></li>
      </ul>
    </body></html>
    '''

    items = parse_sbi(html, 'https://sbi.bank.in/web/careers/current-openings')

    match = next(item for item in items if 'MANAGER (SECURITY)' in item.title.upper())
    assert match.deadline == date(2026, 11, 25)
    assert match.application_url == 'https://recruitment.sbi.bank.in/'
    assert match.official_notice_url == 'https://sbi.bank.in/documents/manager-security.pdf'


def test_explicit_official_deadline_cutoff_parser_reads_rbi_17_00_ist():
    from app.jobs.sources import parse_explicit_deadline_cutoff_time

    text = "Applications should reach the Bank on or before 17.00 hrs on November 13, 2026."
    assert parse_explicit_deadline_cutoff_time(text) == time(17, 0)


def test_target_status_enforces_deadline_cutoff_in_its_timezone():
    item = _item(deadline=date(2026, 11, 14))
    item.deadline_cutoff_time = time(17, 0)
    item.deadline_timezone = 'Asia/Kolkata'

    before_cutoff = datetime(2026, 11, 14, 11, 29, tzinfo=timezone.utc)
    at_cutoff = datetime(2026, 11, 14, 11, 30, tzinfo=timezone.utc)
    assert target_status(item, now=before_cutoff) == 'published'
    assert target_status(item, now=at_cutoff) == 'expired'


def test_date_only_deadline_today_is_not_silently_closed_or_apply_now():
    item = JobNotification(
        status='published',
        deadline=date(2026, 11, 14),
        deadline_timezone='Asia/Kolkata',
    )
    after_business_hours = datetime(2026, 11, 14, 18, 0, tzinfo=timezone.utc)
    assert item.deadline_status(now=after_business_hours) == 'deadline_today'

def test_upsc_active_advertisements_use_official_documents_and_ignore_posting_dates():
    pdf = 'https://www.upsc.gov.in/uploads/2026/11/AdvtNo-14-2026-Engl.pdf'
    record = {'advertisementNumber': '14 - 2026', 'displayTitle': 'Advertisement No. - 14 - 2026',
              'postingDate': '27/11/2026', 'availableUpTo': '31/12/2099', 'pdfEnglishUrl': pdf}
    records = [record, record, dict(record, advertisementNumber='15/2026', pdfEnglishUrl='https://example.org/ad.pdf')]
    frame = json.dumps([1, '19:' + json.dumps({'advertisements': records})])
    html = f'<script>self.__next_f.push(bad)</script><script>self.__next_f.push({frame})</script>'
    items = parse_upsc(html, SOURCE_BY_KEY['upsc'].listing_url)
    assert [(item.external_id, item.official_notice_url) for item in items] == [('14/2026', pdf)]
    assert items[0].deadline is None
    assert target_status(items[0]) == 'needs_review'


def test_upsc_navigation_and_apply_links_are_not_notices():
    html = '<li>Advertisement No. 14 <a href="/archived-advertisements/">Archive</a></li>'
    html += '<li>Advertisement No. 14 <a href="https://upsconline.nic.in/">Apply Now</a></li>'
    assert parse_upsc(html, SOURCE_BY_KEY['upsc'].listing_url) == []
