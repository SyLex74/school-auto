"""HTTP API client for the separate Telegram timetable bot."""

import requests


class TelegramApiError(RuntimeError):
    """Raised when the site API cannot serve a Telegram bot operation."""


class TelegramSiteApi:
    def __init__(self, base_url, api_key, timeout=10):
        self.base_url = base_url.rstrip('/')
        self.api_key = api_key
        self.timeout = timeout

    def _request(self, method, path, params=None, json_body=None, *, shared=False):
        prefix = '/bot-api' if shared else '/bot-api/telegram'
        try:
            response = requests.request(
                method,
                f'{self.base_url}{prefix}{path}',
                headers={'X-API-Key': self.api_key},
                params=params,
                json=json_body,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise TelegramApiError(f'network error: {exc}') from exc

        if response.status_code >= 500:
            raise TelegramApiError(f'server error {response.status_code}')
        try:
            payload = response.json()
        except ValueError as exc:
            raise TelegramApiError(f'invalid API response ({response.status_code})') from exc
        if response.status_code >= 400:
            raise TelegramApiError(f'API error {response.status_code}: {payload}')
        return payload

    def bot_enabled(self):
        return bool(self._request('GET', '/status/').get('enabled', False))

    def get_user(self, telegram_id):
        result = self._request('GET', f'/users/{telegram_id}/')
        return result.get('profile') if result.get('exists') else None

    def upsert_user(self, telegram_id, patch):
        return self._request('PUT', f'/users/{telegram_id}/', json_body=patch)['profile']

    def delete_user(self, telegram_id):
        self._request('DELETE', f'/users/{telegram_id}/')

    def search_regions(self, query, limit=50):
        return self._request(
            'GET', '/regions/', params={'q': query, 'limit': limit}, shared=True
        )['items']

    def search_cities(self, region_id, query, limit=50):
        return self._request(
            'GET', '/cities/',
            params={'region_id': region_id, 'q': query, 'limit': limit}, shared=True,
        )['items']

    def search_schools(self, city_id, query='', limit=20):
        return self._request(
            'GET', '/schools/',
            params={'city_id': city_id, 'q': query, 'limit': limit}, shared=True,
        )['items']

    def schedules_by_school(self, school_id):
        return self._request('GET', '/schedules/by-school/', params={'school_id': school_id})['items']

    def pending_changes(self):
        return self._request('GET', '/changes/pending/')['items']

    def subscribers(self, school_id, class_name=''):
        params = {'school_id': school_id}
        if class_name:
            params['class_name'] = class_name
        return self._request('GET', '/subscribers/', params=params)['telegram_ids']

    def mark_notified(self, ids):
        if ids:
            self._request('POST', '/changes/mark-notified/', json_body={'ids': ids})
