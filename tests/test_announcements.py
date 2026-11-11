import os
import pytest
from app.models import db, Announcement

def test_announcement_crud(auth_client, app):
    # 1. Create announcement
    res = auth_client.post('/announcements/create', data={
        'title': 'Test Announcement',
        'category': 'Emergency',
        'description': 'Test Emergency Details',
        'audio_file': 'sample.wav'
    }, follow_redirects=True)
    assert res.status_code == 200
    assert b'created successfully' in res.data

    with app.app_context():
        ann = Announcement.query.filter_by(title='Test Announcement').first()
        assert ann is not None
        assert ann.category == 'Emergency'
        assert ann.audio_file == 'sample.wav'
        ann_id = ann.id

    # 2. Edit announcement
    res = auth_client.post(f'/announcements/edit/{ann_id}', data={
        'title': 'Updated Test Announcement',
        'category': 'General',
        'description': 'Updated details',
        'audio_file': 'sample.wav'
    }, follow_redirects=True)
    assert res.status_code == 200
    assert b'updated successfully' in res.data

    with app.app_context():
        ann = db.session.get(Announcement, ann_id)
        assert ann.title == 'Updated Test Announcement'
        assert ann.category == 'General'

    # 3. Filter/Search announcements
    res = auth_client.get('/announcements?search=Updated&category=General')
    assert res.status_code == 200
    assert b'Updated Test Announcement' in res.data

    # 4. Delete announcement
    res = auth_client.post(f'/announcements/delete/{ann_id}', follow_redirects=True)
    assert res.status_code == 200
    assert b'deleted successfully' in res.data

    with app.app_context():
        ann = db.session.get(Announcement, ann_id)
        assert ann is None
