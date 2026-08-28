import pytest

from leader.notify import LoggingNotifier, check_for_silent_run


class FakeNotifier:
    def __init__(self):
        self.messages: list[str] = []

    def alert(self, message: str) -> None:
        self.messages.append(message)


def test_alerts_when_referrals_expected_but_none_seen():
    notifier = FakeNotifier()
    check_for_silent_run(referrals_seen=0, referrals_expected=True, notifier=notifier)
    assert len(notifier.messages) == 1
    assert "zero referrals" in notifier.messages[0]


def test_no_alert_when_referrals_were_processed():
    notifier = FakeNotifier()
    check_for_silent_run(referrals_seen=5, referrals_expected=True, notifier=notifier)
    assert notifier.messages == []


def test_no_alert_when_none_were_expected():
    notifier = FakeNotifier()
    check_for_silent_run(referrals_seen=0, referrals_expected=False, notifier=notifier)
    assert notifier.messages == []


def test_default_notifier_logs_and_exits_nonzero(caplog):
    notifier = LoggingNotifier()
    with pytest.raises(SystemExit) as exc_info:
        notifier.alert("something broke")
    assert exc_info.value.code == 1
    assert "something broke" in caplog.text
