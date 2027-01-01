#!/usr/bin/env python3
"""Rolls a signed bundle out to the internal testers on Google Play.

play.py PACKAGE FILE.aab [NOTES.txt]

NOTES.txt is what is new in this release, in US English, at most 500 characters.
Needs $PLAY_TOKEN, an access token for https://www.googleapis.com/auth/androidpublisher.

As long as Google counts the app itself as a draft, it takes only drafts from here. Then this leaves one, to be rolled out by hand in
Play Console. Running it again with the same bundle does no harm, and it never replaces a newer version with an older one.
"""
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

HOST = 'https://androidpublisher.googleapis.com'
TRACK = 'internal'
LANGUAGE = 'en-US'
LONGEST = 500  # characters that Play takes as release notes
ONLY_DRAFTS = 'draft app'  # Play's words: "Only releases with status draft may be created on draft app."


def call(method, path, body=None, kind='application/json', unless=None):
    """Sends one request to Play and returns its answer. If Play refuses, ends the script with its words, or returns None if they contain "unless"."""
    if body is not None and not isinstance(body, bytes):
        body = json.dumps(body).encode()
    request = urllib.request.Request(HOST + path, data=body, method=method)
    request.add_header('Authorization', 'Bearer ' + os.environ['PLAY_TOKEN'])
    if body is not None:
        request.add_header('Content-Type', kind)
    try:
        with urllib.request.urlopen(request, timeout=300) as answer:
            return json.loads(answer.read() or b'{}')
    except urllib.error.HTTPError as error:
        with error:
            why = error.read().decode(errors='replace')
        if unless and unless in why:
            return None
        sys.exit(f'Play refused {method} {path}: {error.code}\n{why}')


def main(package, bundle, notes=None):
    data = Path(bundle).read_bytes()
    release = {}
    if notes:
        text = Path(notes).read_text().strip()
        if not 0 < len(text) <= LONGEST:
            sys.exit(f'The release notes have {len(text)} characters. Play takes 1 to {LONGEST}.')
        release['releaseNotes'] = [{'language': LANGUAGE, 'text': text}]

    # changes are collected in an "edit" and count only once that is committed: a run that is cancelled before then changes nothing
    app = f'/androidpublisher/v3/applications/{package}/edits'
    edit = f'{app}/{call("POST", app, {})["id"]}'

    there = {b['sha256']: b['versionCode'] for b in call('GET', f'{edit}/bundles').get('bundles', [])}
    version = there.get(hashlib.sha256(data).hexdigest())
    if version is None:
        version = call('POST', f'/upload{edit}/bundles?uploadType=media', data, 'application/octet-stream')['versionCode']
    release['versionCodes'] = [str(version)]

    # Play takes the list as a whole: a release that is left out is gone from the track
    others = [r for r in call('GET', f'{edit}/tracks/{TRACK}').get('releases', []) if r['status'] != 'draft']
    newest = max((int(v) for r in others for v in r.get('versionCodes', [])), default=0)
    if newest >= version:
        print(f'The internal testers have {newest} already, and {version} is not newer. Nothing to do.')
        return

    def put(status, beside, unless=None):
        track = {'track': TRACK, 'releases': [{'status': status, **release}, *beside]}
        return call('PUT', f'{edit}/tracks/{TRACK}', track, unless=unless) is not None and call('POST', f'{edit}:commit', unless=unless) is not None

    if put('completed', [], ONLY_DRAFTS):
        print(f'{version} is with the internal testers.')
    else:
        put('draft', others)
        print(f'{version} is a draft for the internal testers: Google takes only drafts until the app itself is published. Roll it out in Play Console.')


if __name__ == '__main__':
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    main(*sys.argv[1:])
