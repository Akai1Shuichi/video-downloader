import pytest

from video_downloader.errors import InvalidUrlError
from video_downloader.url_utils import detect_platform, extract_links, normalize_url


def test_normalize_url_canonicalizes_scheme_hostname_and_fragment() -> None:
    result = normalize_url("  HTTPS://WWW.TIKTOK.COM:443/@User/video/123?lang=vi#comments  ")

    assert result == "https://www.tiktok.com/@User/video/123?lang=vi"


@pytest.mark.parametrize(
    "url",
    [
        "",
        "www.instagram.com/reel/abc",
        "ftp://facebook.com/video/123",
        "https:///missing-host",
        "https://user:secret@tiktok.com/video/123",
    ],
)
def test_normalize_url_rejects_invalid_input(url: str) -> None:
    with pytest.raises(InvalidUrlError):
        normalize_url(url)


def test_normalize_url_rejects_impossible_douyin_video_id() -> None:
    with pytest.raises(InvalidUrlError, match="Douyin video ID.*too large"):
        normalize_url("https://www.douyin.com/video/76675667385524882703")


def test_normalize_url_accepts_valid_64_bit_douyin_video_id() -> None:
    url = "https://www.douyin.com/video/7667904915150294278"

    assert normalize_url(url) == url


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.facebook.com/watch/?v=1", "facebook"),
        ("https://fb.watch/abc/", "facebook"),
        ("https://www.instagram.com/reel/abc/", "instagram"),
        ("https://vm.tiktok.com/abc/", "tiktok"),
        ("https://v.douyin.com/abc/", "douyin"),
        ("https://example.com/video", "other"),
        ("https://facebook.com.evil.example/video", "other"),
    ],
)
def test_detect_platform_including_short_links(url: str, expected: str) -> None:
    assert detect_platform(url) == expected


def test_links_are_found_in_shared_messages() -> None:
    text = (
        "7.43 复制打开抖音，看看【某人的作品】 https://v.douyin.com/iAbC123/ :1pm\n"
        "Xem nhé: https://www.tiktok.com/@a/video/1?x=2, https://v.douyin.com/iAbC123/"
    )
    assert extract_links(text) == [
        "https://v.douyin.com/iAbC123/",
        "https://www.tiktok.com/@a/video/1?x=2",
    ]
    assert extract_links("không có link") == []


def test_douyin_feed_link_becomes_a_video_link() -> None:
    url = "https://www.douyin.com/jingxuan?modal_id=7702490545448601408"
    assert normalize_url(url) == "https://www.douyin.com/video/7702490545448601408"
