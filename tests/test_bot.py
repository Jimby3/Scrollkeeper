import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


@pytest.fixture(autouse=True)
def reset_bot_state():
    from bot import bot_state
    bot_state["sink"] = None
    bot_state["recording_start"] = None
    yield


def _interaction(in_voice: bool = True):
    i = MagicMock()
    i.response.send_message = AsyncMock()
    i.response.defer = AsyncMock()
    i.followup.send = AsyncMock()
    if in_voice:
        i.user.voice.channel = MagicMock()
    else:
        i.user.voice = None
    i.guild.voice_client = MagicMock()
    i.channel = MagicMock()
    return i


def test_start_rejects_when_user_not_in_voice():
    from bot import record_commands
    interaction = _interaction(in_voice=False)
    run(record_commands.start.callback(record_commands, interaction))
    interaction.response.send_message.assert_called_once()
    msg = interaction.response.send_message.call_args[0][0].lower()
    assert "voice channel" in msg


def test_start_rejects_when_already_recording():
    from bot import record_commands, bot_state
    bot_state["sink"] = MagicMock()
    interaction = _interaction()
    run(record_commands.start.callback(record_commands, interaction))
    msg = interaction.response.send_message.call_args[0][0].lower()
    assert "already" in msg


def test_stop_rejects_when_not_recording():
    from bot import record_commands
    interaction = _interaction()
    run(record_commands.stop.callback(record_commands, interaction))
    msg = interaction.response.send_message.call_args[0][0].lower()
    assert "not" in msg


def test_status_reports_not_recording():
    from bot import record_commands
    interaction = _interaction()
    run(record_commands.status.callback(record_commands, interaction))
    msg = interaction.response.send_message.call_args[0][0].lower()
    assert "not" in msg


def test_status_reports_elapsed_when_recording():
    import time
    from bot import record_commands, bot_state
    bot_state["sink"] = MagicMock()
    bot_state["recording_start"] = time.monotonic() - 90  # 1m30s ago
    interaction = _interaction()
    run(record_commands.status.callback(record_commands, interaction))
    msg = interaction.response.send_message.call_args[0][0]
    assert "01:30" in msg or "00:01:30" in msg
