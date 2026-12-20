import asyncio
import logging
import os

import discord
from discord import app_commands
from dotenv import load_dotenv
from yt_dlp.utils import DownloadError

import youtube
from player import Player, Track

log = logging.getLogger(__name__)


class Bot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents(guilds=True, voice_states=True),
                         allowed_mentions=discord.AllowedMentions.none())
        self.tree = app_commands.CommandTree(self)
        self.players = {}

    async def setup_hook(self):
        server = os.getenv('DISCORD_GUILD_ID')
        guild = discord.Object(id=int(server)) if server else None
        if guild:
            self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)

    async def on_ready(self):
        log.info('Подключён: %s', self.user)

    async def on_voice_state_update(self, member, before, after):
        p = self.players.get(member.guild.id)
        if not p:
            return
        async with p.lock:
            if member == self.user and not after.channel and not (p.voice and p.voice.is_connected()):
                await p.leave()
            elif p.voice and p.voice.channel and p.voice.channel in (before.channel, after.channel):
                if not any(not m.bot for m in p.voice.channel.members):
                    await p.leave()

    async def on_guild_remove(self, guild):
        if p := self.players.pop(guild.id, None):
            await p.leave()


bot = Bot()


def player(i):
    if i.guild is None:
        raise ValueError('Команда доступна только на сервере.')
    return bot.players.setdefault(i.guild.id, Player(i.guild))


@bot.tree.command(description='Включить видео YouTube или добавить в очередь')
@app_commands.describe(link='Ссылка на одно видео YouTube, YouTube Music или Shorts')
async def play(i: discord.Interaction, link: str):
    p = player(i)
    p.check(i.user)
    url = youtube.canonical_url(link)
    await i.response.defer(ephemeral=True, thinking=True)
    info = await asyncio.wait_for(asyncio.to_thread(youtube.extract, url), 60)
    result = await p.enqueue(i.user, Track.create(url, info, i), info['url'])
    await i.followup.send(result, ephemeral=True)
    await p.refresh()


@bot.tree.command(description='Показать очередь')
async def queue(i: discord.Interaction):
    await i.response.send_message(player(i).listing(), ephemeral=True)


@bot.tree.command(description='Показать текущий трек')
async def nowplaying(i: discord.Interaction):
    await i.response.send_message(embed=player(i).embed(), ephemeral=True)


async def control(i: discord.Interaction, value=None):
    await i.response.defer(ephemeral=True, thinking=True)
    p = player(i)
    result = await p.control(i.user, i.command.name, value)
    await i.followup.send(result, ephemeral=True)
    await p.refresh()


@bot.tree.command(description='Установить громкость от 0 до 100 процентов')
async def volume(i: discord.Interaction, percent: app_commands.Range[int, 0, 100]):
    await control(i, percent)


async def simple_control(i: discord.Interaction):
    await control(i)


for name, description in {
    'pause': 'Поставить на паузу', 'resume': 'Продолжить воспроизведение',
    'skip': 'Пропустить трек', 'stop': 'Остановить и очистить очередь',
    'loop': 'Переключить повтор текущего трека', 'leave': 'Выйти из голосового канала',
}.items():
    bot.tree.command(name=name, description=description)(simple_control)


@bot.tree.error
async def command_error(i: discord.Interaction, error: app_commands.AppCommandError):
    cause = getattr(error, 'original', error)
    if isinstance(cause, ValueError):
        text = str(cause)
    elif isinstance(cause, DownloadError):
        text = 'YouTube не отдал аудио. Проверь доступность видео или попробуй другую ссылку.'
    elif isinstance(cause, TimeoutError):
        text = 'Время ожидания истекло. Попробуй ещё раз.'
    else:
        text = 'Ошибка. Проверь права бота на подключение, речь и отправку сообщений.'
    log.error('Ошибка команды', exc_info=cause)
    send = i.followup.send if i.response.is_done() else i.response.send_message
    await send(text, ephemeral=True)


if __name__ == '__main__':
    load_dotenv()
    token = os.getenv('DISCORD_TOKEN', '').strip()
    if not token:
        raise SystemExit('Вставь токен Discord после DISCORD_TOKEN= в файле .env')
    try:
        discord.opus.Encoder()
    except discord.opus.OpusNotLoaded:
        raise SystemExit('Установи libopus.')
    bot.run(token, root_logger=True)
