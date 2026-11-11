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

