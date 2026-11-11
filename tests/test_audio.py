import os
import io
import pytest
from app.models import db, Recording

def test_audio_library_view(auth_client):
    res = auth_client.get('/audio/library')
    assert res.status_code == 200
    assert b'Audio File Manager' in res.data

def test_audio_upload_and_delete(auth_client, app):
    # Upload dummy WAV file
    file_content = b'RIFF4\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00D\xac\x00\x00\x88X\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00'
    data = {
        'audio_file': (io.BytesIO(file_content), 'test_sample.wav')
    }
    res = auth_client.post('/audio/upload', data=data, content_type='multipart/form-data', follow_redirects=True)
    assert res.status_code == 200
    assert b'uploaded successfully' in res.data

    upload_path = os.path.join(app.config['UPLOAD_FOLDER'], 'test_sample.wav')
    assert os.path.exists(upload_path)

    # Delete uploaded file
    res = auth_client.post('/audio/delete/uploads/test_sample.wav', follow_redirects=True)
    assert res.status_code == 200
    assert b'deleted successfully' in res.data
    assert not os.path.exists(upload_path)
