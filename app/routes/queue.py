from flask import Blueprint, render_template, redirect, url_for, flash, jsonify
from app.audio.player import audio_player

queue_bp = Blueprint('queue', __name__)

@queue_bp.route('/queue')
def index():
    status = audio_player.get_status()
    return render_template('queue.html', player_status=status)

@queue_bp.route('/queue/clear', methods=['POST'])
def clear():
    audio_player.clear_queue()
    flash('Playback queue cleared.', 'info')
    return redirect(url_for('queue.index'))
