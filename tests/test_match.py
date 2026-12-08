"""Speaker names from the caption log, matched to speech by time overlap."""
import json

from scribe.transcribe import assign, load_spans, speaker_for


def write(tmp_path, events):
    p = tmp_path / "captions.jsonl"
    p.write_text("\n".join(json.dumps({"t": t, "name": n, "text": "words"}) for t, n in events) + "\n")
    return p


def test_two_speakers_matched_by_overlap(tmp_path):
    spans = load_spans(write(tmp_path, [(3.0, "Robin"), (4.0, "Robin"), (9.0, "Kit"), (10.0, "Kit")]))
    words = [(1.0, 1.5, " Hello"), (1.5, 2.0, " there"), (7.5, 8.0, " Hi"), (8.0, 8.5, " Robin")]
    lines = assign(words, spans)
    assert [(x["who"], x["text"]) for x in lines] == [("Robin", "Hello there"), ("Kit", "Hi Robin")]


def test_no_overlap_is_unknown_speaker(tmp_path):
    spans = load_spans(write(tmp_path, [(50.0, "Robin")]))
    assert speaker_for(1.0, 2.0, spans) == "Unknown speaker"
    assert assign([(1.0, 2.0, " Hello")], spans)[0]["who"] == "Unknown speaker"


def test_missing_or_broken_log_is_fine(tmp_path):
    assert load_spans(tmp_path / "none.jsonl") == {}
    p = tmp_path / "x.jsonl"
    p.write_text("not json\n{}\n")
    assert load_spans(p) == {}


def test_long_gap_splits_one_name_into_two_turns(tmp_path):
    spans = load_spans(write(tmp_path, [(1.0, "Robin"), (2.0, "Robin"), (30.0, "Robin")]))
    assert len(spans["Robin"]) == 2
