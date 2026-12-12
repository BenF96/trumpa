"""Dashboard > System Metrics > CPU Temperature."""
from app.routes import dashboard


def test_status_bands():
    assert dashboard.temperature_status(None) is None
    assert dashboard.temperature_status(47.4) == 'Normal'
    assert dashboard.temperature_status(60) == 'Warm'
    assert dashboard.temperature_status(74.9) == 'Warm'
    assert dashboard.temperature_status(75) == 'Hot'


def test_reads_thermal_zone_when_psutil_has_none(monkeypatch, tmp_path):
    zone = tmp_path / 'temp'
    zone.write_text('46850\n')
    monkeypatch.setattr(dashboard.psutil, 'sensors_temperatures', lambda: {}, raising=False)
    monkeypatch.setattr(dashboard, 'THERMAL_ZONE', str(zone))
    assert dashboard.get_cpu_temperature() == 46.9


def test_no_sensor_gives_none(monkeypatch, tmp_path):
    monkeypatch.setattr(dashboard.psutil, 'sensors_temperatures', lambda: {}, raising=False)
    monkeypatch.setattr(dashboard, 'THERMAL_ZONE', str(tmp_path / 'missing'))
    assert dashboard.get_cpu_temperature() is None


def test_stats_include_temperature(monkeypatch, auth_client):
    monkeypatch.setattr(dashboard, 'get_cpu_temperature', lambda: 78.2)
    data = auth_client.get('/stats/system').get_json()
    assert data['cpu_temp'] == 78.2 and data['cpu_temp_status'] == 'Hot' and data['cpu_temp_max'] == 85.0
    html = auth_client.get('/').get_data(as_text=True)
    assert 'id="cpu-temp-val"' in html
