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


def test_keep_signed_in_is_ticked_by_default(client):
    page = client.get('/login')
    assert b'id="remember" name="remember" checked' in page.data


def test_keep_signed_in_survives_closing_the_app(client, app):
    client.post('/login', data={'username': 'admin', 'password': 'admin123', 'remember': 'on'})
    assert _reopen_app(app, client).get('/announcements').status_code == 200


def test_without_keep_signed_in_closing_the_app_signs_out(client, app):
    client.post('/login', data={'username': 'admin', 'password': 'admin123'})
    assert _reopen_app(app, client).get('/announcements').status_code == 302


def test_sign_out_ends_kept_sign_in(client, app):
    client.post('/login', data={'username': 'admin', 'password': 'admin123', 'remember': 'on'})
    client.get('/logout')
    assert _reopen_app(app, client).get('/announcements').status_code == 302
