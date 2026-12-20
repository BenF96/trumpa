import pytest
from app.models import User

def test_login_logout(client):
    # GET /login renders login page when unauthenticated
    res = client.get('/login')
    assert res.status_code == 200

    # POST /login logs the user in and redirects to dashboard
    res_post = client.post('/login', data={'username': 'admin', 'password': 'admin123'}, follow_redirects=False)
    assert res_post.status_code == 302
    assert res_post.location == '/'

    # GET /logout logs out and redirects to login page
    res_out = client.get('/logout')
    assert res_out.status_code == 302
    assert '/login' in res_out.location

def test_unauthenticated_direct_access(client):
    # Unauthenticated requests redirect to login page
    res = client.get('/')
    assert res.status_code == 302
    assert '/login' in res.location

def test_profile_view(auth_client):
    res = auth_client.get('/profile')
    assert res.status_code == 200
    assert b'System Administrator' in res.data



def test_login_page_has_plain_hints_and_show_password(client):
    page = client.get('/login')
    assert page.status_code == 200
    html = page.data
    # Hints are plain instructions, not real credentials
    assert b'placeholder="Enter your username"' in html
    assert b'placeholder="Enter your password"' in html
    assert b'placeholder="admin"' not in html
    assert b'admin123' not in html
    # Password starts hidden, with a Show toggle
    assert b'type="password" class="form-control" id="password"' in html
    assert b'id="toggle-password"' in html
    # Browsers are told not to fill in saved credentials
    assert b'autocomplete="new-password"' in html
    assert b'autocomplete="current-password"' not in html
    assert b'autocomplete="username"' not in html


def _reopen_app(app, old_client):
    """Simulates closing and reopening the app: browser-session cookies are dropped."""
    fresh = app.test_client()
    for ck in old_client._cookies.values():
        if ck.expires:
            fresh.set_cookie(ck.key, ck.value)
    return fresh


def test_login_page_has_no_keep_signed_in_option(client):
    page = client.get('/login')
    assert b'name="remember"' not in page.data
    assert b'Keep me signed in' not in page.data


def test_closing_the_app_signs_out(client, app):
    client.post('/login', data={'username': 'admin', 'password': 'admin123'})
    assert client.get('/announcements').status_code == 200
    assert _reopen_app(app, client).get('/announcements').status_code == 302


def test_login_never_sets_a_remember_cookie(client):
    # Even a form that still sends the old checkbox value
    client.post('/login', data={'username': 'admin', 'password': 'admin123', 'remember': 'on'})
    assert not any(ck.key == 'remember_token' for ck in client._cookies.values())


def test_old_remember_cookie_no_longer_signs_in(client, app):
    """A remember cookie saved before "Keep me signed in" was removed is ignored
    and deleted, so that browser has to log in again."""
    from flask_login import login_user
    from app.models import User
    with app.test_request_context():
        login_user(User.query.filter_by(username='admin').first(), remember=True)
        resp = app.make_response('')
        app.login_manager._update_remember_cookie(resp)
        cookie = resp.headers['Set-Cookie'].split(';')[0].split('=', 1)[1]
    client.set_cookie('remember_token', cookie)
    assert client.get('/announcements').status_code == 302
    assert not any(ck.key == 'remember_token' for ck in client._cookies.values())


def test_session_cookie_from_another_browser_is_rejected(client, app):
    """Strong session protection still stops a copied session cookie."""
    client.post('/login', data={'username': 'admin', 'password': 'admin123'})
    stolen = [ck.value for ck in client._cookies.values() if ck.key == 'session'][0]
    other = app.test_client()
    other.set_cookie('session', stolen)
    res = other.get('/announcements', headers={'User-Agent': 'SomeOtherBrowser/1.0'})
    assert res.status_code == 302
