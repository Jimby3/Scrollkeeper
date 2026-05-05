import time

import discord
from discord.commands import SlashCommandGroup

from recorder import TimedSink
from transcriber import transcribe_users
from merger import merge_and_write

# Populated by _load_config() when run as __main__
TOKEN = ""
TARGET_CHANNEL = "dnd-table"
WHISPER_MODEL = "medium"
OUTPUT_DIR = "./transcripts"

intents = discord.Intents.default()
intents.voice_states = True

bot = discord.Bot(intents=intents)

bot_state: dict = {"sink": None, "recording_start": None}


async def _start_recording(
    voice_channel: discord.VoiceChannel,
    notify: discord.abc.Messageable | None = None,
) -> None:
    sink = TimedSink()
    bot_state["sink"] = sink          # sentinel: claim the slot before any await
    bot_state["recording_start"] = time.monotonic()

    async def _noop(sink, *args):
        pass

    vc = await voice_channel.connect()
    vc.start_recording(sink, _noop)

    if notify:
        await notify.send(f"Recording started in **{voice_channel.name}**.")


async def _finish_recording(
    voice_client: discord.VoiceClient,
    notify: discord.abc.Messageable | None = None,
) -> None:
    sink = bot_state["sink"]
    if sink is None:
        return  # already handled by a concurrent call
    bot_state["sink"] = None
    bot_state["recording_start"] = None

    voice_client.stop_recording()
    await voice_client.disconnect()

    username_map: dict[int, str] = {}
    for user_id in sink.user_ids:
        user = await bot.fetch_user(user_id)
        username_map[user_id] = user.display_name

    segments = transcribe_users(sink, username_map, WHISPER_MODEL)
    path = merge_and_write(segments, OUTPUT_DIR)

    if notify:
        await notify.send(f"Session complete. Transcript saved to `{path}`.")


class _Cmd:
    """Thin wrapper so tests can call: record_commands.start.callback(record_commands, interaction)."""

    def __init__(self, func):
        self.callback = func  # unbound async func(grp_self, interaction)


class RecordCommands(SlashCommandGroup):
    """Slash command group: /record start | stop | status"""

    def __init__(self):
        super().__init__("record", "Session recording controls")

        # Expose unbound callbacks for test access (record_commands.start.callback)
        self.start = _Cmd(RecordCommands._do_start)
        self.stop = _Cmd(RecordCommands._do_stop)
        self.status = _Cmd(RecordCommands._do_status)

        # Register real py-cord slash subcommands that delegate to the same logic
        grp = self

        @self.command(name="start", description="Start recording your current voice channel")
        async def _start_cmd(interaction: discord.Interaction) -> None:
            await RecordCommands._do_start(grp, interaction)

        @self.command(name="stop", description="Stop recording and save transcript")
        async def _stop_cmd(interaction: discord.Interaction) -> None:
            await RecordCommands._do_stop(grp, interaction)

        @self.command(name="status", description="Check if a session is being recorded")
        async def _status_cmd(interaction: discord.Interaction) -> None:
            await RecordCommands._do_status(grp, interaction)

    @staticmethod
    async def _do_start(grp: "RecordCommands", interaction: discord.Interaction) -> None:
        if bot_state["sink"] is not None:
            await interaction.response.send_message("Already recording.", ephemeral=True)
            return
        if not interaction.user.voice or not interaction.user.voice.channel:
            await interaction.response.send_message(
                "You must be in a voice channel first.", ephemeral=True
            )
            return
        await interaction.response.defer()
        await _start_recording(interaction.user.voice.channel, interaction.channel)

    @staticmethod
    async def _do_stop(grp: "RecordCommands", interaction: discord.Interaction) -> None:
        if bot_state["sink"] is None:
            await interaction.response.send_message("Not currently recording.", ephemeral=True)
            return
        vc = interaction.guild.voice_client
        await interaction.response.defer()
        await _finish_recording(vc, interaction.channel)

    @staticmethod
    async def _do_status(grp: "RecordCommands", interaction: discord.Interaction) -> None:
        if bot_state["sink"] is None:
            await interaction.response.send_message("Not recording.", ephemeral=True)
            return
        elapsed = int(time.monotonic() - bot_state["recording_start"])
        h, rem = divmod(elapsed, 3600)
        m, s = divmod(rem, 60)
        await interaction.response.send_message(
            f"Recording active — {h:02d}:{m:02d}:{s:02d} elapsed.", ephemeral=True
        )


record_commands = RecordCommands()
bot.add_application_command(record_commands)


@bot.event
async def on_ready() -> None:
    await bot.sync_commands()
    print(f"Logged in as {bot.user}")


@bot.event
async def on_voice_state_update(
    member: discord.Member,
    before: discord.VoiceState,
    after: discord.VoiceState,
) -> None:
    if member == bot.user:
        return
    guild = member.guild

    try:
        if after.channel and after.channel.name == TARGET_CHANNEL:
            if bot_state["sink"] is None and guild.voice_client is None:
                await _start_recording(after.channel)

        if before.channel and before.channel.name == TARGET_CHANNEL:
            humans = [m for m in before.channel.members if not m.bot]
            if not humans and bot_state["sink"] is not None:
                vc = guild.voice_client
                if vc:
                    await _finish_recording(vc)
    except Exception as e:
        print(f"[ERROR] on_voice_state_update: {e}")


def _load_config() -> None:
    global TOKEN, TARGET_CHANNEL, WHISPER_MODEL, OUTPUT_DIR
    import tomli
    with open("config.toml", "rb") as f:
        cfg = tomli.load(f)
    TOKEN = cfg["token"]
    TARGET_CHANNEL = cfg.get("target_channel", "dnd-table")
    WHISPER_MODEL = cfg.get("whisper_model", "medium")
    OUTPUT_DIR = cfg.get("output_dir", "./transcripts")


def _save_partial_transcript() -> None:
    """Write buffered audio on graceful shutdown. Uses User<id> names (no bot connection)."""
    sink = bot_state.get("sink")
    if not sink or not sink.user_ids:
        return
    username_map = {uid: f"User{uid}" for uid in sink.user_ids}
    segments = transcribe_users(sink, username_map, WHISPER_MODEL)
    path = merge_and_write(segments, OUTPUT_DIR)
    print(f"[SHUTDOWN] Partial transcript saved to {path}")


if __name__ == "__main__":
    _load_config()
    try:
        bot.run(TOKEN)
    except KeyboardInterrupt:
        pass
    finally:
        _save_partial_transcript()
