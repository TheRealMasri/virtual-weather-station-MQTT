from datetime import datetime, timezone
import time

from fastapi.testclient import TestClient
import pytest
from app.main import create_app, classify_alert


@pytest.fixture
def client(tmp_path):
    app = create_app(db_file=tmp_path / 'test.sqlite3', auto_simulate=True,
                     bootstrap_points=12, interval=10, demo_key='demo-test', ingest_key='ingest-test')
    with TestClient(app) as c:
        yield c


def test_dashboard_and_static_files_render(client):
    html = client.get('/')
    assert html.status_code == 200
    assert 'Weather overview' in html.text
    assert 'BME280' in html.text
    assert client.get('/static/styles.css').status_code == 200
    assert client.get('/static/app.js').status_code == 200
    assert client.get('/docs').status_code == 200


def test_bootstrapped_history_and_summary(client):
    health = client.get('/api/health').json()
    assert health['status'] == 'ok'
    assert health['reading_count'] == 13
    rows = client.get('/api/v1/history?hours=1').json()
    assert len(rows) == 13
    assert rows[-1]['sequence'] == 13
    assert client.get('/api/v1/latest').json()['temperature_c'] is not None
    summary = client.get('/api/v1/summary?hours=24').json()
    assert summary['count'] == 13
    assert summary['min']['temperature_c'] <= summary['max']['temperature_c']
    assert len(client.get('/api/v1/recent?limit=3').json()) == 3


def test_export_csv(client):
    response = client.get('/api/v1/export.csv?hours=1')
    assert response.status_code == 200
    assert response.headers['content-type'].startswith('text/csv')
    assert 'temperature_c' in response.text
    assert 'bme280-virtual-01' in response.text


def test_scenario_auth_and_change(client):
    assert client.post('/api/v1/scenario', json={'scenario':'storm'}).status_code == 401
    assert client.post('/api/v1/scenario', json={'scenario':'storm'}, headers={'X-API-Key':'wrong'}).status_code == 401
    assert client.post('/api/v1/scenario', json={'scenario':'fantasy'}, headers={'X-API-Key':'demo-test'}).status_code == 422
    result = client.post('/api/v1/scenario', json={'scenario':'storm'}, headers={'X-API-Key':'demo-test'})
    assert result.status_code == 200
    assert client.get('/api/v1/meta').json()['scenario'] == 'storm'
    assert client.get('/api/v1/latest').json()['scenario'] == 'storm'


def test_ingestion_auth_validation_and_alerts(client):
    now = datetime.now(timezone.utc).isoformat()
    payload = {'device_id': 'virtual-outdoor-02','sequence': 1, 'recorded_at': now,
               'temperature_c': 19.5,'humidity_pct': 51,'pressure_hpa': 1011}
    assert client.post('/api/v1/telemetry', json=payload).status_code == 401
    assert client.post('/api/v1/telemetry', json={**payload, 'temperature_c': 100},headers={'X-API-Key':'ingest-test'}).status_code == 422
    response = client.post('/api/v1/telemetry', json=payload,headers={'X-API-Key':'ingest-test'})
    assert response.status_code == 201
    spoofed = {**payload, 'temperature_c': 42.1, 'sequence': 2}
    response2 = client.post('/api/v1/telemetry', json=spoofed,headers={'X-API-Key':'ingest-test'})
    assert response2.status_code == 201
    kinds = [a['alert_type'] for a in client.get('/api/v1/alerts').json()]
    assert 'SUDDEN_TEMPERATURE_CHANGE' in kinds
    assert 'SEQUENCE_ANOMALY' in [a['alert_type'] for a in _replay(client, payload)]


def _replay(client, payload):
    assert client.post('/api/v1/telemetry', json=payload,headers={'X-API-Key':'ingest-test'}).status_code == 201
    return client.get('/api/v1/alerts').json()


def test_timestamp_requires_timezone(client):
    payload={'device_id':'sensor-2','sequence':1,'recorded_at':'2026-11-11T10:00:00',
             'temperature_c':19,'humidity_pct':44,'pressure_hpa':1010}
    assert client.post('/api/v1/telemetry',json=payload,headers={'X-API-Key':'ingest-test'}).status_code == 422


def test_read_only_when_controls_disabled(tmp_path):
    app=create_app(db_file=tmp_path/'off.db',auto_simulate=False,
                   demo_key='',ingest_key='',bootstrap_points=0)
    with TestClient(app) as c:
        assert c.get('/api/v1/latest').json() is None
        assert c.get('/api/v1/history').json() == []
        assert c.post('/api/v1/scenario',json={'scenario':'normal'}).status_code == 403
        assert c.post('/api/v1/telemetry', json={}).status_code == 422


def test_range_check():
    old={'sequence':5,'recorded_at':'2026-11-11T12:00:00+00:00','temperature_c':20, 'humidity_pct':50}
    replay={'sequence':4,'recorded_at':'2026-11-11T12:00:04+00:00','temperature_c':20, 'humidity_pct':50}
    assert classify_alert(old,replay)[0][0]=='SEQUENCE_ANOMALY'
