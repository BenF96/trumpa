from urllib.parse import urlparse
from flask import Blueprint, render_template, redirect, url_for, request, flash
from flask_login import login_user, logout_user, login_required, current_user
from app.models import db, User, Log
from app.session_timeout import mark_activity

auth_bp = Blueprint('auth', __name__)


def _safe_next_url(target):
    if not target:
        return None
    parsed = urlparse(target)
    if parsed.netloc or parsed.scheme:
        return None
    if not target.startswith('/'):
        return None
    return target


@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))

    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        remember = bool(request.form.get('remember'))

        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user, remember=remember)
            mark_activity()
            db.session.add(Log(event_type='System', description=f"User '{user.username}' logged in."))
            db.session.commit()
            next_url = _safe_next_url(request.form.get('next') or request.args.get('next'))
            return redirect(next_url or url_for('dashboard.index'))

        flash('Invalid username or password.', 'danger')

    return render_template('login.html', next=request.args.get('next', ''))


@auth_bp.route('/logout')
@login_required
def logout():
    db.session.add(Log(event_type='System', description=f"User '{current_user.username}' logged out."))
    db.session.commit()
    logout_user()
    return redirect(url_for('auth.login'))


@auth_bp.route('/profile')
@login_required
def profile():
    return render_template('profile.html')


@auth_bp.route('/profile/username', methods=['POST'])
@login_required
def update_username():
    new_username = (request.form.get('username') or '').strip()
    current_password = request.form.get('current_password') or ''

    if not current_user.check_password(current_password):
        flash('Current password is incorrect.', 'danger')
        return redirect(url_for('auth.profile'))

    if len(new_username) < 3 or len(new_username) > 64:
        flash('Username must be between 3 and 64 characters.', 'danger')
        return redirect(url_for('auth.profile'))

    if new_username == current_user.username:
        flash('That is already your current username.', 'info')
        return redirect(url_for('auth.profile'))

    existing = User.query.filter(User.username == new_username, User.id != current_user.id).first()
    if existing:
        flash('That username is already taken.', 'danger')
        return redirect(url_for('auth.profile'))

    old_username = current_user.username
    current_user.username = new_username
    db.session.add(Log(event_type='System', description=f"Username changed from '{old_username}' to '{new_username}'."))
    db.session.commit()
    flash('Username updated successfully.', 'success')
    return redirect(url_for('auth.profile'))


@auth_bp.route('/profile/password', methods=['POST'])
@login_required
def update_password():
    current_password = request.form.get('current_password') or ''
    new_password = request.form.get('new_password') or ''
    confirm_password = request.form.get('confirm_password') or ''

    if not current_user.check_password(current_password):
        flash('Current password is incorrect.', 'danger')
        return redirect(url_for('auth.profile'))

    if len(new_password) < 6:
        flash('New password must be at least 6 characters.', 'danger')
        return redirect(url_for('auth.profile'))

    if new_password != confirm_password:
        flash('New password and confirmation do not match.', 'danger')
        return redirect(url_for('auth.profile'))

    current_user.set_password(new_password)
    db.session.add(Log(event_type='System', description=f"User '{current_user.username}' changed their password."))
    db.session.commit()
    flash('Password updated successfully.', 'success')
    return redirect(url_for('auth.profile'))
