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


def _fake_fan(tmp_path, rpm, pwm, name='pwmfan'):
    hw = tmp_path / 'hwmon2'
    hw.mkdir()
    (hw / 'name').write_text(name + '\n')
    (hw / 'fan1_input').write_text(f'{rpm}\n')
    (hw / 'pwm1').write_text(f'{pwm}\n')
    return str(tmp_path)


def test_fan_low(monkeypatch, tmp_path):
    monkeypatch.setattr(dashboard, 'HWMON_ROOT', _fake_fan(tmp_path, 3010, 75))
    assert dashboard.get_fan_status() == {'rpm': 3010, 'percent': 29, 'level': 'Low'}


def test_fan_levels(monkeypatch, tmp_path):
    root = _fake_fan(tmp_path, 0, 0)
    monkeypatch.setattr(dashboard, 'HWMON_ROOT', root)
    assert dashboard.get_fan_status()['level'] == 'Off'
    for pwm, level in ((125, 'Medium'), (175, 'High'), (250, 'Full')):
        (tmp_path / 'hwmon2' / 'pwm1').write_text(f'{pwm}\n')
        (tmp_path / 'hwmon2' / 'fan1_input').write_text('5000\n')
        assert dashboard.get_fan_status()['level'] == level


def test_no_fan(monkeypatch, tmp_path):
    monkeypatch.setattr(dashboard, 'HWMON_ROOT', _fake_fan(tmp_path, 0, 0, name='cpu_thermal'))
    assert dashboard.get_fan_status() is None


def test_stats_include_fan(monkeypatch, auth_client):
    monkeypatch.setattr(dashboard, 'get_fan_status', lambda: {'rpm': 3010, 'percent': 29, 'level': 'Low'})
    assert auth_client.get('/stats/system').get_json()['fan']['rpm'] == 3010
    assert 'id="fan-val"' in auth_client.get('/').get_data(as_text=True)


def test_system_specs_shows_fan(monkeypatch, auth_client):
    monkeypatch.setattr(dashboard, 'get_fan_status', lambda: {'rpm': 5242, 'percent': 49, 'level': 'Medium'})
    html = auth_client.get('/').get_data(as_text=True)
    assert 'id="system-fan-tag">5,242 RPM (Medium)</span>' in html
    monkeypatch.setattr(dashboard, 'get_fan_status', lambda: None)
    assert 'id="system-fan-tag">Not available</span>' in auth_client.get('/').get_data(as_text=True)
