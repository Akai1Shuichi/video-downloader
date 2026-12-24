import numpy
import pytest

from video_downloader.dubbing.screen_text import (
    TextLine,
    build_captions,
    build_covers,
    decode,
    find_boxes,
    resize,
)


def line(text: str, middle: float = 0.8, height: float = 0.1, confidence: float = 0.9) -> TextLine:
    return TextLine(text, confidence, 0.3, 0.7, middle - height / 2, middle + height / 2)


def test_captions_get_times_and_samples_vote() -> None:
    frames = [
        [],
        [line("我只利下", confidence=0.7)], [line("我只剩下")], [line("我只剩下")],
        [line("检测电脑")], [], [line("检测电脑")],
        [], [], [],
        [line("闪")],
    ]

    result = build_captions(frames, 4, 10)

    assert [(item.start, item.end, item.text) for item in result] == [
        (0.125, 0.875, "我只剩下"),
        (0.875, 1.625, "检测电脑"),
    ]


def test_logo_and_titles_are_not_subtitles() -> None:
    words = ["你好吗", "再见了", "谢谢你", "没问题"]
    frames = [[line("频道名", middle=0.2), line(words[n // 4])] for n in range(16)]
    assert [item.text for item in build_captions(frames, 4, 4)] == words

    assert build_captions([[line("固定标题")] for _ in range(100)], 4, 25) == []
    assert build_captions([[], []], 4, 1) == []


def test_two_line_subtitles_are_joined_from_top_to_bottom() -> None:
    frames = [[line("下面一行", middle=0.88), line("上面一行", middle=0.79)] for _ in range(4)]
    assert build_captions(frames, 4, 1)[0].text == "上面一行 下面一行"


def test_find_boxes_joins_characters_and_ignores_specks() -> None:
    chances = numpy.zeros((100, 300), numpy.float32)
    chances[60:70, 100:140] = chances[60:70, 150:200] = 0.9
    chances[10:12, 10:12] = 0.9

    boxes = find_boxes(chances)

    assert len(boxes) == 1
    left, top, right, bottom = boxes[0]
    assert left < 100 and right > 200 and top < 60 and bottom > 70


def test_decode_merges_repeats_and_drops_blanks() -> None:
    steps = [1, 1, 0, 1, 2, 0]
    text, confidence = decode(numpy.eye(3, dtype=numpy.float32)[steps], ["", "a", "b"])
    assert (text, confidence) == ("aab", 1.0)
    assert decode(numpy.eye(3)[[0, 0]], ["", "a", "b"]) == ("", 0.0)


def test_resize_keeps_flat_color_and_edges() -> None:
    image = numpy.zeros((10, 20, 3), numpy.float32)
    image[:, 10:] = 100
    result = resize(image, 5, 40)
    assert result.shape == (5, 40, 3)
    assert result[0, 0, 0] == 0 and result[0, -1, 0] == pytest.approx(100)


def test_covers_last_longer_than_the_text_and_include_unclear_text() -> None:
    wide = TextLine("一二三四五", 0.9, 0.2, 0.8, 0.75, 0.85)
    unclear = TextLine("?", 0.4, 0.3, 0.7, 0.75, 0.85)
    frames = [[], [], [line("你好吗")], [unclear], [], [], [], [wide], [wide]]

    first, second = build_covers(frames, 4, 10)

    assert (first.start, first.end) == (0.25, 1.0)
    assert (first.left, first.right) == (0.3, 0.7)
    assert (first.top, first.bottom) == pytest.approx((0.875, 0.925))
    assert (second.start, second.end, second.left) == (1.5, 2.25, 0.2)
