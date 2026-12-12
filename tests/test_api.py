import pytest

def test_api_health_check(client):
    res = client.get('/api/health')
    assert res.status_code == 200
    json_data = res.get_json()
    assert json_data['status'] == 'healthy'
    assert json_data['database'] == 'connected'
    assert json_data['scheduler'] in ['running', 'stopped']

def test_api_player_endpoints(auth_client):
    # Player Status
    res = auth_client.get('/api/player/status')
    assert res.status_code == 200
    assert 'status' in res.get_json()

    # Player Volume
    res = auth_client.post('/api/player/volume', json={'volume': 75})
    assert res.status_code == 200
    assert res.get_json()['volume'] == 75

    # Player Stop
    res = auth_client.post('/api/player/stop')
    assert res.status_code == 200
    assert res.get_json()['success'] is True

def test_api_queue_endpoints(auth_client):
    # Add to queue
    res = auth_client.post('/api/queue/add', json={
        'audio_file': 'sample.wav',
        'title': 'Test Queue Item'
    })
    assert res.status_code == 200
    assert res.get_json()['success'] is True

    # Clear queue
    res = auth_client.post('/api/queue/clear')
    assert res.status_code == 200
    assert res.get_json()['success'] is True

def test_api_recorder_endpoints(auth_client):
    # Recorder Status
    res = auth_client.get('/api/recorder/status')
    assert res.status_code == 200
    assert 'status' in res.get_json()

    # Cancel Recording
    res = auth_client.post('/api/recorder/cancel')
    assert res.status_code == 200
    assert res.get_json()['success'] is True


def test_version_shown_in_health_and_pages(client, auth_client):
    from app.version import __version__
    import re
    assert re.fullmatch(r'1\.\d+\.([0-9a-f]{7}|unknown)', __version__)   # MAJOR.DEPLOYS.COMMIT
    assert client.get('/api/health').get_json()['version'] == __version__
    page = auth_client.get('/').get_data(as_text=True)
    assert f'Offline PA System v{__version__}' in page
    assert f'TRUMPA v{__version__}' in page
