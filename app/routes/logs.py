from flask import Blueprint, render_template, redirect, url_for, flash, request
from app.models import db, Log

logs_bp = Blueprint('logs', __name__)

@logs_bp.route('/logs')
def index():
    event_filter = request.args.get('event_type', '').strip()
    search = request.args.get('search', '').strip()

    query = Log.query

    if event_filter and event_filter != 'All':
        query = query.filter_by(event_type=event_filter)
    if search:
        query = query.filter(Log.description.ilike(f'%{search}%'))

    logs_list = query.order_by(Log.created_at.desc()).limit(200).all()
    event_types = ['Playback', 'Recording', 'TTS', 'System', 'Schedule', 'Error']

    return render_template(
        'logs.html',
        logs=logs_list,
        event_types=event_types,
        selected_event=event_filter,
        search_query=search
    )

@logs_bp.route('/logs/clear', methods=['POST'])
def clear():
    Log.query.delete()
    db.session.commit()
    flash('All system logs have been cleared.', 'info')
    return redirect(url_for('logs.index'))
