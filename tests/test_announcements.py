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


def _seed_dated(app):
    from datetime import datetime
    from app.models import db, Announcement
    with app.app_context():
        for title, created in (('Nov Notice', datetime(2026, 11, 3, 9, 0)),
                               ('Dec Morning', datetime(2026, 12, 1, 0, 0)),
                               ('Dec Evening', datetime(2026, 12, 1, 23, 59)),
                               ('Dec Later', datetime(2026, 12, 10, 12, 0))):
            ann = Announcement(title=title, audio_file=f'{title}.wav')
            ann.created_at = created
            db.session.add(ann)
        db.session.commit()


def test_filter_announcements_by_date_range(auth_client, app):
    _seed_dated(app)
    res = auth_client.get('/announcements?date_from=2026-12-01&date_to=2026-12-01')
    assert b'Dec Morning' in res.data and b'Dec Evening' in res.data   # whole "to" day included
    assert b'Nov Notice' not in res.data and b'Dec Later' not in res.data
    assert b'Clear' in res.data

    res = auth_client.get('/announcements?date_from=2026-12-02')
    assert b'Dec Later' in res.data and b'Dec Morning' not in res.data

    res = auth_client.get('/announcements?date_to=2026-11-30')
    assert b'Nov Notice' in res.data and b'Dec Morning' not in res.data


def test_date_filter_handles_reversed_and_bad_dates(auth_client, app):
    _seed_dated(app)
    # Reversed range is swapped
    res = auth_client.get('/announcements?date_from=2026-12-31&date_to=2026-12-02')
    assert b'Dec Later' in res.data and b'Dec Morning' not in res.data
    # Bad date is ignored instead of erroring
    res = auth_client.get('/announcements?date_from=not-a-date')
    assert res.status_code == 200
    assert b'Nov Notice' in res.data and b'Dec Later' in res.data


def test_date_filter_combines_with_category_and_empty_message(auth_client, app):
    _seed_dated(app)
    res = auth_client.get('/announcements?category=Emergency&date_from=2026-12-01')
    assert b'No announcements match these filters' in res.data
