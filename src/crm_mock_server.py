# crm_mock_server.py - локальный эмулятор к лр1-6 под вар6
from http.server import BaseHTTPRequestHandler, HTTPServer
import json

CRM_DB = {'contacts': [], 'deals': []}


class MockCRMHandler(BaseHTTPRequestHandler):
    def _send_json(self, data: dict, status: int = 200):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8'))

    def do_GET(self):
        self._send_json({'status': 'CRM Mock Server is running', 'database': CRM_DB})

    def do_POST(self):
        length = int(self.headers.get('Content-Length', 0))
        raw = self.rfile.read(length).decode('utf-8')
        payload = json.loads(raw) if raw else {}
        method = self.path.strip('/').split('/')[-1].replace('.json', '')
        fields = payload.get('fields', payload)

        if method == 'crm.contact.add':
            new_id = len(CRM_DB['contacts']) + 1
            record = {'ID': new_id, **fields}
            CRM_DB['contacts'].append(record)
            print(f'[CRM] Создан контакт ID={new_id}: {record}')
            self._send_json({'result': new_id})
        elif method == 'crm.deal.add':
            new_id = len(CRM_DB['deals']) + 1
            record = {'ID': new_id, **fields}
            CRM_DB['deals'].append(record)
            print(f'[CRM] Создана сделка ID={new_id}: {record}')
            self._send_json({'result': new_id})
        elif method == 'crm.deal.list':
            flt = payload.get('filter', {})
            title_q = flt.get('TITLE', '')
            found = [d for d in CRM_DB['deals'] if not title_q or title_q in d.get('TITLE', '')]
            print(f'[CRM] Поиск сделок (filter={flt}): найдено {len(found)}')
            self._send_json({'result': found})
        else:
            print(f'[CRM] Вызван метод {method}: {fields}')
            self._send_json({'result': 1, 'method': method})


if __name__ == '__main__':
    HOST, PORT = '127.0.0.1', 8080
    print(f'Эмулятор CRM запущен: http://{HOST}:{PORT}/rest/1/test/')
    print(f'Просмотр базы в браузере: http://{HOST}:{PORT}/')
    HTTPServer((HOST, PORT), MockCRMHandler).serve_forever()
