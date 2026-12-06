"""Minimal MAX Bot API client for the MAX timetable bot."""

import requests


class MaxApiError(RuntimeError):
    """Raised when the MAX API request fails."""


class MaxBotApi:
    def __init__(self, token, timeout=35):
        self.token = token
        self.base_url = 'https://platform-api2.max.ru'
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({'Authorization': token})

    def request(self, method, path, *, params=None, json_body=None, timeout=None):
        try:
            response = self.session.request(
                method,
                f'{self.base_url}{path}',
                params=params,
                json=json_body,
                timeout=timeout or self.timeout,
            )
        except requests.RequestException as exc:
            raise MaxApiError(f'MAX network error: {exc}') from exc
        try:
            payload = response.json() if response.content else {}
        except ValueError as exc:
            raise MaxApiError(f'MAX returned invalid JSON ({response.status_code})') from exc
        if response.status_code >= 400 or payload.get('success') is False:
            code = payload.get('code') or response.status_code
            message = payload.get('message') or payload.get('error') or 'request failed'
            raise MaxApiError(f'MAX API {code}: {message}')
        return payload

    def get_updates(self, marker=None):
        params = {'timeout': 30, 'limit': 100}
        if marker is not None:
            params['marker'] = marker
        return self.request('GET', '/updates', params=params, timeout=40)

    def send_message(self, user_id, text, buttons=None):
        body = {'text': text, 'format': 'html'}
        if buttons:
            body['attachments'] = [{
                'type': 'inline_keyboard',
                'payload': {'buttons': buttons},
            }]
        return self.request('POST', '/messages', params={'user_id': user_id}, json_body=body)

    def answer_callback(self, callback_id, *, text=None, buttons=None):
        message = {}
        if text is not None:
            message['text'] = text
            message['format'] = 'html'
        if buttons is not None:
            message['attachments'] = [{
                'type': 'inline_keyboard',
                'payload': {'buttons': buttons},
            }] if buttons else []
        body = {'message': message} if message else {}
        return self.request('POST', '/answers', params={'callback_id': callback_id}, json_body=body)


class MaxSiteApi:
    def __init__(self, base_url, api_key, timeout=10):
        self.base_url = base_url.rstrip('/')
        self.api_key = api_key
        self.timeout = timeout

    def _request(self, method, path, *, params=None, json_body=None, shared=False):
        prefix = '/bot-api' if shared else '/bot-api/max'
        try:
            response = requests.request(
                method, f'{self.base_url}{prefix}{path}',
                headers={'X-API-Key': self.api_key}, params=params,
                json=json_body, timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise MaxApiError(f'site API network error: {exc}') from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise MaxApiError(f'site API returned invalid JSON ({response.status_code})') from exc
        if response.status_code >= 400:
            raise MaxApiError(f'site API {response.status_code}: {payload}')
        return payload

    def enabled(self):
        return bool(self._request('GET', '/status/').get('enabled'))

    def user(self, max_user_id):
        result = self._request('GET', f'/users/{max_user_id}/')
        return result.get('profile') if result.get('exists') else None

    def upsert_user(self, max_user_id, patch):
        return self._request('PUT', f'/users/{max_user_id}/', json_body=patch)['profile']

    def delete_user(self, max_user_id):
        self._request('DELETE', f'/users/{max_user_id}/')

    def regions(self, query):
        return self._request('GET', '/regions/', params={'q': query, 'limit': 100}, shared=True)['items']

    def cities(self, region_id, query):
        return self._request('GET', '/cities/', params={'region_id': region_id, 'q': query, 'limit': 100}, shared=True)['items']

    def schools(self, city_id, query):
        return self._request('GET', '/schools/', params={'city_id': city_id, 'q': query, 'limit': 100}, shared=True)['items']

    def schedules(self, school_id):
        return self._request('GET', '/schedules/by-school/', params={'school_id': school_id})['items']

    def pending_changes(self):
        return self._request('GET', '/changes/pending/')['items']

    def subscribers(self, school_id, class_name=''):
        params = {'school_id': school_id}
        if class_name:
            params['class_name'] = class_name
        return self._request('GET', '/subscribers/', params=params)['max_user_ids']

    def mark_notified(self, ids):
        if ids:
            self._request('POST', '/changes/mark-notified/', json_body={'ids': ids})
