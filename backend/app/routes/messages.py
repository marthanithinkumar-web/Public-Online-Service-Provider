import json
import logging
import os
import time

from flask import Blueprint, Response, jsonify, request, stream_with_context
from sqlalchemy import func

from ..ai_core import configured_provider
from ..middleware.auth import require_admin
from ..models.admin_audit import AdminAuditLog
from ..models.notification import Notification
from ..models.support_message import SupportMessage
from ..models.user import User
from ..utils.admin_alerts import send_admin_activity_alert
from ..utils.database import db
from ..utils.jwt_handler import get_request_user
from ..utils.limiter import limiter

bp = Blueprint('messages', __name__)
logger = logging.getLogger(__name__)
MAX_MESSAGE_LENGTH = 2000

def _client_user():
    user = get_request_user()
    return user if user and not user.is_admin else None

def _message_text():
    value = str((request.get_json(silent=True) or {}).get('message') or '').strip()
    if not value:
        return None, 'Please enter a message.'
    if len(value) > MAX_MESSAGE_LENGTH:
        return None, f'Messages must be {MAX_MESSAGE_LENGTH} characters or fewer.'
    return value, None

@bp.get('/mine')
def client_messages():
    user = _client_user()
    if not user:
        return jsonify({'error': 'Please log in as a client.'}), 401
    messages = SupportMessage.query.filter_by(user_id=user.id).order_by(SupportMessage.created_at.asc()).all()
    unread = sum(1 for item in messages if item.sender_role in {'admin', 'ai'} and not item.read_by_client)
    return jsonify({'items': [item.to_dict() for item in messages], 'unread': unread, 'ai_local_mode': configured_provider() == 'builtin', 'ai_enabled': os.getenv('POSP_CLIENT_AI_ENABLED', 'false').lower() == 'true'})

@bp.post('/mine')
@limiter.limit('12 per minute')
def send_client_message():
    user = _client_user()
    if not user:
        return jsonify({'error': 'Please log in as a client.'}), 401
    value, error = _message_text()
    if error:
        return jsonify({'error': error}), 400

    item = SupportMessage(
        user_id=user.id,
        sender_user_id=user.id,
        sender_role='client',
        message=value,
        read_by_client=True,
        read_by_admin=False,
    )
    db.session.add(item)
    db.session.commit()

    client_id = user.id
    saved_item = item.to_dict()
    consent = (request.get_json(silent=True) or {}).get('use_ai') is True
    if (request.accept_mimetypes.best == 'application/x-ndjson' and consent
            and os.getenv('POSP_CLIENT_AI_ENABLED', 'false').lower() == 'true'
            and configured_provider() == 'builtin'):
        from ..ai.free_router import faq_topic, stream_client_faq
        key = faq_topic(value)
        if key is not None:
            @stream_with_context
            def events():
                answered = False
                try:
                    for event in stream_client_faq(key):
                        if 'answer' in event:
                            response, _ = _finish_message(client_id, saved_item, event['answer'], False, None)
                            answered = True
                            yield json.dumps({'done': response.get_json()}) + '\n'
                            return
                        yield json.dumps(event) + '\n'
                finally:
                    if not answered:
                        # The client message was committed before streaming began.
                        send_admin_activity_alert('New client support message',
                            f'Registered client #{client_id} needs support. Open Admin Messages to reply.')
            return Response(events(), status=201, mimetype='application/x-ndjson',
                            headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})

    ai_answer = None
    ai_handoff = True
    ai_error = None
    ai_started = time.perf_counter()
    try:
        from .ai_operations import generate_client_reply
        if consent:
            ai_answer, ai_handoff, ai_error = generate_client_reply(user, value)
    except Exception as exc:
        # Do not include arbitrary exception text or a traceback that could
        # contain private values from a client request or provider response.
        logger.error('POSP client AI call raised an exception (error_type=%s)', type(exc).__name__)
        ai_answer, ai_handoff, ai_error = None, True, 'Client AI failed safely.'

    ai_elapsed_ms = round((time.perf_counter() - ai_started) * 1000)
    logger.info('POSP client AI timing: elapsed_ms=%s answered=%s handoff=%s error=%s',
                ai_elapsed_ms, bool(ai_answer), bool(ai_handoff), bool(ai_error))

    if ai_error:
        # Log only the safe provider error returned by ai_core; never log the
        # client's message, API key, authorization headers, or provider payload.
        logger.warning('POSP client AI did not answer (reason=%s)', ai_error)

    return _finish_message(client_id, saved_item, ai_answer, ai_handoff, ai_error)


def _finish_message(client_id, saved_item, ai_answer, ai_handoff, ai_error):
    if ai_answer:
        ai_admin = User.query.filter_by(is_admin=True, is_active=True).order_by(User.id.asc()).first()
        if ai_admin:
            ai_item = SupportMessage(
                user_id=client_id,
                sender_user_id=ai_admin.id,
                sender_role='ai',
                message=ai_answer,
                read_by_client=False,
                read_by_admin=True,
            )
            db.session.add(ai_item)
            db.session.add(Notification(
                user_id=client_id,
                title='POSP support replied',
                message='POSP AI replied in your private support chat.',
            ))
            db.session.commit()
            if not ai_handoff:
                return jsonify({
                    'message': 'POSP AI replied in your support chat.',
                    'item': saved_item,
                    'ai_item': ai_item.to_dict(),
                    'ai_handoff': False,
                }), 201

    # AI unavailable, uncertain, or intentionally handed off: keep the same
    # conversation for a human administrator and alert only through existing
    # privacy-preserving admin channels.
    send_admin_activity_alert(
        'New client support message',
        f'Registered client #{client_id} sent a new private support message. Open Admin Messages to reply.',
    )
    return jsonify({
        'message': 'Your message was sent to the service team.',
        'item': saved_item,
        'ai_handoff': True,
        'ai_error': ai_error if ai_error and os.getenv('POSP_CLIENT_AI_ENABLED', 'false').lower() == 'true' else None,
    }), 201

@bp.post('/mine/read')
def mark_client_messages_read():
    user = _client_user()
    if not user:
        return jsonify({'error': 'Please log in as a client.'}), 401
    SupportMessage.query.filter_by(user_id=user.id, sender_role='admin', read_by_client=False).update(
        {'read_by_client': True}, synchronize_session=False
    )
    SupportMessage.query.filter_by(user_id=user.id, sender_role='ai', read_by_client=False).update(
        {'read_by_client': True}, synchronize_session=False
    )
    db.session.commit()
    return jsonify({'message': 'Messages marked as read.'})

@bp.get('/admin')
@require_admin
def admin_threads():
    latest = (
        db.session.query(SupportMessage.user_id, func.max(SupportMessage.id).label('latest_id'))
        .group_by(SupportMessage.user_id)
        .subquery()
    )
    rows = (
        db.session.query(User, SupportMessage)
        .join(latest, latest.c.user_id == User.id)
        .join(SupportMessage, SupportMessage.id == latest.c.latest_id)
        .order_by(SupportMessage.created_at.desc())
        .all()
    )
    unread_counts = dict(
        db.session.query(SupportMessage.user_id, func.count(SupportMessage.id))
        .filter(SupportMessage.sender_role == 'client', SupportMessage.read_by_admin.is_(False))
        .group_by(SupportMessage.user_id)
        .all()
    )
    return jsonify({'items': [{
        'user': user.to_dict(),
        'latest_message': message.to_dict(),
        'unread': int(unread_counts.get(user.id, 0)),
    } for user, message in rows]})

@bp.get('/admin/<int:user_id>')
@require_admin
def admin_thread(user_id):
    user = User.query.filter_by(id=user_id, is_admin=False).first_or_404()
    messages = SupportMessage.query.filter_by(user_id=user.id).order_by(SupportMessage.created_at.asc()).all()
    return jsonify({'user': user.to_dict(), 'items': [item.to_dict() for item in messages]})

@bp.post('/admin/<int:user_id>')
@require_admin
@limiter.limit('30 per minute')
def send_admin_message(user_id):
    admin = get_request_user()
    user = User.query.filter_by(id=user_id, is_admin=False, is_active=True).first_or_404()
    value, error = _message_text()
    if error:
        return jsonify({'error': error}), 400
    item = SupportMessage(
        user_id=user.id,
        sender_user_id=admin.id,
        sender_role='admin',
        message=value,
        read_by_client=False,
        read_by_admin=True,
    )
    db.session.add(item)
    db.session.add(Notification(
        user_id=user.id,
        title='New message from support',
        message='The service team replied to your private dashboard message.',
    ))
    db.session.add(AdminAuditLog(
        admin_id=admin.id,
        action='support_message_sent',
        summary=f'Sent a private support reply to client #{user.id}.',
        details={'client_id': user.id},
    ))
    db.session.commit()
    return jsonify({'message': 'Reply sent to the client.', 'item': item.to_dict()}), 201

@bp.post('/admin/<int:user_id>/read')
@require_admin
def mark_admin_messages_read(user_id):
    User.query.filter_by(id=user_id, is_admin=False).first_or_404()
    SupportMessage.query.filter_by(user_id=user_id, sender_role='client', read_by_admin=False).update(
        {'read_by_admin': True}, synchronize_session=False
    )
    db.session.commit()
    return jsonify({'message': 'Client messages marked as read.'})
