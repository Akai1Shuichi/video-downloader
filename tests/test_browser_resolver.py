import json
from unittest.mock import MagicMock, patch

import pytest

from video_downloader.browser_resolver import (
    BrowserResolverError,
    DouyinMediaInfo,
    parse_detail,
    resolve_douyin_via_browser,
)
from video_downloader.errors import VideoUnavailableError


def test_resolve_douyin_via_browser_success() -> None:
    fake_driver = MagicMock()
    mock_detail = {
        "desc": "Test video title",
        "aweme_id": "7667904915150294278",
        "duration": 12000,
        "author": {"nickname": "TestCreator"},
        "video": {
            "play_addr": {
                "url_list": ["https://example.com/video.mp4"]
            }
        },
    }
    performance_log = [
        {
            "message": json.dumps({
                "message": {
                    "method": "Network.responseReceived",
                    "params": {
                        "requestId": "req-1",
                        "response": {
                            "url": "https://www.douyin.com/aweme/v1/web/aweme/detail/?aweme_id=7667904915150294278"
                        },
                    },
                }
            })
        }
    ]

    fake_driver.get_log.return_value = performance_log
    fake_driver.execute_cdp_cmd.return_value = {
        "body": json.dumps({"aweme_detail": mock_detail})
    }
    fake_driver.get_cookies.return_value = []

    with patch("selenium.webdriver.Chrome", return_value=fake_driver):
        info = resolve_douyin_via_browser(
            "https://www.douyin.com/video/7667904915150294278",
            timeout_seconds=2,
        )
        assert isinstance(info, DouyinMediaInfo)
        assert info.title == "Test video title"
        assert info.video_id == "7667904915150294278"
        assert info.duration_seconds == 12
        assert info.uploader == "TestCreator"
        assert info.select(None).urls == ("https://example.com/video.mp4",)


def test_resolve_douyin_via_browser_no_browser() -> None:
    with (
        patch("selenium.webdriver.Chrome", side_effect=RuntimeError("Chrome missing")),
        patch("selenium.webdriver.Edge", side_effect=RuntimeError("Edge missing")),
    ):
        with pytest.raises(BrowserResolverError, match="Could not launch browser"):
            resolve_douyin_via_browser("https://www.douyin.com/video/123", timeout_seconds=1)


def test_private_video_is_recognized() -> None:
    entry = {
        "message": json.dumps({
            "message": {
                "method": "Network.responseReceived",
                "params": {
                    "requestId": "1",
                    "response": {"url": "https://www.douyin.com/aweme/v1/web/aweme/detail/"},
                },
            }
        })
    }
    driver = MagicMock()
    driver.get_log.return_value = [entry]
    body = {"aweme_detail": None, "filter_detail": {"filter_reason": "status_self_see"}}
    driver.execute_cdp_cmd.return_value = {"body": json.dumps(body)}

    with patch("selenium.webdriver.Chrome", return_value=driver):
        with pytest.raises(VideoUnavailableError, match="status_self_see"):
            resolve_douyin_via_browser("https://www.douyin.com/video/1", timeout_seconds=2)
    driver.quit.assert_called_once()


def test_stream_choice_follows_the_shorter_side() -> None:
    def item(width: int, height: int, **extra: object) -> dict[str, object]:
        address = {"width": width, "height": height, "url_list": [f"https://x/{width}"]}
        return {"play_addr": address, "bit_rate": 1, **extra}

    info = parse_detail({
        "video": {"bit_rate": [item(1080, 1920), item(720, 1280), item(1440, 2560, is_h265=1)]}
    })

    assert info.select(None).size == 1080
    assert info.select(720).size == 720
    assert info.select(480).size == 720
