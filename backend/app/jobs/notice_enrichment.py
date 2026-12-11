"""Conservative enrichment of recruitment notices from official documents.

Only facts explicitly found in the allow-listed official notice are copied into
public job records. Missing or ambiguous facts stay empty instead of being
invented. PDF extraction is bounded so the daily refresh cannot download
arbitrary/oversized documents.
"""
from datetime import datetime
from io import BytesIO
import re
from urllib.parse import urlparse
import requests
from pypdf import PdfReader
from .official_fetch import BROWSER_HEADERS, fetch_official_page, validate_official_url
from .sources import parse_explicit_deadline, parse_explicit_deadline_cutoff_time

MAX_NOTICE_BYTES=8*1024*1024

def _clean(value):return re.sub(r'\s+',' ',str(value or '')).strip()
def _add_warning(item,value):
    warnings=getattr(item,'warnings',None)
    if warnings is None:
        warnings=[]
        setattr(item,'warnings',warnings)
    warnings.append(value)
def _download_pdf(url,session=None):
    validate_official_url(url);client=session or requests.Session();response=client.get(url,timeout=(10,35),allow_redirects=True,headers=BROWSER_HEADERS,stream=True);response.raise_for_status();validate_official_url(response.url);content_type=(response.headers.get('Content-Type') or '').lower()
    if 'pdf' not in content_type and not urlparse(response.url).path.lower().endswith('.pdf'):return None
    chunks=[];size=0
    for chunk in response.iter_content(65536):
        if not chunk:continue
        size+=len(chunk)
        if size>MAX_NOTICE_BYTES:return None
        chunks.append(chunk)
    return b''.join(chunks)
def _pdf_text(data):
    if not data:return ''
    try:
        reader=PdfReader(BytesIO(data),strict=False);return _clean(' '.join((page.extract_text() or '') for page in reader.pages[:45]))
    except Exception:return ''
def _first(text,patterns,max_len=500):
    for pattern in patterns:
        match=re.search(pattern,text,re.I)
        if match:
            value=_clean(match.group(1)).strip(' :-–—.;,')
            if 1<len(value)<=max_len:return value
    return None
def _parse_notice_date(value):
    raw=_clean(value)
    for fmt in ('%d.%m.%Y','%d-%m-%Y','%d/%m/%Y','%d %B %Y','%d %b %Y'):
        try:return datetime.strptime(raw,fmt).date()
        except ValueError:pass
    return None
def _application_dates(text):
    """Extract an explicit application window from an official recruitment notice."""
    date_token=r'(\d{1,2}(?:[./-]\d{1,2}[./-]\d{4}|\s+[A-Za-z]{3,9}\s+\d{4}))'
    start=None;deadline=None
    window=re.search(
        rf'(?:dates?\s+for\s+submission\s+of\s+online\s+applications?|online\s+application\s+window)\s*[:\-]?\s*{date_token}\s*(?:to|till|through|[-–—])\s*{date_token}',
        text,re.I,
    )
    if window:
        start=_parse_notice_date(window.group(1));deadline=_parse_notice_date(window.group(2))
    if deadline is None:
        closing=re.search(
            rf'(?:last\s+date(?:\s+and\s+time)?\s+for\s+(?:receipt|submission)\s+of\s+online\s+applications?|closing\s+date(?:\s+for\s+online\s+applications?)?)\s*[:\-]?\s*{date_token}',
            text,re.I,
        )
        if closing:deadline=_parse_notice_date(closing.group(1))
    if start is None:
        opening=re.search(
            rf'(?:opening|start)\s+date(?:\s+for\s+online\s+applications?)?\s*[:\-]?\s*{date_token}',
            text,re.I,
        )
        if opening:start=_parse_notice_date(opening.group(1))
    if start and deadline and deadline<start:return None,None
    return start,deadline
def _qualification(text):return _first(text,(r'(?:essential educational qualifications?|educational qualifications?|minimum qualification)\s*(?:as on [^:]{0,40})?[:\-]?\s*(.{12,420}?)(?=\s+(?:age limit|age-limit|age as on|nationality|vacanc|pay scale|scheme of examination|note\s*[:\-]|\d+\.\s+[A-Z]))',r'(degree in [A-Za-z][^.;]{8,260}(?:recognized|recognised)[^.;]{0,120})',r'((?:three[- ]year|3[- ]year) diploma in [A-Za-z][^.;]{8,260})'))
def _age(text):return _first(text,(r'(?:age limit|age-limit|age as on[^:]{0,35})\s*[:\-]?\s*((?:between\s+)?\d{2}\s*(?:-|–|to)\s*\d{2}\s*years?[^.;]{0,120})',r'(?:age limit|age-limit)\s*[:\-]?\s*(up to\s+\d{2}\s*years?[^.;]{0,120})'),220)
def _fee(text):return _first(text,(r'(?:application fee|examination fee|fee payable)\s*[:\-]?\s*(.{3,260}?)(?=\s+(?:women|female|sc\b|st\b|persons? with|pwbd|payment|how to apply))',r'(?:application fee|examination fee|fee payable)\s*[:\-]?\s*((?:₹|rs\.?)\s*[\d,]+[^.;]{0,180})'),300)
def _salary(text):return _first(text,(r'((?:pay level|level)[- ]?\s*\d+\s*\(?\s*(?:₹|rs\.?)[^.;]{3,100})',r'((?:₹|rs\.?)\s*[\d,]+\s*(?:-|–|to)\s*(?:₹|rs\.?)?\s*[\d,]+[^.;]{0,80})'),180)
def _vacancies(text):
    value=_first(text,(r'(?:total|approximately|tentative(?:ly)?)\s+(?:number of\s+)?vacanc(?:y|ies)\s*(?:are|is|:)\s*([\d,]+)',r'vacanc(?:y|ies)\s*[:\-]\s*([\d,]+)'),30);return f'{value} vacancies' if value and re.fullmatch(r'[\d,]+',value) else value
def _upsc_application_window(text):
    date_token = r'(\d{2}-\d{2}-\d{4})'
    starts = set(re.findall(r'\bto the above posts from\s+' + date_token, text, re.I))
    ends = set(re.findall(
        r'\bclosing date for submission of online recruitment application through website is\s+'
        r'(\d{4})\s+hrs\s+on\s+' + date_token, text, re.I,
    ))
    if len(starts) != 1 or len(ends) != 1:
        return None
    clock, end_date = ends.pop()
    try:
        start = datetime.strptime(starts.pop(), '%d-%m-%Y').date()
        end = datetime.strptime(end_date, '%d-%m-%Y').date()
        cutoff = datetime.strptime(clock[:2] + ':' + clock[2:], '%H:%M').time()
    except ValueError:
        return None
    if start <= end:
        return start, end, cutoff
    return None


def enrich_job_item(item,session=None):
    """Inspect a linked allowlisted official HTML/PDF notice before publication."""
    url=str(getattr(item,'official_notice_url','') or '')
    if not url or 'notice_is_listing_page' in (getattr(item,'warnings',[]) or []):
        return item
    try:
        if re.search(r'\.pdf(?:/|$)', urlparse(url).path, re.I):
            text=_pdf_text(_download_pdf(url,session=session))
        else:
            html=fetch_official_page(url,session=session)
            title_match=re.search(r'<title\b[^>]*>(.*?)</title>',html,re.I|re.S)
            page_title=_clean(re.sub(r'<[^>]+>',' ',title_match.group(1))) if title_match else ''
            if re.search(r'\b(final result|result of (?:the )?(?:recruitment|selection|examination)|selection list|selected candidates|admit card|call letter|answer key|score card|marks list|cancelled recruitment|recruitment cancelled)\b',f"{getattr(item, 'title', '')} {page_title}",re.I):
                _add_warning(item,'notice_excluded_result_only')
                return item
            text=_clean(re.sub(r'<[^>]+>',' ',re.sub(r'<(?:script|style)\b[^>]*>.*?</(?:script|style)>',' ',html,flags=re.I|re.S)))
            text=re.sub(r'&nbsp;',' ',text,flags=re.I)
    except (requests.RequestException,ValueError,RuntimeError):
        return item
    if len(text)<30:
        return item
    if re.search(r'\b(final result|result of (?:the )?(?:recruitment|selection|examination)|selection list|selected candidates|admit card|call letter|answer key|score card|marks list|cancelled recruitment|recruitment cancelled)\b',f"{getattr(item, 'title', '')} {text[:1200]}",re.I):
        _add_warning(item,'notice_excluded_result_only')
        return item
    parsed_url = urlparse(url)
    if (parsed_url.hostname in {'upsc.gov.in', 'www.upsc.gov.in'}
            and re.fullmatch(r'/uploads/[^?#]+/AdvtNo[^/]*\.pdf', parsed_url.path, re.I)):
        # The dates apply across posts, while qualifications and fees can differ.
        window = _upsc_application_window(text)
        if window:
            item.application_start_date, item.deadline, item.deadline_cutoff_time = window
            item.deadline_timezone = 'Asia/Kolkata'
        return item
    if not getattr(item,'qualification',None):item.qualification=_qualification(text)
    if not getattr(item,'age_limit',None):item.age_limit=_age(text)
    if not getattr(item,'application_fee',None):item.application_fee=_fee(text)
    if not getattr(item,'vacancies',None):item.vacancies=_vacancies(text)
    if not getattr(item,'salary',None):item.salary=_salary(text)
    start,deadline=_application_dates(text)
    if deadline is None:
        deadline=parse_explicit_deadline(text)
    cutoff_time=parse_explicit_deadline_cutoff_time(text)
    if cutoff_time is not None:
        item.deadline_cutoff_time=cutoff_time
        item.deadline_timezone='Asia/Kolkata'
    if deadline is None:
        organization = str(getattr(item, 'organization', '') or '').lower()
        # DRDO's official vacancy detail pages label the application closing
        # date as "End Date". Interpret that field only on DRDO vacancy-detail
        # URLs, never on arbitrary pages where it could mean a project end date.
        if (
            parsed_url.hostname in {'drdo.gov.in', 'www.drdo.gov.in'}
            and re.search(r'/drdo/offerings/vacancies(?:/|$)', parsed_url.path, re.I)
            and 'drdo' in organization
        ):
            end_date_match = re.search(
                r'\bEnd Date\b\s*[:\-]?\s*'
                r'(\d{1,2}[./-]\d{1,2}[./-]20\d{2}|'
                r'(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+20\d{2})',
                text,
                re.I,
            )
            if end_date_match:
                deadline = parse_explicit_deadline(f'Last date for application: {end_date_match.group(1)}')
    if not getattr(item,'application_start_date',None) and start:item.application_start_date=start
    if not getattr(item,'deadline',None) and deadline:item.deadline=deadline
    extracted=[('Qualification',item.qualification),('Age',item.age_limit),('Fee',item.application_fee),('Vacancies',item.vacancies),('Pay',item.salary)];facts=[f'{label}: {value}' for label,value in extracted if value]
    if facts and (not item.summary or item.summary.startswith('Official ')):item.summary='Verified from the official notification. '+' · '.join(facts)
    return item
