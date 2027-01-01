"""Tests play.py against a server on this machine that answers as Google Play does."""
import contextlib
import hashlib
import http.server
import io
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

import play


def release(version, status='completed'):
    return {'status': status, 'versionCodes': [str(version)]}


class FakePlay(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def answer(self):
        body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        state, path, method = self.server.state, self.path, self.command
        code, out = 200, {}
        if path.endswith('/edits'):
            out = {'id': 'E'}
        elif path.endswith(':commit'):
            state['committed'] = state['put']
        elif method == 'GET' and path.endswith('/bundles'):
            out = {'bundles': state['bundles']}
        elif method == 'POST' and '/bundles?' in path:
            state['uploads'] += 1
            code, out = (403, {'error': 'no rights'}) if state['refuse'] else (200, {'versionCode': 900})
        elif method == 'GET':
            out = {'releases': state['releases']}
        elif method == 'PUT':
            put = json.loads(body)
            if state['draft_app'] and any(r['status'] != 'draft' for r in put['releases']):
                code, out = 400, {'error': 'Only releases with status draft may be created on draft app.'}
            else:
                state['put'] = put
        data = json.dumps(out).encode()
        self.send_response(code)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PUT = answer


class Play(unittest.TestCase):
    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), FakePlay)
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        play.HOST = f'http://127.0.0.1:{self.server.server_port}'
        os.environ['PLAY_TOKEN'] = 'test'
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.bundle = Path(folder.name, 'app.aab')
        self.bundle.write_bytes(b'bundle')
        self.notes = Path(folder.name, 'notes.txt')

    def run_play(self, *more, **state):
        self.server.state = {'bundles': [], 'releases': [], 'put': None, 'committed': None, 'uploads': 0, 'refuse': False, 'draft_app': False, **state}
        with contextlib.redirect_stdout(io.StringIO()):
            play.main('an.app', str(self.bundle), *more)
        committed = self.server.state['committed']
        return committed and committed['releases']

    def known(self, version):
        return [{'sha256': hashlib.sha256(b'bundle').hexdigest(), 'versionCode': version}]

    def test_rolls_out_in_place_of_the_version_before(self):
        self.assertEqual(self.run_play(releases=[release(800)]), [release(900)])

    def test_first_release(self):
        self.assertEqual(self.run_play(), [release(900)])

    def test_notes(self):
        self.notes.write_text('New things\n')
        self.assertEqual(self.run_play(str(self.notes)), [{**release(900), 'releaseNotes': [{'language': 'en-US', 'text': 'New things'}]}])

    def test_notes_too_long(self):
        self.notes.write_text('x' * 501)
        with self.assertRaises(SystemExit):
            self.run_play(str(self.notes))

    def test_same_bundle_again_changes_nothing(self):
        self.assertIsNone(self.run_play(bundles=self.known(900), releases=[release(900)]))
        self.assertEqual(self.server.state['uploads'], 0)

    def test_older_version_never_replaces_a_newer_one(self):
        self.assertIsNone(self.run_play(bundles=self.known(700), releases=[release(800)]))

    def test_uploaded_before_but_not_released(self):
        self.assertEqual(self.run_play(bundles=self.known(900), releases=[release(800), release(950, 'draft')]), [release(900)])
        self.assertEqual(self.server.state['uploads'], 0)

    def test_draft_app_gets_a_draft_beside_what_testers_have(self):
        self.assertEqual(self.run_play(draft_app=True, releases=[release(850, 'draft')]), [release(900, 'draft')])

    def test_refusal_ends_the_script(self):
        with self.assertRaises(SystemExit) as stopped:
            self.run_play(refuse=True)
        self.assertIn('no rights', str(stopped.exception))
        self.assertIsNone(self.server.state['committed'])


if __name__ == '__main__':
    unittest.main()
