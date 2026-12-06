# SRT fixtures

Files the app's single SRT reader (`vietsub/core/srt_utils.parse_cues`) is checked against in
`tests/test_srt_foreign_tools.py`. They are stored byte for byte (`-text` in `.gitattributes`).

- `ffmpeg-from-*.srt` were written by FFmpeg's SRT muxer (N-124279, 2026-04-30) from an ASS file, a
  WebVTT file and the `mov_text` track of an MP4: real exports of another tool, with its markup.
- The other accepted files follow the shape Subtitle Edit, Whisper and caption converters write
  (BOM, CRLF, no final newline, overlapping cues, a dot before the milliseconds, index gaps). They
  were written by hand to those shapes, not exported with those tools.
- `refused-*.srt` are shapes the reader refuses with a specific error code instead of skipping a
  cue or guessing.
