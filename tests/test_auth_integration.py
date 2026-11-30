from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.core.config import settings


@pytest.fixture
def session_client(monkeypatch):
    monkeypatch.setattr(settings, 'app_env', 'test')
    with TestClient(app) as client:
        yield client


PASSWORD = 'Integration-Test-493!'


def register(client, role='student'):
    response = client.post('/api/auth/register', headers={'X-TutorFlow-Request': 'auth'}, json={
        'first_name': 'Кирилл', 'email': f'integration-{uuid4().hex}@example.com',
        'password': PASSWORD, 'password_confirmation': PASSWORD,
        'role': role,
    })
    assert response.status_code == 201, response.text
    client.headers['X-CSRF-Token'] = response.json()['csrf_token']
    return response.json()


def test_login_feedback_appears_between_password_and_remember_option(session_client):
    html = session_client.get('/login').text
    assert html.index('id="login-password"') < html.index('id="login-error"') < html.index('name="remember"')
    assert 'data-login-error role="alert" hidden' in html


def test_main_application_registers_real_auth_routes(session_client):
    result = register(session_client)
    assert session_client.get('/api/auth/me').json()['user']['id'] == result['user']['id']
    assert str(app.url_path_for('auth_logout')) == '/logout'


def test_unlinked_signup_renders_student_onboarding(session_client):
    register(session_client)
    for path in ('/student', '/student/homework', '/student/homework/1'):
        direct = session_client.get(path, follow_redirects=False)
        assert direct.status_code == 303
        assert direct.headers['location'] == '/student/connect'
    response = session_client.get('/student/connect')
    assert response.status_code == 200
    assert 'Аккаунт создан' not in response.text
    assert 'data-student-connect' in response.text
    assert 'student-sidebar' not in response.text
    assert '<footer' not in response.text
    assert '<label class="visually-hidden" for="connect-link">Ссылка-приглашение</label>' in response.text
    assert 'class="site-header app-header--flow"' in response.text
    assert 'class="app-wordmark"' in response.text
    assert 'student-header-label' not in response.text
    assert 'csrf-token' in response.text
    assert 'приглашение' in response.text.lower()
    assert session_client.get('/dashboard').status_code == 403


def test_teacher_cannot_use_student_onboarding(session_client):
    register(session_client, 'teacher')
    assert session_client.get('/dashboard').status_code == 200
    assert session_client.get('/student/homework').status_code == 403


def test_public_invite_and_authenticated_public_routing(session_client):
    assert session_client.get('/invite').status_code == 200
    register(session_client, 'teacher')
    for path in ('/login', '/register'):
        response = session_client.get(path, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers['location'] == '/dashboard'


@pytest.mark.parametrize(('role', 'destination'), [('student', '/student/connect'), ('teacher', '/dashboard')])
def test_role_destinations_after_registration_and_login(session_client, role, destination):
    registered = register(session_client, role)
    assert registered['redirect'] == destination
    with TestClient(app) as fresh_client:
        logged_in = fresh_client.post('/api/auth/login', headers={'X-TutorFlow-Request': 'auth'}, json={
            'email': registered['user']['email'], 'password': PASSWORD,
        })
        assert logged_in.status_code == 200
        assert logged_in.json()['redirect'] == destination
        for entry in ('/login', '/register'):
            response = fresh_client.get(entry, follow_redirects=True)
            assert [hop.headers['location'] for hop in response.history] == [destination]
            assert response.status_code == 200
        if role == 'student':
            assert 'Ссылка-приглашение' in response.text
            api = fresh_client.get('/api/student/dashboard', follow_redirects=False)
            assert api.status_code == 403
            assert api.headers['content-type'].startswith('application/json')


def test_invite_preview_is_private_and_explicit_accept_changes_next_login(session_client):
    register(session_client, 'teacher')
    with TestClient(app) as student, TestClient(app) as outsider:
        account = register(student)
        register(outsider)
        row = session_client.post('/api/students', json={
            'name': 'София Иванова', 'email': account['user']['email'], 'subject': 'Математика', 'grade': '10 класс',
        }).json()['student']
        path = f"/api/students/{row['id']}/invite"
        stale = session_client.post(path).json()['invitation']['url'].split('#')[1]
        token = session_client.post(path).json()['invitation']['url'].split('#')[1]
        endpoint = '/api/student/invitations/'
        revoked = student.post(endpoint + 'preview', json={'token': stale})
        assert revoked.status_code == 422 and 'отозвано' in revoked.json()['detail']
        wrong = outsider.post(endpoint + 'preview', json={'token': token})
        assert wrong.status_code == 422 and 'другому аккаунту' in wrong.json()['detail']
        assert 'teacher' not in wrong.json()
        preview = student.post(endpoint + 'preview', json={'token': token})
        assert preview.status_code == 200 and preview.json()['teacher']['name']
        assert student.get('/api/student/dashboard').status_code == 403
        assert student.post(endpoint + 'accept', json={'token': token}).status_code == 200
        repeated = student.post(endpoint + 'accept', json={'token': token})
        assert repeated.status_code == 422 and 'использовано' in repeated.json()['detail']
        assert student.get('/student/connect', follow_redirects=False).headers['location'] == '/student'
        with TestClient(app) as fresh:
            login = fresh.post('/api/auth/login', headers={'X-TutorFlow-Request': 'auth'}, json={
                'email': account['user']['email'], 'password': PASSWORD,
            })
            assert login.json()['redirect'] == '/student'
            assert fresh.get('/api/student/dashboard').json()['student']['first_name'] == 'София'


def test_teacher_directory_exposes_archived_students(session_client):
    register(session_client, 'teacher')
    result = session_client.post('/api/students', json={'name': 'Антон Козлов', 'email': 'archived-ui@example.com', 'subject': 'Математика', 'grade': '9 класс'})
    assert result.status_code == 200
    student_id = result.json()['student']['id']
    assert session_client.post(f'/api/students/{student_id}/archive', json={}).status_code == 200
    assert f'data-directory-student="{student_id}"' not in session_client.get('/students').text
    archived = session_client.get('/students?archived=archived')
    assert archived.status_code == 200
    assert f'data-directory-student="{student_id}"' in archived.text
    assert 'В архиве' in archived.text
    assert 'name="archived"' in archived.text


def test_form_logout_revokes_session_in_main_app(session_client):
    result = register(session_client, 'teacher')
    response = session_client.post('/logout', data={'csrf_token': result['csrf_token']}, follow_redirects=False)
    assert response.status_code == 303
    assert session_client.get('/api/auth/me').status_code == 401
    assert session_client.get('/dashboard', follow_redirects=False).status_code == 303
