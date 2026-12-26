from datetime import date

from app.jobs import notice_enrichment as jobs
from app.scholarships import source_enrichment as scholarships


def test_job_notice_extracts_client_facing_facts(monkeypatch):
    class Item:
        official_notice_url='https://ssc.gov.in/example.pdf'
        qualification=age_limit=application_fee=vacancies=salary=None
        application_start_date=deadline=None
        summary='Official SSC recruitment notice.'
    text=('Essential Educational Qualification: Degree in Civil Engineering from a recognized University. '
          'Age limit: 18 to 30 years. Application Fee: Rs. 100. Payment mode online. '
          'Total vacancies: 120. Pay Level-6 (Rs. 35400-112400).')
    monkeypatch.setattr(jobs,'_download_pdf',lambda url,session=None:b'pdf')
    monkeypatch.setattr(jobs,'_pdf_text',lambda data:text)
    item=jobs.enrich_job_item(Item())
    assert item.qualification
    assert '18 to 30' in item.age_limit
    assert '100' in item.application_fee
    assert '120' in item.vacancies
    assert item.salary
    assert item.summary.startswith('Verified from the official notification.')


def test_job_notice_extracts_explicit_application_window(monkeypatch):
    class Item:
        official_notice_url='https://ssc.gov.in/chsl.pdf'
        qualification=age_limit=application_fee=vacancies=salary=None
        application_start_date=deadline=None
        summary='Official SSC recruitment notice.'
    text=('Notice of Combined Higher Secondary Examination. Dates for submission of online applications: '
          '07.09.2026 to 30.09.2026. Last date and time for receipt of online applications: 30.09.2026 23:00. '
          'Candidates must read the complete official notice before applying.')
    monkeypatch.setattr(jobs,'_download_pdf',lambda url,session=None:b'pdf')
    monkeypatch.setattr(jobs,'_pdf_text',lambda data:text)
    item=jobs.enrich_job_item(Item())
    assert item.application_start_date==date(2026,9,7)
    assert item.deadline==date(2026,9,30)


def test_job_notice_never_overwrites_existing_verified_fact(monkeypatch):
    class Item:
        official_notice_url='https://ssc.gov.in/example.pdf'
        qualification='Existing qualification'
        age_limit=application_fee=vacancies=salary=None
        application_start_date=date(2099,1,1)
        deadline=date(2099,1,31)
        summary='Existing summary'
    monkeypatch.setattr(jobs,'_download_pdf',lambda url,session=None:b'pdf')
    monkeypatch.setattr(jobs,'_pdf_text',lambda data:'Essential Educational Qualification: Other qualification. Age limit: 18 to 27 years. Dates for submission of online applications: 01.02.2099 to 28.02.2099.')
    item=jobs.enrich_job_item(Item())
    assert item.qualification=='Existing qualification'
    assert item.application_start_date==date(2099,1,1)
    assert item.deadline==date(2099,1,31)
    assert item.summary=='Existing summary'


def test_scholarship_source_context_replaces_generic_eligibility(monkeypatch):
    item={'title':'Example Merit Scholarship','source_type':'official','source_url':'https://scholarships.gov.in/All-Scholarships','eligibility':'Apply only if you meet current eligibility criteria.'}
    monkeypatch.setattr(scholarships,'_source_text',lambda url,session=None:'Example Merit Scholarship\nEligible students must have annual family income below Rs. 4.5 lakh.\nDomicile certificate is required.\nStudent application open till 31-10-2026')
    result=scholarships.enrich_scholarships([item])[0]
    assert '4.5 lakh' in result['eligibility']
    assert 'Domicile certificate' in result['eligibility']
    assert result['eligibility_source']=='official_source_page'



def test_pdf_notice_with_document_id_path_extracts_explicit_deadline(monkeypatch):
    class Item:
        official_notice_url='https://sbi.bank.in/documents/notice.pdf/document-id?t=1'
        title='Engagement of Specialist Cadre Officers'
        qualification=age_limit=application_fee=vacancies=salary=None
        application_start_date=deadline=None
        summary='Official SBI recruitment notice.'

    downloaded = []
    monkeypatch.setattr(jobs,'_download_pdf',lambda url,session=None: downloaded.append(url) or b'pdf')
    monkeypatch.setattr(
        jobs,'_pdf_text',
        lambda data:'Applications are invited from eligible candidates on or before 17.00 hrs on November 13, 2026. '
                    'Candidates must submit the application in the prescribed format.',
    )
    item=jobs.enrich_job_item(Item())
    assert downloaded == [Item.official_notice_url]
    assert item.deadline == date(2026, 11, 13)


def _text_pdf():
    text = (
        b"BT /F1 12 Tf 72 720 Td "
        b"(Notice of Combined Higher Secondary Examination.) Tj "
        b"0 -18 Td (Dates for submission of online applications: 07.09.2026 to 30.09.2026.) Tj "
        b"0 -18 Td (Essential Educational Qualification: Degree in Civil Engineering from a recognized University.) Tj "
        b"0 -18 Td (Age limit: 18 to 30 years.) Tj ET"
    )
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(text), text),
    ]
    data = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(b"%d 0 obj\n%s\nendobj\n" % (number, obj))
    xref = len(data)
    data.extend(b"xref\n0 %d\n0000000000 65535 f \n" % len(offsets))
    for offset in offsets[1:]:
        data.extend(b"%010d 00000 n \n" % offset)
    data.extend(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(offsets), xref))
    return bytes(data)


def test_actual_pdf_parser_extracts_job_notice_and_rejects_invalid_pdf(monkeypatch):
    class Item:
        official_notice_url = 'https://ssc.gov.in/chsl.pdf'
        qualification = age_limit = application_fee = vacancies = salary = None
        application_start_date = deadline = None
        summary = 'Official SSC recruitment notice.'

    pdf = _text_pdf()
    monkeypatch.setattr(jobs, '_download_pdf', lambda url, session=None: pdf)
    item = jobs.enrich_job_item(Item())
    assert item.application_start_date == date(2026, 9, 7)
    assert item.deadline == date(2026, 9, 30)
    assert 'Civil Engineering' in item.qualification
    assert '18 to 30' in item.age_limit
    assert jobs._pdf_text(b'%PDF-1.4\nnot a valid PDF') == ''
