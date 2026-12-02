"""The default output folder must be unique per video, also for sites whose file names repeat."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
FAKE_YTDLP = '#!/bin/sh\necho "HLSPlaylist|NA|62"\n'


class OutputDirTests(unittest.TestCase):
    def out_dir_for(self, url, fake_ytdlp=FAKE_YTDLP):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            fake = root / 'yt-dlp'
            fake.write_text(fake_ytdlp)
            fake.chmod(0o755)
            source = (REPO / 'scripts/extract-v3.sh').read_text()
            start = source.index('video_meta() {')
            # up to and including the line that picks the default folder
            end = source.index('\n', source.index('[[ -z "$OUT" ]] && OUT=', start)) + 1
            script = 'set -uo pipefail\nOUT=""\nLOCAL_FILE=""\nmaybe_enable_proxy() { :; }\n' + source[start:end] + 'echo "$OUT"\n'
            env = dict(os.environ, PATH=f'{root}:{os.environ["PATH"]}', URL=url, HOME=str(root))
            result = subprocess.run(['bash', '-c', script], env=env, text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            out = os.path.normpath(result.stdout.strip())
            # whatever the id, the folder is a direct child of the cache root
            self.assertEqual(Path(out).parent, root / '.cache' / 'yt-watch')
            return Path(out).name

    def test_reddit_video_folder_uses_its_id(self):
        self.assertEqual(self.out_dir_for('https://v.redd.it/t17eu5x2tlth1/HLSPlaylist.m3u8'), 'vreddit-t17eu5x2tlth1')

    def test_other_sites_keep_the_yt_dlp_id(self):
        self.assertEqual(self.out_dir_for('https://example.com/HLSPlaylist.m3u8'), 'HLSPlaylist')

    def test_blocked_metadata_takes_the_id_from_the_youtube_url(self):
        # yt-dlp prints nothing (bot check): parallel runs must not all land in "video/"
        blocked = '#!/bin/sh\nexit 1\n'
        self.assertEqual(self.out_dir_for('https://www.youtube.com/watch?v=14Vm0CiyUVE', blocked), '14Vm0CiyUVE')
        self.assertEqual(self.out_dir_for('https://youtu.be/OINK1lURm4w?t=3', blocked), 'OINK1lURm4w')
        self.assertEqual(self.out_dir_for('https://www.youtube.com/shorts/EqPVudVkS2w', blocked), 'EqPVudVkS2w')

    def test_an_id_with_path_parts_stays_in_the_cache(self):
        name = self.out_dir_for('https://example.com/v/clip.mp4', '#!/bin/sh\necho "../../../victim|NA|NA"\n')
        self.assertNotIn('..', name)
        self.assertRegex(name, r'^[A-Za-z0-9_-]{1,80}$')

    def test_an_id_with_no_usable_characters_falls_back_to_a_hash_of_the_link(self):
        a = self.out_dir_for('https://example.com/a', '#!/bin/sh\necho "...|NA|NA"\n')
        b = self.out_dir_for('https://example.com/b', '#!/bin/sh\necho "...|NA|NA"\n')
        self.assertRegex(a, r'[A-Za-z0-9]')
        self.assertNotEqual(a, b)

    def test_ids_that_differ_only_in_replaced_characters_get_different_folders(self):
        a = self.out_dir_for('https://example.com/a', '#!/bin/sh\necho "clip.v1|NA|NA"\n')
        b = self.out_dir_for('https://example.com/b', '#!/bin/sh\necho "clip v1|NA|NA"\n')
        c = self.out_dir_for('https://example.com/c', '#!/bin/sh\necho "clip_v1|NA|NA"\n')
        self.assertEqual(c, 'clip_v1')  # unchanged ids stay exactly as they were
        self.assertEqual(len({a, b, c}), 3, (a, b, c))
        self.assertTrue(a.startswith('clip_v1-'), a)
        self.assertEqual(a, self.out_dir_for('https://example.com/a2', '#!/bin/sh\necho "clip.v1|NA|NA"\n'))

    def test_long_ids_that_share_their_first_80_characters_get_different_folders(self):
        long_a = 'a' * 90 + 'x'
        long_b = 'a' * 90 + 'y'
        a = self.out_dir_for('https://example.com/a', f'#!/bin/sh\necho "{long_a}|NA|NA"\n')
        b = self.out_dir_for('https://example.com/b', f'#!/bin/sh\necho "{long_b}|NA|NA"\n')
        self.assertNotEqual(a, b)
        for name in (a, b):
            self.assertRegex(name, r'^[A-Za-z0-9_-]{1,80}$')

    def test_a_youtube_id_with_a_dash_is_kept_as_it_is(self):
        self.assertEqual(self.out_dir_for('https://www.youtube.com/watch?v=a-b_c-d_e-f',
                                          '#!/bin/sh\necho "a-b_c-d_e-f|NA|60"\n'), 'a-b_c-d_e-f')


if __name__ == '__main__':
    unittest.main()
